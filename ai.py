"""AI-written explanations for a proposal. The rules pick the recommended flight; the model only explains."""
import json
import urllib.error
import urllib.request

from db import env

MODEL = "anthropic/claude-opus-5.5"
URL = "https://openrouter.ai/api/v1/chat/completions"
BOOKING_FIELDS = ["party_size", "fare_class", "fare_paid_usd", "waiver_eligible", "earliest_acceptable_departure",
                  "travels_with_infant", "needs_wheelchair_assist", "onward_connection_flight_no",
                  "has_checked_bags", "agent_note"]  # passenger name is left out on purpose

SYSTEM = """You help airline contact center agents rebook customers after the Denver snowstorm.
You are given one cancelled booking and the rebooking options that already passed the waiver rules, best first.
The first option is the recommended one. Rules decided that; do not change it.
Ranking rules: a flight that seats the whole party together comes first, earliest departure first. A party is split
only if the family refuses that, and then flights with more adjacent seats come first. Anyone under 18 must fly with
an adult. Weather risk and delays are flags for the agent, not reasons to drop a flight.
Write for a busy agent: plain sentences, no headings, 1-3 sentences each, using only facts in the data.
Mention times, seat issues, weather risk, delays, missing information and cost where they matter.
Reply with JSON only: {"recommended": "<why this option beats the others>",
"others": {"<option key>": "<its issues and why it was not recommended>", ...}} with every other option key."""

_cache = {}


def _plain(value):
    return value.isoformat() if hasattr(value, "isoformat") else float(value) if hasattr(value, "as_tuple") else value


def payload(booking, options):
    return {
        "booking": {k: _plain(booking[k]) for k in BOOKING_FIELDS},
        "options": [{
            "key": o["key"],
            "legs": [{"flight_no": l["flight"]["flight_no"], "travelers": l["seats"],
                      "departs": _plain(l["flight"]["departure_datetime"]), "arrives": _plain(l["flight"]["arrival_datetime"]),
                      "status": l["flight"]["flight_status"], "open_seats": l["flight"]["open_seats_total"],
                      "adjacent_seats": l["flight"]["open_seats_adjacent_max"]} for l in o["legs"]],
            "weather_risk": o["weather_risk"], "cannot_sit_together": o["split_seating"],
            "party_split_across_flights": o["multiple_flights"], "missing_info": o["missing"],
            "fare_difference_without_waiver": _plain(o["fare_difference_no_waiver"]),
            "customer_pays": _plain(o["customer_pays"]),
        } for o in options],
    }


def summaries(booking, options):
    """Returns {"recommended": str, "others": {key: str}} or {"error": str}. Never raises."""
    if not options:
        return {"error": "No options to summarize."}
    data = payload(booking, options)
    cache_key = json.dumps(data, sort_keys=True)  # same booking and same seats -> reuse; any seat change -> new call
    if cache_key in _cache:
        return _cache[cache_key]
    body = {"model": MODEL, "max_tokens": 2000,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": json.dumps(data)}]}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {env('OPEN_ROUTER_API_KEY')}", "Content-Type": "application/json"})
    try:
        text = json.load(urllib.request.urlopen(req, timeout=90))["choices"][0]["message"]["content"]
        result = json.loads(text[text.index("{"):text.rindex("}") + 1])
        if not isinstance(result.get("recommended"), str) or not isinstance(result.get("others"), dict):
            raise ValueError("unexpected reply shape")
    except urllib.error.HTTPError as e:
        try:
            reason = json.load(e)["error"]["message"]
        except Exception:
            reason = f"HTTP {e.code}"
        return {"error": f"OpenRouter refused the request: {reason}"}
    except Exception as e:
        return {"error": f"AI summary failed: {e}"}
    _cache[cache_key] = result
    return result
