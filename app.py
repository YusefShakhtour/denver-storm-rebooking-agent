import secrets
from datetime import datetime
from decimal import Decimal

from flask import Flask, flash, redirect, render_template, request, url_for, abort

import ai
import rebooking
from db import connect

app = Flask(__name__)
app.secret_key = secrets.token_hex(16)
# Keep CSV column order in the grids: both Jinja's tojson and Flask's JSON sort keys by default.
app.jinja_env.policies["json.dumps_kwargs"] = {}
app.json.sort_keys = False


@app.template_filter("cell")
def cell(value):
    if value is None:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%b %d %H:%M")
    if isinstance(value, bool):
        return "yes" if value else "no"
    return value


def grid_rows(rows):
    """JSON-safe rows for AG Grid: sortable date text, real numbers, yes/no for flags."""
    def value(v):
        if isinstance(v, datetime):
            return v.strftime("%Y-%m-%d %H:%M")
        if isinstance(v, bool):
            return "yes" if v else "no"
        return float(v) if isinstance(v, Decimal) else v
    return [{k: value(v) for k, v in r.items()} for r in rows]


def get_booking(conn, booking_id, lock=False):
    booking = conn.execute("select * from cancelled_bookings where booking_id = %s" + (" for update" if lock else ""),
                           [booking_id]).fetchone()
    return booking or abort(404)


def route_flights(conn, booking, lock=False):
    return conn.execute("select * from flight_seat_availability where origin_airport = %s and destination_airport = %s"
                        " order by departure_datetime nulls last" + (" for update" if lock else ""),
                        [booking["origin_airport"], booking["destination_airport"]]).fetchall()


def confirmations(conn, booking_id):
    return conn.execute("select * from confirmed_rebookings where booking_id = %s order by flight_no",
                        [booking_id]).fetchall()


@app.get("/")
def bookings():
    with connect() as conn:
        rows = conn.execute("select * from cancelled_bookings order by booking_id").fetchall()
        done = {r["booking_id"]: r["flights"] for r in conn.execute(
            "select booking_id, string_agg(flight_no, ' + ') flights from confirmed_rebookings group by booking_id")}
    rows = [{"status": f"Rebooked {done[r['booking_id']]}" if r["booking_id"] in done else "Open"} | r for r in rows]
    return render_template("bookings.html", rows=grid_rows(rows), tab="bookings")


@app.get("/flights")
def flights():
    booking_id = request.args.get("booking")
    with connect() as conn:
        if booking_id:
            booking = get_booking(conn, booking_id)
            rows = route_flights(conn, booking)
        else:
            booking, rows = None, conn.execute(
                "select * from flight_seat_availability order by origin_airport, destination_airport, departure_datetime").fetchall()
    return render_template("flights.html", booking=booking, rows=grid_rows(rows), tab="flights")


@app.get("/proposal/<booking_id>")
def proposal(booking_id):
    with connect() as conn:
        booking = get_booking(conn, booking_id)
        options, excluded = rebooking.propose(booking, route_flights(conn, booking))
        confirmed = confirmations(conn, booking_id)
    return render_template("proposal.html", booking=booking, options=options, excluded=excluded, confirmed=confirmed,
                           notices=rebooking.notices(booking, options), tab="proposal")


@app.get("/proposal/<booking_id>/summaries")
def proposal_summaries(booking_id):
    # Fetched by the page after it loads, so a slow or failing model never blocks the proposal.
    with connect() as conn:
        booking = get_booking(conn, booking_id)
        options, _ = rebooking.propose(booking, route_flights(conn, booking))
    return ai.summaries(booking, options)


@app.post("/proposal/<booking_id>/confirm")
def confirm(booking_id):
    key = request.form.get("option")
    if not key or not request.form.get("agreed"):
        flash("Pick a flight and tick the box once the customer has agreed.", "error")
        return redirect(url_for("proposal", booking_id=booking_id))
    with connect() as conn, conn.transaction():
        # Row locks make the seat re-check and the seat decrement one step, so two agents can't take the same seats.
        booking = get_booking(conn, booking_id, lock=True)
        if confirmations(conn, booking_id):
            flash("This booking is already rebooked.", "error")
            return redirect(url_for("proposal", booking_id=booking_id))
        options, _ = rebooking.propose(booking, route_flights(conn, booking, lock=True))
        option = next((o for o in options if o["key"] == key), None)
        if not option:
            flash(f"{key} no longer has the seats for this party. The list below is refreshed.", "error")
            return redirect(url_for("proposal", booking_id=booking_id))
        if any(leg["flight"]["open_seats_total"] is None or leg["flight"]["departure_datetime"] is None
               for leg in option["legs"]):
            flash(f"{key} is missing its seat count or departure time, so it can't be confirmed here. "
                  "Check the flight and book it manually.", "error")
            return redirect(url_for("proposal", booking_id=booking_id))
        line = rebooking.documentation_line(booking)
        for leg in option["legs"]:
            conn.execute("update flight_seat_availability set open_seats_total = open_seats_total - %(n)s,"
                         " open_seats_adjacent_max = least(open_seats_adjacent_max, open_seats_total - %(n)s)"
                         " where flight_no = %(f)s", {"n": leg["seats"], "f": leg["flight"]["flight_no"]})
            conn.execute("insert into confirmed_rebookings (booking_id, flight_no, seats, documentation_line)"
                         " values (%s, %s, %s, %s)", [booking_id, leg["flight"]["flight_no"], leg["seats"], line])
    flash(f"Rebooked {booking_id} on {key}.", "ok")
    return redirect(url_for("proposal", booking_id=booking_id))


if __name__ == "__main__":
    app.run(debug=True)
