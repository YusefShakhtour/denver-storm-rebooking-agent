"""The OpenRouter model picks one suggestion from the options the rules allow, and says why."""
import hashlib
import json
import urllib.error
import urllib.request

from db import env

URL = "https://openrouter.ai/api/v1/chat/completions"
BOOKING_FIELDS = ["party_size", "fare_class", "fare_paid_usd", "waiver_eligible", "earliest_acceptable_departure",
                  "travels_with_infant", "needs_wheelchair_assist", "onward_connection_flight_no",
                  "has_checked_bags", "agent_note"]  # passenger name is left out on purpose

SYSTEM = """You help airline contact center agents rebook customers after the Denver snowstorm.
You get one cancelled booking, its suggestion_status, and the rebooking options that already passed the waiver
rules, in ranked order. Pick exactly one option for the agent to offer.
Rules: offer the whole party together on the earliest suitable flight. A split (status split_party_confirm) puts
the largest side-by-side group, lead passenger included, on one flight and the rest on another; prefer more people
together. Weather risk and delays are flags, not reasons to drop a flight, but weigh them, especially with an
infant. Respect the customer's notes (arrival times, connections, sitting together).
Prefer the first option unless the booking's details make another clearly better for this customer.
Reply with JSON only: {"option_key": "<one key from the options>",
"reason": "<1-2 plain sentences for a busy agent on why this option, using only facts in the data>"}"""


def _plain(value):
    return value.isoformat() if hasattr(value, "isoformat") else float(value) if hasattr(value, "as_tuple") else value


def payload(booking, status, options):
    return {
        "booking": {k: _plain(booking[k]) for k in BOOKING_FIELDS},
        "suggestion_status": status,
        "options": [{
            "key": o["key"],
            "legs": [{"flight_no": l["flight"]["flight_no"], "travelers": l["travelers"],
                      "departs": _plain(l["flight"]["departure_datetime"]), "arrives": _plain(l["flight"]["arrival_datetime"]),
                      "status": l["flight"]["flight_status"], "open_seats_total": l["flight"]["open_seats_total"],
                      "open_seats_adjacent_max": l["flight"]["open_seats_adjacent_max"]} for l in o["legs"]],
            "weather_risk": o["weather_risk"], "seated_apart": o["seated_apart"], "missing_info": o["missing"],
            "fare_difference_without_waiver": _plain(o["fare_difference_no_waiver"]),
            "customer_pays": _plain(o["customer_pays"]),
        } for o in options],
    }


def fingerprint(booking, status, options):
    """Changes whenever anything the model saw changes, such as seat counts after another confirm."""
    data = json.dumps([env("OPENROUTER_MODEL"), payload(booking, status, options)], sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()


def suggest(booking, status, options):
    """Returns {"option_key", "reason"} for one of the options, or {"error": str}. Never raises."""
    # Reasoning tokens count against max_tokens; too low a cap leaves no room for the answer itself.
    body = {"model": env("OPENROUTER_MODEL"), "max_tokens": 2000, "reasoning": {"effort": "low"},
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": json.dumps(payload(booking, status, options))}]}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {env('OPENROUTER_API_KEY')}", "Content-Type": "application/json"})
    try:
        text = json.load(urllib.request.urlopen(req, timeout=60))["choices"][0]["message"]["content"]
        result = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except urllib.error.HTTPError as e:
        try:
            reason = json.load(e)["error"]["message"]
        except Exception:
            reason = f"HTTP {e.code}"
        return {"error": f"OpenRouter refused the request: {reason}"}
    except Exception as e:
        return {"error": f"Suggestion failed: {e}"}
    # The model may only choose among options that passed the rules.
    if result.get("option_key") not in {o["key"] for o in options} or not isinstance(result.get("reason"), str):
        return {"error": "The model's answer was not one of the allowed options."}
    return {"option_key": result["option_key"], "reason": result["reason"]}
