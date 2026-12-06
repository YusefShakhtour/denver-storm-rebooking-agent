"""Finds the rebooking options that meet SPEC.md and the waiver bulletin. Suggests only; never books."""
from datetime import datetime

WINDOW_START = datetime(2026, 11, 18)
WINDOW_END = datetime(2026, 11, 24)  # exclusive: travel through 23 Nov (bulletin 2.1)
DOC_LINE = "STORM WAIVER DEN NOV26"
REQUIRED_FIELDS = ["departure_datetime", "open_seats_total", "flight_status"]  # can't check the rules without these
FLAGGED_FIELDS = ["arrival_datetime", "open_seats_adjacent_max", "base_fare_usd", "weather_risk_flag"]

READY, SPLIT, NONE = "ready_to_confirm", "split_party_confirm", "no_option_found"


def same_route(booking, flight):
    return (flight["origin_airport"], flight["destination_airport"]) == \
        (booking["origin_airport"], booking["destination_airport"])


def exclusion(booking, flight):
    """Why a flight can't be suggested, or None."""
    gaps = [f for f in REQUIRED_FIELDS if flight[f] is None]
    if gaps:
        return f"Missing {', '.join(gaps)}: check this flight by hand"
    dep = flight["departure_datetime"]
    if flight["flight_status"] == "cancelled":
        return "Flight cancelled (2.3)"
    if not WINDOW_START <= dep < WINDOW_END:
        return "Outside 18-23 Nov travel window (2.1)"
    earliest = booking["earliest_acceptable_departure"]
    if earliest and dep < earliest:
        return "Departs before customer's earliest acceptable time (2.4)"
    if flight["open_seats_total"] == 0:
        return "No open seats"
    return None


def block(flight):
    """Largest group that can sit side by side. A single open seat is a block of one."""
    return min(max(flight["open_seats_adjacent_max"] or 0, 1), flight["open_seats_total"])


def make_option(booking, legs):
    """legs: [(flight, travelers)], lead passenger on the first leg. Everything the agent sees for one choice."""
    costs = [None if f["base_fare_usd"] is None else f["base_fare_usd"] * n for f, n in legs]
    paid = booking["fare_paid_usd"]
    no_waiver = None if None in costs or paid is None else max(sum(costs) - paid, 0)
    return {
        "key": "+".join(f["flight_no"] for f, _ in legs),
        "legs": [{"flight": f, "travelers": n} for f, n in legs],
        "weather_risk": any(f["weather_risk_flag"] for f, _ in legs),
        "delayed": any(f["flight_status"] == "delayed" for f, _ in legs),
        "seated_apart": any(n > 1 and n > block(f) for f, n in legs),
        "missing": sorted({m for f, _ in legs for m in FLAGGED_FIELDS if f[m] is None}),
        "fare_difference_no_waiver": no_waiver,
        "customer_pays": 0 if booking["waiver_eligible"] else no_waiver,
        "view_only": False,  # True: shown to the agent under Other options, never offered to the model or confirmable
    }


def propose(booking, flights):
    """Returns (suggestion_status, options best-first, excluded [(flight, reason)]). Other routes are skipped.
    Options with view_only=True come last; the model and Confirm use only the others (see offered())."""
    route = [f for f in flights if same_route(booking, f)]
    excluded = [(f, r) for f in route if (r := exclusion(booking, f))]
    usable = [f for f in route if not exclusion(booking, f)]
    party = booking["party_size"]
    by_departure = lambda f: f["departure_datetime"]
    fits = sorted((f for f in usable if f["open_seats_total"] >= party), key=by_departure)

    # Acceptance criteria: a party of 4 whose best flight has a side-by-side block of exactly 3 is split:
    # 3 (lead passenger included) together on that flight, the 4th on another flight. Never all 4 on it.
    must_split = lambda f: party == 4 and block(f) == 3
    # Any other party: one flight with open_seats_total >= party_size. Flights that seat everyone side by side
    # come first, then the rest; earliest first within each. Seats not side by side are flagged, not split.
    whole = [make_option(booking, [(f, party)]) for f in sorted(fits, key=lambda f: block(f) < party)
             if not must_split(f)]

    if fits and must_split(fits[0]):
        others = sorted((g for g in usable if g is not fits[0]), key=by_departure)
        if others:
            splits = [make_option(booking, [(fits[0], 3), (g, 1)]) for g in others]
            # The best keep-together flight, usually later, so the agent can offer it if the family asks.
            # View only: the suggestion stays the split and there is still one Confirm per booking.
            return SPLIT, splits + [whole[0] | {"view_only": True}] if whole else splits, excluded

    if whole:
        return READY, whole, excluded

    # No single flight has the seats: as many as fit on the flight with the most side-by-side seats
    # (lead passenger included), the rest on a second flight with enough open seats.
    splits = []
    for f in sorted(usable, key=lambda f: (-block(f), f["departure_datetime"])):
        rest = party - f["open_seats_total"]
        others = sorted((g for g in usable if g is not f and g["open_seats_total"] >= rest),
                        key=lambda g: (block(g) < rest, -block(g), g["departure_datetime"]))
        # shortcut: at most two flights per split; parties too big for that come back as no_option_found.
        if others:
            splits.append(make_option(booking, [(f, f["open_seats_total"]), (others[0], rest)]))
    return (SPLIT, splits, excluded) if splits else (NONE, [], excluded)


def offered(options):
    """The options the model may pick from and Confirm may accept."""
    return [o for o in options if not o["view_only"]]


def notices(booking, status):
    """Booking-level facts the agent must see before confirming."""
    out = []
    if booking["waiver_eligible"] is False:
        out.append("Not waiver eligible: original fare rules apply and any fare difference is collected (4.1).")
    elif booking["waiver_eligible"] is None:
        out.append("Waiver flag is missing: check eligibility before quoting a fare.")
    if status == SPLIT:
        out.append("Split party: confirm the split with the family and check each traveler's age first. "
                   "Anyone under 18 must fly with an adult.")
    if booking["travels_with_infant"]:
        out.append("Infant on this booking.")
    if booking["onward_connection_flight_no"]:
        out.append(f"Onward connection {booking['onward_connection_flight_no']}: check the new arrival leaves time for it.")
    if booking["needs_wheelchair_assist"]:
        out.append("Wheelchair assistance needed.")
    if status == NONE:
        out.append("No flight met the rules. Confirm sends this booking to Revenue Management (2.5, 4.3).")
    return out


def documentation_line(booking):
    return f"{DOC_LINE} {booking['booking_id']}" if booking["waiver_eligible"] else None
