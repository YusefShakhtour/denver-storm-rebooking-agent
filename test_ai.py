import io
import json
import urllib.error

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
