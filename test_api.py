"""Tests for the FastAPI rebooking service against a real Postgres (never the live Supabase tables).

Needs TEST_DATABASE_URL, e.g. a throwaway container (see README):
    docker run -d --name rebooking-test-db -e POSTGRES_PASSWORD=test -p 54329:5432 postgres:16-alpine
    TEST_DATABASE_URL=postgresql://postgres:test@localhost:54329/postgres python -m pytest
Each test builds the tables from schema.sql in its own schema and drops it afterwards.
The OpenRouter call is replaced by a stand-in, so no model requests are made.
"""
import os

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

import ai
import app
from db import ROOT

URL = os.environ.get("TEST_DATABASE_URL")
SCHEMA = "rebooking_api_test"
pytestmark = pytest.mark.skipif(not URL, reason="Set TEST_DATABASE_URL to a Postgres you can write to (see README)")

FLIGHT_COLS = ["flight_no", "origin_airport", "destination_airport", "departure_datetime", "arrival_datetime",
               "open_seats_total", "open_seats_adjacent_max", "fare_class_open", "base_fare_usd", "flight_status",
               "weather_risk_flag"]
FLIGHTS = [
    # DEN-PHX: READY seats 2 side by side; PHX2 is later, delayed, weather risk.
    ("PHX1", "DEN", "PHX", "2026-11-19 10:00", "2026-11-19 12:00", 5, 2, "Anytime", 200, "scheduled", False),
    ("PHX2", "DEN", "PHX", "2026-11-20 10:00", "2026-11-20 12:00", 4, 1, "Wanna Get Away", 150, "delayed", True),
    # DEN-LAX: SPLIT is a party of 4 whose earliest flight with 4+ seats has a block of exactly 3.
    ("LAX1", "DEN", "LAX", "2026-11-18 18:00", "2026-11-18 19:30", 7, 3, "Anytime", 250, "scheduled", False),
    ("LAX2", "DEN", "LAX", "2026-11-19 13:00", "2026-11-19 14:30", 6, 3, "Anytime", 250, "scheduled", False),
    ("LAX3", "DEN", "LAX", "2026-11-21 13:00", "2026-11-21 14:30", 4, 4, "Anytime", 250, "scheduled", False),
    # PHX-DEN: NONE's only flight is cancelled.
    ("DEN1", "PHX", "DEN", "2026-11-19 09:00", "2026-11-19 11:00", 0, 0, "Anytime", 200, "cancelled", False),
]
BOOKING_COLS = ["booking_id", "party_size", "lead_passenger_name", "origin_airport", "destination_airport",
                "cancellation_time", "fare_class", "fare_paid_usd", "waiver_eligible", "earliest_acceptable_departure"]
BOOKINGS = [
    ("READY", 2, "A. Ready", "DEN", "PHX", "2026-11-16 10:00", "Wanna Get Away", 300, True, "2026-11-18 08:00"),
    ("SPLIT", 4, "B. Split", "DEN", "LAX", "2026-11-17 09:00", "Wanna Get Away", 800, True, "2026-11-18 08:00"),
    ("NONE", 3, "C. None", "PHX", "DEN", "2026-11-15 08:00", "Anytime", 600, False, "2026-11-18 08:00"),
]


def test_connect():
    """Stands in for db.connect: same row shape, but every query runs inside the test schema."""
    conn = psycopg.connect(URL, row_factory=dict_row)
    conn.execute(f"set search_path to {SCHEMA}")
    conn.commit()  # committed, so the setting survives later rollbacks on this connection
    return conn


test_connect.__test__ = False  # a helper, not a test


@pytest.fixture
def db(monkeypatch):
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(f"drop schema if exists {SCHEMA} cascade")
        admin.execute(f"create schema {SCHEMA}")
    with test_connect() as conn:
        # schema.sql starts by dropping tables; make sure that can only reach the test schema.
        assert conn.execute("select current_schema() s").fetchone()["s"] == SCHEMA
        conn.execute((ROOT / "schema.sql").read_text())
        for table, cols, rows in [("flight_seat_availability", FLIGHT_COLS, FLIGHTS),
                                  ("cancelled_bookings", BOOKING_COLS, BOOKINGS)]:
            with conn.cursor() as cur:
                cur.executemany(f"insert into {table} ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})", rows)
    monkeypatch.setattr(app, "connect", test_connect)
    yield test_connect
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(f"drop schema if exists {SCHEMA} cascade")


