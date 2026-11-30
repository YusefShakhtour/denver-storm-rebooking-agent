"""Builds rebooking proposals from REBOOKING_SPEC.md and the waiver bulletin. Proposes only; never books."""
from datetime import datetime

WINDOW_START = datetime(2026, 11, 18)
WINDOW_END = datetime(2026, 11, 24)  # exclusive: travel through 23 Nov (bulletin 2.1)
DOC_LINE = "STORM WAIVER DEN NOV26"
CHECKED_FIELDS = ["departure_datetime", "arrival_datetime", "open_seats_total", "open_seats_adjacent_max",
                  "base_fare_usd", "flight_status", "weather_risk_flag"]


def same_route(booking, flight):
    return (flight["origin_airport"], flight["destination_airport"]) == \
        (booking["origin_airport"], booking["destination_airport"])


def exclusion(booking, flight):
    """Why a flight can't be offered, or None. Missing values never exclude a flight (they are flagged)."""
    dep = flight["departure_datetime"]
    if flight["flight_status"] == "cancelled":
        return "Flight cancelled (2.3)"
    if dep and not WINDOW_START <= dep < WINDOW_END:
        return "Outside 18-23 Nov travel window (2.1)"
    earliest = booking["earliest_acceptable_departure"]
    if dep and earliest and dep < earliest:
        return "Departs before customer's earliest acceptable time (2.4)"
    if flight["open_seats_total"] == 0:
        return "No open seats"
    return None


def missing(flight):
    return [f for f in CHECKED_FIELDS if flight[f] is None]


def leg_cost(flight, seats):
    return None if flight["base_fare_usd"] is None else flight["base_fare_usd"] * seats


def make_option(booking, legs):
    """legs: [(flight, seats)]. Returns everything the agent sees for one choice."""
    party = booking["party_size"]
    first = legs[0][0]
    costs = [leg_cost(f, n) for f, n in legs]
    paid = booking["fare_paid_usd"]
    no_waiver = None if None in costs or paid is None else max(sum(costs) - paid, 0)
    eligible = booking["waiver_eligible"]
    adjacent = first["open_seats_adjacent_max"]
    split = party > 1 and party > (adjacent or 0)
    return {
        "key": "+".join(f["flight_no"] for f, _ in legs),
        "legs": [{"flight": f, "seats": n} for f, n in legs],
        "weather_risk": any(f["weather_risk_flag"] for f, _ in legs),
        "delayed": any(f["flight_status"] == "delayed" for f, _ in legs),
        # Unknown adjacency counts as a split risk until the agent checks the seat map.
        "split_seating": party > 1 and any(f["open_seats_adjacent_max"] is None or n > f["open_seats_adjacent_max"]
                                           for f, n in legs),
        "multiple_flights": len(legs) > 1,
        "missing": sorted({m for f, _ in legs for m in missing(f)}),
        "fare_difference_no_waiver": no_waiver,
        "customer_pays": 0 if eligible else no_waiver,
        # Together first by departure; once a party must split, most adjacent seats first (spec).
        "sort": (len(legs) > 1, adjacent is None, split, -(adjacent or 0) if split else 0,
                 first["departure_datetime"] or datetime.max),
    }


def propose(booking, flights):
    """Returns (options best-first, excluded flights with reasons). Other routes are skipped."""
    route = [f for f in flights if same_route(booking, f)]
    excluded = [(f, r) for f in route if (r := exclusion(booking, f))]
    usable = [f for f in route if not exclusion(booking, f)]
    party = booking["party_size"]
    options = []
    for f in usable:
        seats = f["open_seats_total"]
        if seats is None or seats >= party:
            options.append(make_option(booking, [(f, party)]))
            continue
        # Party doesn't fit: overflow goes on the other flight with the most adjacent seats that fits the rest.
        rest = party - seats
        overflow = sorted((o for o in usable if o is not f and (o["open_seats_total"] or 0) >= rest),
                          key=lambda o: (-(o["open_seats_adjacent_max"] or 0), o["departure_datetime"] or datetime.max))
        # shortcut: overflow uses one extra flight only; add 3+ flight splits if parties of 6+ start failing here.
        if overflow:
            options.append(make_option(booking, [(f, seats), (overflow[0], rest)]))
    options.sort(key=lambda o: o["sort"])
    return options, excluded


def notices(booking, options):
    """Booking-level facts the agent must see before offering anything."""
    out = []
    if booking["waiver_eligible"] is False:
        out.append("Not waiver eligible: original fare rules apply and any fare difference is collected (4.1).")
    elif booking["waiver_eligible"] is None:
        out.append("Waiver flag is missing: check eligibility before quoting a fare.")
    if booking["party_size"] > 1:
        out.append("Before any split goes to the family, check each traveler's age and keep everyone under 18 "
                   "on a flight with an adult. Offer a whole-party flight first.")
    if booking["travels_with_infant"]:
        out.append("Infant on this booking.")
    if booking["onward_connection_flight_no"]:
        out.append(f"Onward connection {booking['onward_connection_flight_no']}: check the new arrival leaves time for it.")
    if booking["needs_wheelchair_assist"]:
        out.append("Wheelchair assistance needed.")
    if not options:
        out.append("No flight meets the waiver rules. Send this request to Revenue Management (2.5, 4.3).")
    return out


def documentation_line(booking):
    return f"{DOC_LINE} {booking['booking_id']}" if booking["waiver_eligible"] else None
