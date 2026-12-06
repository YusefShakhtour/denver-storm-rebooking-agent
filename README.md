# Denver Storm Rebooking Agent

One page where a contact center agent works through every cancelled Denver storm booking still waiting for
rebooking. The rebooking service reads the bookings and seats from Supabase, asks an OpenRouter model for one
suggestion per booking, and records the agent's Confirm. It suggests only; flights are booked in Southwest's own
systems.

- **Rebooking service:** FastAPI (Python), `app.py`, with the rules in `rebooking.py` and the model call in `ai.py`.
- **Page:** React 19 + TypeScript (Vite) in `frontend/`, using AG Grid for the list.

- **Rules:** suggestions are built against [SPEC.md](SPEC.md) (which follows the Storm Travel Waiver bulletin).
- **Minutes readout:** TODO: link to the one-page minutes readout Google Doc (anyone with the link can view).

![The family of four (BKG-10050) confirmed as split_party_confirm](docs/split_party_confirm.png)

## Running locally

Needs Python 3.11+ and Node 20+.

```
# Rebooking service (terminal 1)
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
cp .env.example .env                            # then fill in the values
python load_data.py                             # creates the Supabase tables and loads the two CSVs (wipes any decisions)
python -m uvicorn app:app --port 8000           # the API at http://127.0.0.1:8000/api, docs at /docs

# Page (terminal 2)
cd frontend
npm install
npm run dev                                     # open http://localhost:5173 (API calls go to port 8000)
```

To run it as one process instead: `cd frontend && npm run build`, then start only the service and open
http://127.0.0.1:8000. The service serves the built page when `frontend/dist` exists.

Tests:

```
python -m pytest                      # rules and model call; the API tests are skipped without a test database
cd frontend && npm run typecheck

# API tests: run against a throwaway Postgres, never the live Supabase tables. The model call is stubbed.
docker run -d --name rebooking-test-db -e POSTGRES_PASSWORD=test -p 54329:5432 postgres:16-alpine
TEST_DATABASE_URL=postgresql://postgres:test@localhost:54329/postgres python -m pytest
```

On Windows PowerShell, set the variable first: `$env:TEST_DATABASE_URL = "postgresql://postgres:test@localhost:54329/postgres"`.

## Environment values

Set in `.env` (never committed). Names only:

| Name | What it is |
|---|---|
| `SUPABASE_DB_URL` | Supabase Session pooler connection string, including the database password |
| `OPENROUTER_API_KEY` | OpenRouter API key |
| `OPENROUTER_MODEL` | OpenRouter model id, e.g. `anthropic/claude-sonnet-5.5` |

## The page

- **Waiting list:** every booking not yet confirmed, newest `cancellation_time` first, with a filter box under
  each column. Each row shows `booking_id`, `lead_passenger_name`, `party_size`, `origin_airport`,
  `destination_airport`, `earliest_acceptable_departure`, its `suggestion_status`, the one suggested rebooking
  and a Confirm button. Suggestions load as rows scroll into view.
- **Opened booking (same screen):** each suggested flight's `flight_no`, departure and arrival,
  `open_seats_total`, `open_seats_adjacent_max`, status and weather risk; who sits on which flight;
  `waiver_eligible` and the cost; the model's reason; warnings (split party, infant, connection, wheelchair) and
  the agent note. A collapsed "Other options" list shows the other rule-passing flights, view-only. For a
  booking split by rule 1a it ends with the best keep-together flight (labelled "keeps party together"), so the
  agent can offer it if the family asks. Flights on the route that can't be used are listed with the reason.
- **Confirm:** records the decision, shows a confirmation popup (flights, passengers, status, documentation
  line) and removes the booking from the list. On a `no_option_found` booking it records "sent to Revenue
  Management". Seats are re-checked at Confirm; if they changed, the suggestion is refreshed instead.
- The divider between the list and the panel can be dragged (or moved with the arrow keys) to resize either side.

## How a suggestion is made

1. `rebooking.py` keeps only flights that pass SPEC.md: same route, departs 18-23 Nov, not cancelled, at or after
   `earliest_acceptable_departure`, at least one open seat, and no missing seat count, departure or status.
