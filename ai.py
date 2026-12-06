"""The OpenRouter model picks one suggestion from the options the rules allow, and says why."""
import collections
import hashlib
import json
import threading
import time
import urllib.error
import urllib.request

from db import env

URL = "https://openrouter.ai/api/v1/chat/completions"
# OpenRouter limits new accounts to 20 requests a minute per model; stay just under it.
# shortcut: the queue is per process; run one service process, or move it to shared storage if you scale out.
RATE_LIMIT, RATE_WINDOW, MAX_RETRY_WAIT = 18, 60.0, 60.0
_sent = collections.deque()  # monotonic times of calls in the last RATE_WINDOW seconds
_sent_lock = threading.Lock()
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


def wait_for_slot():
    """Blocks until a call fits under RATE_LIMIT per RATE_WINDOW, shared by every request thread."""
    while True:
        with _sent_lock:
            now = time.monotonic()
            while _sent and now - _sent[0] >= RATE_WINDOW:
                _sent.popleft()
            if len(_sent) < RATE_LIMIT:
                _sent.append(now)
                return
            wait = RATE_WINDOW - (now - _sent[0])
        time.sleep(wait)


def retry_wait(error, headers):
    """Seconds to wait after a 429: OpenRouter's X-RateLimit-Reset (ms since epoch) if given, else Retry-After."""
    reset = headers.get("X-RateLimit-Reset") or (error.get("metadata", {}).get("headers") or {}).get("X-RateLimit-Reset")
    try:
        wait = int(reset) / 1000 - time.time() if reset else float(headers.get("Retry-After") or 5)
    except ValueError:
        wait = 5
    return min(max(wait, 1), MAX_RETRY_WAIT)


def suggest(booking, status, options):
    """Returns {"option_key", "reason"} for one of the options, or {"error": str}. Never raises.
    Waits for a slot under the rate limit, and retries once after a 429."""
    # Reasoning tokens count against max_tokens; too low a cap leaves no room for the answer itself.
    body = {"model": env("OPENROUTER_MODEL"), "max_tokens": 2000, "reasoning": {"effort": "low"},
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": json.dumps(payload(booking, status, options))}]}
    for attempt in range(2):
        wait_for_slot()
        req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={
            "Authorization": f"Bearer {env('OPENROUTER_API_KEY')}", "Content-Type": "application/json"})
        try:
            text = json.load(urllib.request.urlopen(req, timeout=60))["choices"][0]["message"]["content"]
            result = json.loads(text[text.index("{"):text.rindex("}") + 1])
            break
        except urllib.error.HTTPError as e:
            try:
                error = json.load(e)["error"]
            except Exception:
                error = {"message": f"HTTP {e.code}"}
            if e.code == 429 and attempt == 0:
                time.sleep(retry_wait(error, e.headers or {}))
                continue
            return {"error": f"OpenRouter refused the request: {error.get('message', f'HTTP {e.code}')}"}
        except Exception as e:
            return {"error": f"Suggestion failed: {e}"}
    # The model may only choose among options that passed the rules.
    if result.get("option_key") not in {o["key"] for o in options} or not isinstance(result.get("reason"), str):
        return {"error": "The model's answer was not one of the allowed options."}
    return {"option_key": result["option_key"], "reason": result["reason"]}
