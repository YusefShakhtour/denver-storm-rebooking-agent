import io
import json
import urllib.error

import ai
from rebooking import propose
from test_rebooking import booking, flight


def options():
    return propose(booking(), [flight("A", adjacent=4), flight("B", hour=15, adjacent=2, weather=True)])[0]


def fake_reply(text):
    return lambda req, timeout: io.StringIO(json.dumps({"choices": [{"message": {"content": text}}]}))


def test_parses_reply_and_leaves_out_passenger_name(monkeypatch):
    sent = []
    monkeypatch.setattr(ai, "env", lambda name: "key")
    monkeypatch.setattr(ai.urllib.request, "urlopen",
                        lambda req, timeout: sent.append(req.data) or fake_reply(
                            'Sure: {"recommended": "A seats all 4 together.", "others": {"B": "Weather risk."}}')(req, timeout))
    result = ai.summaries(booking(lead_passenger_name="Secret Name"), options())
    assert result == {"recommended": "A seats all 4 together.", "others": {"B": "Weather risk."}}
    assert b"Secret Name" not in sent[0]


def test_errors_come_back_as_text_not_exceptions(monkeypatch):
    def refuse(req, timeout):
        raise urllib.error.HTTPError(ai.URL, 402, "x", {}, io.BytesIO(b'{"error": {"message": "Insufficient credits."}}'))
    monkeypatch.setattr(ai, "env", lambda name: "key")
    monkeypatch.setattr(ai.urllib.request, "urlopen", refuse)
    assert ai.summaries(booking(party_size=3), options()) == {"error": "OpenRouter refused the request: Insufficient credits."}
    monkeypatch.setattr(ai.urllib.request, "urlopen", fake_reply("no json here"))
    assert "failed" in ai.summaries(booking(party_size=2), options())["error"]