class FakeModel:
    """Replaces ai.suggest: records which bookings were sent, picks the first option unless told otherwise."""

    def __init__(self):
        self.calls, self.offered, self.reply = [], [], None

    def __call__(self, booking, status, options):
        self.calls.append(booking["booking_id"])
        self.offered.append([o["key"] for o in options])
        return self.reply or {"option_key": options[0]["key"], "reason": "First ranked option."}


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(ai, "suggest", fake)
    monkeypatch.setattr(ai, "env", lambda name: "test-model")  # fingerprint() and the stored model name
    return fake


@pytest.fixture
def client(db, model):
    return TestClient(app.app)


def rows(sql, *args):
    with test_connect() as conn:
        return conn.execute(sql, args).fetchall()


def seats(flight_no):
    return rows("select open_seats_total from flight_seat_availability where flight_no = %s", flight_no)[0]["open_seats_total"]


def confirm(client, booking_id, status, key=None):
    return client.post(f"/api/bookings/{booking_id}/confirm", json={"suggestion_status": status, "option_key": key})


# --- Waiting list ---------------------------------------------------------------------------------------------

def test_list_is_newest_cancellation_first_with_rule_status(client, model):
    body = client.get("/api/bookings").json()
    assert [(b["booking_id"], b["suggestion_status"]) for b in body] == [
        ("SPLIT", "split_party_confirm"), ("READY", "ready_to_confirm"), ("NONE", "no_option_found")]
    assert set(body[0]) == {"booking_id", "lead_passenger_name", "party_size", "origin_airport", "destination_airport",
                            "earliest_acceptable_departure", "cancellation_time", "suggestion_status"}
    assert model.calls == []  # the list never waits on the model


# --- Suggestion -----------------------------------------------------------------------------------------------

def test_suggestion_comes_from_the_model_and_is_stored_then_reused(client, model):
    first = client.get("/api/bookings/READY").json()
    assert (first["suggestion"]["key"], first["reason"], first["error"]) == ("PHX1", "First ranked option.", None)
    assert [o["key"] for o in first["other_options"]] == ["PHX2"]  # view-only, without the suggestion
    assert first["other_options"][0]["weather_risk"] is True and first["other_options"][0]["delayed"] is True
    assert first["suggestion"]["seated_apart"] is False  # real booleans, not "yes"/"no"
    assert rows("select option_key, model from suggestions") == [{"option_key": "PHX1", "model": "test-model"}]

    again = client.get("/api/bookings/READY").json()
    assert again["suggestion"]["key"] == "PHX1"
    assert model.calls == ["READY"]  # second load reused the stored pick


def test_model_is_asked_again_when_seats_change(client, model):
    client.get("/api/bookings/READY")
    with test_connect() as conn:
        conn.execute("update flight_seat_availability set open_seats_total = 3 where flight_no = 'PHX1'")
    client.get("/api/bookings/READY")
    assert model.calls == ["READY", "READY"]


def test_model_can_pick_any_rule_passing_option(client, model):
    model.reply = {"option_key": "PHX2", "reason": "Customer prefers the 20th."}
    body = client.get("/api/bookings/READY").json()
    assert body["suggestion"]["key"] == "PHX2"
    assert [o["key"] for o in body["other_options"]] == ["PHX1"]


def test_model_error_is_shown_and_not_stored(client, model):
    model.reply = {"error": "OpenRouter refused the request: rate limited"}
    body = client.get("/api/bookings/READY").json()
    assert body["error"] == "OpenRouter refused the request: rate limited"
    assert body["suggestion"] is None
    assert [o["key"] for o in body["other_options"]] == ["PHX1", "PHX2"]  # agent can still see the options
    assert rows("select * from suggestions") == []


def test_split_suggestion_puts_three_with_the_lead_on_the_block_of_three(client, model):
    legs = client.get("/api/bookings/SPLIT").json()["suggestion"]["legs"]
    assert [(l["flight_no"], l["travelers"], l["includes_lead_passenger"]) for l in legs] == \
        [("LAX1", 3, True), ("LAX2", 1, False)]
    assert all(l["travelers"] <= l["open_seats_total"] for l in legs)


def test_split_lists_the_keep_together_flight_view_only_and_never_offers_it_to_the_model(client, model):
    body = client.get("/api/bookings/SPLIT").json()
    together = body["other_options"][-1]
    assert (together["key"], together["view_only"], together["seated_apart"]) == ("LAX3", True, False)
    assert [l["travelers"] for l in together["legs"]] == [4]
    assert not any(o["view_only"] for o in body["other_options"][:-1])
    assert "LAX3" not in model.offered[0]  # the model only picks among splits, so the status stays split
    assert body["suggestion_status"] == "split_party_confirm"


