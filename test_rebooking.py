from datetime import datetime
from decimal import Decimal

from rebooking import propose, notices, documentation_line


def booking(**kw):
    b = dict(booking_id="BKG-1", party_size=4, origin_airport="DEN", destination_airport="PHX",
             fare_paid_usd=Decimal("800"), waiver_eligible=True, earliest_acceptable_departure=datetime(2026, 11, 18, 8),
             travels_with_infant=False, onward_connection_flight_no=None, needs_wheelchair_assist=False,
             fare_class="Wanna Get Away", has_checked_bags=False, agent_note=None)
    return b | kw


def flight(no, day=19, hour=9, total=10, adjacent=3, fare="250", status="scheduled", weather=False, dest="PHX"):
    return dict(flight_no=no, origin_airport="DEN", destination_airport=dest,
                departure_datetime=datetime(2026, 11, day, hour), arrival_datetime=datetime(2026, 11, day, hour + 2),
                open_seats_total=total, open_seats_adjacent_max=adjacent,
                base_fare_usd=Decimal(fare) if fare else None, flight_status=status, weather_risk_flag=weather)


def keys(options):
    return [o["key"] for o in options]


def test_other_routes_skipped_and_bad_flights_excluded_with_reasons():
    flights = [flight("A", dest="LAS"), flight("B", status="cancelled"), flight("C", day=24),
               flight("D", day=18, hour=6), flight("E", total=0), flight("OK", adjacent=4)]
    options, excluded = propose(booking(), flights)
    assert keys(options) == ["OK"]
    assert [f["flight_no"] for f, _ in excluded] == ["B", "C", "D", "E"]


def test_missing_info_is_still_presented_and_flagged():
    f = flight("M", adjacent=4, fare=None)
    f["flight_status"] = None
    [o], _ = propose(booking(), [f])
    assert o["missing"] == ["base_fare_usd", "flight_status"]
    assert o["fare_difference_no_waiver"] is None


def test_together_first_by_departure_then_splits_by_most_adjacent():
    flights = [flight("SPLIT2", hour=7, adjacent=2), flight("LATE", hour=15, adjacent=4),
               flight("EARLY", hour=10, adjacent=4), flight("SPLIT3", hour=17, adjacent=3)]
    options, _ = propose(booking(), flights)
    assert keys(options) == ["EARLY", "LATE", "SPLIT3", "SPLIT2"]
    assert [o["split_seating"] for o in options] == [False, False, True, True]


def test_party_that_does_not_fit_overflows_to_flight_with_most_adjacent_seats():
    flights = [flight("SMALL", hour=8, total=3, adjacent=3), flight("X", hour=12, adjacent=2),
               flight("Y", hour=14, adjacent=3)]
    options, _ = propose(booking(), flights)
    multi = next(o for o in options if o["multiple_flights"])
    assert multi["key"] == "SMALL+Y"
    assert [leg["seats"] for leg in multi["legs"]] == [3, 1]
    assert options[-1] is multi


def test_cost_without_waiver_and_customer_pays():
    f = flight("F", adjacent=4, fare="250")  # 4 x 250 = 1000 against 800 paid
    [o], _ = propose(booking(), [f])
    assert (o["fare_difference_no_waiver"], o["customer_pays"]) == (200, 0)
    [o], _ = propose(booking(waiver_eligible=False), [f])
    assert o["customer_pays"] == 200
    [o], _ = propose(booking(fare_paid_usd=Decimal("2000")), [f])
    assert o["fare_difference_no_waiver"] == 0  # cheaper fare is never refunded (3.1)


def test_weather_flag_and_notices():
    [o], _ = propose(booking(), [flight("W", adjacent=4, weather=True)])
    assert o["weather_risk"]
    assert any("Revenue Management" in n for n in notices(booking(), []))
    assert any("age" in n for n in notices(booking(), [o]))
    assert documentation_line(booking()) == "STORM WAIVER DEN NOV26 BKG-1"
    assert documentation_line(booking(waiver_eligible=False)) is None
