"""The rebooking service: a FastAPI JSON API over Supabase. The React page lives in frontend/."""
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import ai
import rebooking
from db import connect

app = FastAPI(title="Denver Storm Rebooking Service")

LIST_FIELDS = ["booking_id", "lead_passenger_name", "party_size", "origin_airport", "destination_airport",
               "earliest_acceptable_departure", "cancellation_time"]
WAITING = ("select b.* from cancelled_bookings b left join booking_decisions d using (booking_id)"
           " where d.booking_id is null")


class ConfirmRequest(BaseModel):
    suggestion_status: str | None = None
    option_key: str | None = None


def plain(v):
    """JSON-safe value: sortable date text, real numbers, yes/no for flags."""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, bool):
        return "yes" if v else "no"
    return float(v) if isinstance(v, Decimal) else v


def get_booking(conn, booking_id, lock=False):
    booking = conn.execute("select * from cancelled_bookings where booking_id = %s" + (" for update" if lock else ""),
                           [booking_id]).fetchone()
    if not booking:
        raise HTTPException(404, "Booking not found")
    return booking


def route_flights(conn, booking, lock=False):
    return conn.execute("select * from flight_seat_availability where origin_airport = %s and destination_airport = %s"
                        " order by departure_datetime nulls last" + (" for update" if lock else ""),
                        [booking["origin_airport"], booking["destination_airport"]]).fetchall()


def option_view(booking, option):
    return {
        "key": option["key"],
        "legs": [{"flight_no": l["flight"]["flight_no"], "travelers": l["travelers"],
                  "includes_lead_passenger": i == 0,
                  **{k: plain(l["flight"][k]) for k in ["departure_datetime", "arrival_datetime", "open_seats_total",
                                                        "open_seats_adjacent_max", "flight_status", "weather_risk_flag"]}}
                 for i, l in enumerate(option["legs"])],
        # Flags stay true/false (not plain()'s "yes"/"no", which the page would read as truthy).
        **{k: bool(option[k]) for k in ["weather_risk", "delayed", "seated_apart", "view_only"]},
        **{k: plain(option[k]) for k in ["missing", "fare_difference_no_waiver", "customer_pays"]},
    }


# Plain `def` endpoints run in FastAPI's thread pool, so slow model calls don't block other requests.
@app.get("/api/bookings")
def waiting_bookings():
    """Every booking still waiting, newest cancellation first, with its rule-based status."""
    with connect() as conn:
        bookings = conn.execute(WAITING + " order by b.cancellation_time desc nulls last, b.booking_id").fetchall()
        flights = conn.execute("select * from flight_seat_availability").fetchall()
    # Status comes from the rules, so every row has one before any model call.
    return [{k: plain(b[k]) for k in LIST_FIELDS} | {"suggestion_status": rebooking.propose(b, flights)[0]}
            for b in bookings]


@app.get("/api/bookings/{booking_id}")
def booking_suggestion(booking_id: str):
    """The one suggestion for a booking, from the model, stored in Supabase until its options change."""
    with connect() as conn:
        booking = get_booking(conn, booking_id)
        status, options, excluded = rebooking.propose(booking, route_flights(conn, booking))
        offered = rebooking.offered(options)  # what the model may pick from; view-only options are for the agent
        fp = ai.fingerprint(booking, status, offered) if offered else None
        stored = fp and conn.execute("select option_key, reason from suggestions where booking_id = %s"
                                     " and fingerprint = %s", [booking_id, fp]).fetchone()
    out = {**{k: plain(booking[k]) for k in LIST_FIELDS + ["waiver_eligible", "fare_class", "agent_note"]},
           "suggestion_status": status, "notices": rebooking.notices(booking, status),
           "documentation_line": rebooking.documentation_line(booking),
           "excluded": [{"flight_no": f["flight_no"], "departure_datetime": plain(f["departure_datetime"]),
                         "reason": r} for f, r in excluded],
           "suggestion": None, "reason": None, "error": None,
           "other_options": [option_view(booking, o) for o in options]}  # view-only; narrowed below
    if not offered:
        return out
    if not stored:
        stored = ai.suggest(booking, status, offered)  # outside the DB connection: this call takes seconds
        if "error" in stored:
            return out | {"error": stored["error"]}
        with connect() as conn:
            conn.execute("insert into suggestions (booking_id, fingerprint, option_key, reason, model)"
                         " values (%s, %s, %s, %s, %s) on conflict (booking_id) do update set"
                         " fingerprint = excluded.fingerprint, option_key = excluded.option_key,"
                         " reason = excluded.reason, model = excluded.model, created_at = now()",
                         [booking_id, fp, stored["option_key"], stored["reason"], ai.env("OPENROUTER_MODEL")])
    option = next(o for o in offered if o["key"] == stored["option_key"])
    return out | {"suggestion": option_view(booking, option), "reason": stored["reason"],
                  "other_options": [v for v in out["other_options"] if v["key"] != option["key"]]}


@app.post("/api/bookings/{booking_id}/confirm")
def confirm(booking_id: str, sent: ConfirmRequest):
    """Records the agent's decision. The booking itself is made in Southwest's own systems."""
    stale = JSONResponse({"error": "Seats changed since this suggestion was made. It has been refreshed."}, 409)
    with connect() as conn, conn.transaction():
        # Row locks make the seat re-check and the seat decrement one step, so two agents can't take the same seats.
        booking = get_booking(conn, booking_id, lock=True)
        if conn.execute("select 1 from booking_decisions where booking_id = %s", [booking_id]).fetchone():
            return JSONResponse({"error": "This booking was already confirmed."}, 409)
        status, options, _ = rebooking.propose(booking, route_flights(conn, booking, lock=True))
        if status != sent.suggestion_status:
            return stale
        result = {"booking_id": booking_id, "lead_passenger_name": booking["lead_passenger_name"],
                  "suggestion_status": status, "waiver_eligible": plain(booking["waiver_eligible"]), "legs": [],
                  "documentation_line": None}
        if status == rebooking.NONE:
            decision = "sent_to_revenue_management"
        else:
            option = next((o for o in rebooking.offered(options) if o["key"] == sent.option_key), None)
            if not option:
                return stale
            decision, line = "rebooked", rebooking.documentation_line(booking)
            for leg in option["legs"]:
                n, f = leg["travelers"], leg["flight"]["flight_no"]
                conn.execute("update flight_seat_availability set open_seats_total = open_seats_total - %(n)s,"
                             " open_seats_adjacent_max = least(open_seats_adjacent_max, open_seats_total - %(n)s)"
                             " where flight_no = %(f)s", {"n": n, "f": f})
                conn.execute("insert into confirmed_rebookings (booking_id, flight_no, seats, documentation_line)"
                             " values (%s, %s, %s, %s)", [booking_id, f, n, line])
            result |= {"legs": option_view(booking, option)["legs"], "documentation_line": line}
        conn.execute("insert into booking_decisions (booking_id, decision, suggestion_status) values (%s, %s, %s)",
                     [booking_id, decision, status])
    return result | {"decision": decision}


# After `npm run build`, the service also serves the built page, so one process is enough.
DIST = Path(__file__).parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="page")