def test_keep_together_option_cannot_be_confirmed(client, model):
    client.get("/api/bookings/SPLIT")
    r = confirm(client, "SPLIT", "split_party_confirm", "LAX3")
    assert r.status_code == 409
    assert rows("select * from booking_decisions") == [] and seats("LAX3") == 4


def test_no_option_found_states_why_without_a_model_call(client, model):
    body = client.get("/api/bookings/NONE").json()
    assert (body["suggestion_status"], body["suggestion"], body["other_options"]) == ("no_option_found", None, [])
    assert body["excluded"] == [{"flight_no": "DEN1", "departure_datetime": "2026-11-19 09:00",
                                 "reason": "Flight cancelled (2.3)"}]
    assert any("Revenue Management" in n for n in body["notices"])
    assert model.calls == []


def test_unknown_booking_is_404(client):
    assert client.get("/api/bookings/NOPE").status_code == 404
    assert confirm(client, "NOPE", "ready_to_confirm", "X").status_code == 404


# --- Confirm --------------------------------------------------------------------------------------------------

def test_split_confirm_records_the_decision_takes_seats_and_leaves_the_list(client, model):
    key = client.get("/api/bookings/SPLIT").json()["suggestion"]["key"]
    r = confirm(client, "SPLIT", "split_party_confirm", key)
    assert r.status_code == 200
    body = r.json()
    assert (body["decision"], body["suggestion_status"]) == ("rebooked", "split_party_confirm")
    assert [(l["flight_no"], l["travelers"]) for l in body["legs"]] == [("LAX1", 3), ("LAX2", 1)]
    assert body["documentation_line"] == "STORM WAIVER DEN NOV26 SPLIT"

    assert (seats("LAX1"), seats("LAX2")) == (4, 5)
    assert rows("select flight_no, seats from confirmed_rebookings order by flight_no") == [
        {"flight_no": "LAX1", "seats": 3}, {"flight_no": "LAX2", "seats": 1}]
    assert rows("select decision from booking_decisions where booking_id = 'SPLIT'") == [{"decision": "rebooked"}]
    assert "SPLIT" not in [b["booking_id"] for b in client.get("/api/bookings").json()]


def test_ineligible_booking_gets_no_documentation_line(client, model):
    with test_connect() as conn:
        conn.execute("update cancelled_bookings set waiver_eligible = false where booking_id = 'READY'")
    r = confirm(client, "READY", "ready_to_confirm", "PHX1")
    assert r.status_code == 200 and r.json()["documentation_line"] is None


def test_confirming_twice_is_refused(client, model):
    assert confirm(client, "READY", "ready_to_confirm", "PHX1").status_code == 200
    r = confirm(client, "READY", "ready_to_confirm", "PHX1")
    assert (r.status_code, r.json()["error"]) == (409, "This booking was already confirmed.")
    assert seats("PHX1") == 3  # taken once, not twice


@pytest.mark.parametrize("status, key", [
    ("ready_to_confirm", "NOT-A-FLIGHT"),   # option that doesn't pass the rules
    ("split_party_confirm", "PHX1"),        # status the page no longer matches
])
def test_stale_or_invalid_confirm_is_refused_and_records_nothing(client, model, status, key):
    r = confirm(client, "READY", status, key)
    assert r.status_code == 409
    assert rows("select * from booking_decisions") == [] and rows("select * from confirmed_rebookings") == []
    assert seats("PHX1") == 5


def test_confirm_rechecks_seats_taken_since_the_suggestion(client, model):
    key = client.get("/api/bookings/SPLIT").json()["suggestion"]["key"]
    with test_connect() as conn:  # another agent takes LAX2's seats meanwhile
        conn.execute("update flight_seat_availability set open_seats_total = 0 where flight_no = 'LAX2'")
    r = confirm(client, "SPLIT", "split_party_confirm", key)
    assert r.status_code == 409
    assert rows("select * from confirmed_rebookings") == [] and seats("LAX1") == 7


def test_no_option_found_confirm_sends_to_revenue_management(client, model):
    r = confirm(client, "NONE", "no_option_found")
    assert r.status_code == 200
    assert (r.json()["decision"], r.json()["legs"]) == ("sent_to_revenue_management", [])
    assert rows("select decision from booking_decisions") == [{"decision": "sent_to_revenue_management"}]
    assert rows("select * from confirmed_rebookings") == []
    assert "NONE" not in [b["booking_id"] for b in client.get("/api/bookings").json()]
