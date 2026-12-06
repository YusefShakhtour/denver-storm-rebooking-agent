from datetime import datetime
from decimal import Decimal

from rebooking import NONE, READY, SPLIT, documentation_line, notices, offered, propose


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


def seats(option):
    return [(l["flight"]["flight_no"], l["travelers"]) for l in option["legs"]]


def test_other_routes_skipped_and_bad_flights_excluded_with_reasons():
    gap = flight("GAP", adjacent=4)
    gap["open_seats_total"] = None
    flights = [flight("A", dest="LAS"), flight("B", status="cancelled"), flight("C", day=24),
               flight("D", day=18, hour=6), flight("E", total=0), gap, flight("OK", adjacent=4)]
    status, options, excluded = propose(booking(), flights)
    assert (status, keys(options)) == (READY, ["OK"])
    assert [f["flight_no"] for f, _ in excluded] == ["B", "C", "D", "E", "GAP"]
    assert "open_seats_total" in excluded[-1][1]


def test_side_by_side_flights_rank_first_then_earliest():
    flights = [flight("APART_EARLY", hour=8, adjacent=2), flight("TOGETHER_LATE", hour=15, adjacent=4),
               flight("TOGETHER_EARLY", hour=10, adjacent=4), flight("APART_LATE", hour=17, adjacent=1)]
    status, options, _ = propose(booking(), flights)
    assert (status, keys(options)) == (READY, ["TOGETHER_EARLY", "TOGETHER_LATE", "APART_EARLY", "APART_LATE"])
    assert [o["seated_apart"] for o in options] == [False, False, True, True]


def test_party_of_three_with_three_open_but_two_side_by_side_is_not_split():
    # BKG-10090: open_seats_total >= party_size is enough for any party but Rosalind's 4-with-3 case.
    status, options, _ = propose(booking(party_size=3), [flight("WN1078", total=3, adjacent=2)])
    assert (status, seats(options[0]), options[0]["seated_apart"]) == (READY, [("WN1078", 3)], True)


def test_party_of_four_only_splits_when_the_best_flight_has_a_block_of_three():
    # Best flight has a block of 2: whole party on it, seated apart, no split.
    status, options, _ = propose(booking(), [flight("TWO", hour=8, adjacent=2), flight("THREE", hour=12, adjacent=3)])
    assert (status, keys(options)) == (READY, ["TWO"])  # never all four on the block-of-3 flight


def test_party_of_four_with_block_of_three_splits_three_plus_one():
    # Rosalind's acceptance case: never all four on the three-block flight.
    flights = [flight("THREE", hour=8, total=10, adjacent=3), flight("TWO", hour=12, total=5, adjacent=2)]
    status, options, _ = propose(booking(), flights)
    assert status == SPLIT
    assert seats(options[0]) == [("THREE", 3), ("TWO", 1)]
    assert all(l["travelers"] <= l["flight"]["open_seats_total"] for o in options for l in o["legs"])
    assert not options[0]["seated_apart"]


def test_split_puts_the_rest_on_a_flight_where_they_sit_together():
    flights = [flight("BIG", hour=8, total=3, adjacent=3), flight("APART", hour=9, total=2, adjacent=1),
               flight("PAIR", hour=14, total=2, adjacent=2)]
    _, options, _ = propose(booking(party_size=5), flights)
    assert seats(options[0]) == [("BIG", 3), ("PAIR", 2)]


def test_no_option_found_when_nothing_qualifies():
    status, options, excluded = propose(booking(), [flight("X", status="cancelled")])
    assert (status, options, len(excluded)) == (NONE, [], 1)
    assert any("Revenue Management" in n for n in notices(booking(), status))


def test_cost_without_waiver_and_customer_pays():
    f = flight("F", adjacent=4, fare="250")  # 4 x 250 = 1000 against 800 paid
    [o] = propose(booking(), [f])[1]
    assert (o["fare_difference_no_waiver"], o["customer_pays"]) == (200, 0)
    [o] = propose(booking(waiver_eligible=False), [f])[1]
    assert o["customer_pays"] == 200
    [o] = propose(booking(fare_paid_usd=Decimal("2000")), [f])[1]
    assert o["fare_difference_no_waiver"] == 0  # cheaper fare is never refunded (3.1)


def test_flags_notices_and_documentation_line():
    [o] = propose(booking(), [flight("W", adjacent=4, weather=True)])[1]
    assert o["weather_risk"]
    assert any("age" in n for n in notices(booking(), SPLIT))
    assert documentation_line(booking()) == "STORM WAIVER DEN NOV26 BKG-1"
    assert documentation_line(booking(waiver_eligible=False)) is None


def test_split_also_lists_the_best_keep_together_flight_as_view_only():
    # BKG-10050: split 3+1 from the block-of-3 flight, with the later all-together flight for the agent to offer.
    flights = [flight("THREE", day=18, hour=18, total=7, adjacent=3), flight("NEXT", day=19, total=6, adjacent=3),
               flight("APART", day=20, total=4, adjacent=2), flight("TOGETHER", day=21, total=4, adjacent=4)]
    status, options, _ = propose(booking(), flights)
    assert status == SPLIT
    assert [o["key"] for o in options if not o["view_only"]] == ["THREE+NEXT", "THREE+APART", "THREE+TOGETHER"]
    assert (options[-1]["key"], options[-1]["view_only"]) == ("TOGETHER", True)  # side by side beats the earlier APART
    assert offered(options) == options[:-1]


def test_view_only_is_false_everywhere_else():
    _, options, _ = propose(booking(), [flight("A", adjacent=4), flight("B", hour=15, adjacent=2)])
    assert not any(o["view_only"] for o in options)