2. It sets `suggestion_status` and builds the options, in this order:
   - **Rule 1a (party of 4 only, checked first):** if the earliest flight with at least 4 open seats has
     `open_seats_adjacent_max` of exactly 3, the party is split: 3 together on that flight (lead passenger
     included) and the 4th on another flight that passes the rules. `split_party_confirm`. The best
     keep-together flight (rule 1's top option) is added as view-only: it is never offered to the model and
     Confirm refuses it, so the status stays `split_party_confirm` and there is still one Confirm per row.
   - **Rule 1:** otherwise, any flight with `open_seats_total` at or above `party_size`. Flights that seat
     everyone side by side rank first, then the rest, earliest first in each group. Seats not side by side are
     flagged, not split. A party of 4 is never put on a flight whose side-by-side block is exactly 3.
     `ready_to_confirm`.
   - **Rule 1b:** if no single flight has enough seats, as many as fit go on the flight with the most
     side-by-side seats and the rest on a second flight. `split_party_confirm`.
   - Nothing passes: `no_option_found`.
3. `ai.py` sends those options to the OpenRouter model, which picks one and gives a short reason. The passenger
   name is not sent. A pick outside the options is rejected. Model calls go through a shared queue that keeps
   them under 18 a minute, because OpenRouter limits new accounts to 20 requests a minute per model, including
   the paid `anthropic/claude-sonnet-5.5` (`limit_source: openrouter_new_account`, checked 6 Dec 2026). If a 429
   still comes back, the call waits until `X-RateLimit-Reset` and retries once; rows show "Loading" meanwhile
   instead of Retry.
4. The pick is stored in Supabase (`suggestions`) and reused until that booking's options change, for example
   when another Confirm takes seats on the same flight.

## Split bookings in the current data

With the data loaded from the two CSVs, **BKG-10050 is the only `split_party_confirm` booking** (139 are
`ready_to_confirm`, none are `no_option_found`).

- **Why BKG-10050 splits:** it is a party of 4 on DEN to PHX. The earliest flight with at least 4 open seats is
  WN1028 (18 Nov 18:20, 7 open, `open_seats_adjacent_max` 3), so rule 1a applies: 3 passengers, including the lead
  passenger, sit together on WN1028 and the 4th goes on a second flight (the model picked WN1056, 19 Nov 13:25).
  WN1136 on 21 Nov has 4 seats side by side, but rule 1a is checked against the earliest flight, as the criteria
  describe the case.
- **Why other parties of 4 don't:** seven other party-of-4 bookings have a flight with a side-by-side block of 3 on
  their route (BKG-10011, 10023, 10066, 10079, 10091, 10103, 10121). For each, an earlier flight already has 4 or
  more open seats, so rule 1a does not apply and the party stays together on that flight, flagged as not seated
  side by side.
- **Open question:** for BKG-10023, 10066 and 10103 the block-of-3 flight has exactly 3 open seats, so it can never
  take all four. If "best available flight" in the acceptance criteria means that flight rather than the earliest
  one with enough seats, these would also be `split_party_confirm`.

## Improvements

- **Show the best split and the best together option side by side.** The real trade-off for a split party is
  time: when there is an option that keeps the family together, it is usually on a flight hours or days later
  than the earliest one. BKG-10050 is the example: split 3 + 1 starting 18 Nov (WN1028 and WN1056), or all four
  side by side on WN1136 on 21 Nov. Some families will take the later flight to stay together. Showing both as
  "Best options", each with its own Confirm, would let the agent decide with the family. Today the together
  flight is listed under "Other options" as view-only, so the agent can see it but can't confirm it. The current
  handoff criteria require exactly one suggestion and one Confirm per row, so confirming it needs their sign-off.
- **Lift OpenRouter's new-account rate limit.** The queue keeps rows from failing, but at 18 calls a minute a
  screen of rows that have never been loaded takes about two minutes to fill (30 rows took 114 seconds on
  6 Dec 2026). OpenRouter calls the limit temporary for new accounts but gives no date and documents no paid tier
  that lifts it; their docs point to bring-your-own-key (an Anthropic key used through OpenRouter) or contacting
  support. Stored suggestions are reused, so loading the list once ahead of time avoids the wait.

## Claude Code

Key instruction given to Claude Code for the page:

> As you should already know, bookings and suggestions should be coming from the rebooking service reading
> Supabase and each suggestion should come in live from the OpenRouter call, never fixed text.

Changes made to Claude Code's output:

- Its first version put a party of four on a flight whose largest side-by-side block was 3 and flagged it "can't
  sit together". That fails the split party rule, so it was changed to seat three together (lead passenger
  included) and put the fourth on a second flight (`split_party_confirm`).
- It then over-applied that fix and split any party without enough side-by-side seats (for example a party of 3
  on a flight with 3 open seats, 2 side by side). That was rejected: the criteria only require the split for the
  party of 4 with a block of 3; every other party needs only `open_seats_total` at or above `party_size`.
