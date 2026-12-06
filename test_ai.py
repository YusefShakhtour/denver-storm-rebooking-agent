import io
import json
import urllib.error

import pytest

import ai
from rebooking import propose
from test_rebooking import booking, flight


def options():
    return propose(booking(), [flight("A", adjacent=4), flight("B", hour=15, adjacent=4, weather=True)])


def reply(text, sent=None):
    def urlopen(req, timeout):
        if sent is not None:
            sent.append(req.data)
        return io.StringIO(json.dumps({"choices": [{"message": {"content": text}}]}))
    return urlopen


def setup(monkeypatch, urlopen):
    monkeypatch.setattr(ai, "env", lambda name: "anthropic/test-model" if name == "OPENROUTER_MODEL" else "key")
    monkeypatch.setattr(ai.urllib.request, "urlopen", urlopen)


def test_model_pick_is_returned_and_passenger_name_not_sent(monkeypatch):
    sent = []
    setup(monkeypatch, reply('Here: {"option_key": "B", "reason": "Customer asked for afternoon."}', sent))
    status, opts, _ = options()
    assert ai.suggest(booking(lead_passenger_name="Secret Name"), status, opts) == \
        {"option_key": "B", "reason": "Customer asked for afternoon."}
    assert b"Secret Name" not in sent[0] and b"anthropic/test-model" in sent[0]


def test_pick_outside_the_rules_is_rejected(monkeypatch):
    setup(monkeypatch, reply('{"option_key": "WN9999", "reason": "made up"}'))
    status, opts, _ = options()
    assert "error" in ai.suggest(booking(), status, opts)


def test_errors_come_back_as_text_not_exceptions(monkeypatch):
    def refuse(req, timeout):
        raise urllib.error.HTTPError(ai.URL, 402, "x", {}, io.BytesIO(b'{"error": {"message": "Insufficient credits."}}'))
    setup(monkeypatch, refuse)
    status, opts, _ = options()
    assert ai.suggest(booking(), status, opts) == {"error": "OpenRouter refused the request: Insufficient credits."}
    setup(monkeypatch, reply("no json here"))
    assert "failed" in ai.suggest(booking(), status, opts)["error"]


def test_fingerprint_changes_when_seats_change(monkeypatch):
    setup(monkeypatch, None)
    status, opts, _ = options()
    before = ai.fingerprint(booking(), status, opts)
    opts[0]["legs"][0]["flight"]["open_seats_total"] -= 1
    assert ai.fingerprint(booking(), status, opts) != before


# --- Rate limit queue and 429 retry -------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def empty_queue(monkeypatch):
    ai._sent.clear()
    yield
    ai._sent.clear()


def rate_limited(reset_in_seconds=3):
    reset_ms = str(int((ai.time.time() + reset_in_seconds) * 1000))
    body = {"error": {"message": "Rate limit exceeded: new accounts are limited to 20 requests per minute",
                      "metadata": {"headers": {"X-RateLimit-Reset": reset_ms}}}}
    return urllib.error.HTTPError(ai.URL, 429, "Too Many Requests", {}, io.BytesIO(json.dumps(body).encode()))


def test_429_waits_for_the_reset_then_retries_once(monkeypatch):
    replies = [rate_limited(3), None]
    def urlopen(req, timeout):
        r = replies.pop(0)
        if r:
            raise r
        return io.StringIO(json.dumps({"choices": [{"message": {"content": '{"option_key": "A", "reason": "ok"}'}}]}))
    setup(monkeypatch, urlopen)
    slept = []
    monkeypatch.setattr(ai.time, "sleep", slept.append)
    status, opts, _ = options()
    assert ai.suggest(booking(), status, opts) == {"option_key": "A", "reason": "ok"}
    assert len(slept) == 1 and 1 <= slept[0] <= 3.5  # waited until X-RateLimit-Reset, not a fixed guess


def test_a_second_429_is_returned_as_an_error(monkeypatch):
    calls = []
    def urlopen(req, timeout):
        calls.append(1)
        raise rate_limited()
    setup(monkeypatch, urlopen)
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    status, opts, _ = options()
    assert ai.suggest(booking(), status, opts)["error"].startswith("OpenRouter refused the request: Rate limit")
    assert len(calls) == 2


def test_retry_wait_uses_retry_after_and_is_capped():
    assert ai.retry_wait({}, {"Retry-After": "7"}) == 7
    assert ai.retry_wait({}, {"X-RateLimit-Reset": str(int((ai.time.time() + 3600) * 1000))}) == ai.MAX_RETRY_WAIT
    assert ai.retry_wait({}, {}) == 5


def test_queue_holds_calls_over_the_limit_until_the_window_frees_up(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(ai.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(ai.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(ai, "RATE_LIMIT", 2)
    for _ in range(2):
        ai.wait_for_slot()
    assert clock[0] == 1000.0  # under the limit: no waiting
    ai.wait_for_slot()
    assert clock[0] == 1000.0 + ai.RATE_WINDOW  # third call waited for the first to leave the window
