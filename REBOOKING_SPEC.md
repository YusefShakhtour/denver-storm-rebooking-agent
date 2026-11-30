# Denver Storm Rebooking Assistant: Spec

An assistant for contact center agents rebooking customers whose flights were cancelled by the Denver snowstorm (15–18 Nov 2026). It covers the three slowest steps in the readout: Find Open Flights, Check Waiver Rules and Reseat Party. Fare rules come from the Storm Travel Waiver Fare Rules Bulletin (issued 15 Nov 2026).

## Suggestions

- The assistant proposes. It never books, changes or cancels anything.
- It searches every departure at once and lists only flights that pass the fare rules below and have enough open seats.
- Each suggestion shows the flight number, departure and arrival times, open seats, cost per traveler, and which traveler goes on which flight.
- It suggests the earliest flight that seats the whole party together first.
- A flight that is delayed or carries a weather risk is flagged on the proposal, not removed. It is dropped only if the family turns it down.
- Requests outside the waiver window, rebookings to a different airport, and requests made after 23 Nov go to Revenue Management. The assistant flags them and suggests no flights (bulletin 2.5, 4.3).

## Agent confirmation

- Only the agent can confirm a rebooking, and only after the customer has agreed to it.
- Before confirming, the agent sees: the new flight(s), their departure and arrival times, any cost of the rebooking (or $0 under the waiver), and who is on each flight.
- The assistant checks seat counts again just before the agent confirms, because seats can disappear during the call.
- When the agent confirms a waiver booking, the assistant drafts the documentation line `STORM WAIVER DEN NOV26` plus the original confirmation number for the agent to check (bulletin 3.6). Ineligible bookings get no waiver line (bulletin 4.4).

## Split parties

1. If one flight can seat the whole party, the assistant suggests that flight first. The agent offers it to the family.
2. The assistant suggests a split only after the family turns down the whole-party option.
3. Before any split goes to the family, the agent checks each traveler's age with them and marks who is under 18. The data has no ages yet.
4. A split moves adults only. Every traveler under 18 stays on a flight with at least one adult from the party.
5. The assistant never suggests that anyone under 18 fly without an adult. If that is the only option, the assistant tells the agent and leaves the decision to them.
6. The split is shown as one view: each flight, its times, its cost, and the names of the travelers on it.
7. The family confirms the split before the agent books it. Each rebooked flight gets the same waiver line and original confirmation number, and each booking's note links to the other booking numbers.

## Fare rules

| Check | Rule (bulletin clause) |
|---|---|
| Eligibility | Use the `waiver_eligible` flag as given. Never re-assess it (1.3, 1.4). |
| Travel window | The new flight departs 18–23 Nov 2026, inclusive (2.1). |
| Route | Same origin and destination as the original booking (2.2). |
| Flight status | `scheduled` or `delayed` only. Never `cancelled` (2.3). |
| Earliest time | Departs at or after `earliest_acceptable_departure` (2.4). |
| Eligible cost | No fare difference either way. `fare_paid_usd` carries over. No change fees. The original fare class benefits are kept (3.1–3.4). |
| Ineligible cost | The original `fare_class` rules apply, and any higher fare difference is collected and shown to the agent (4.1). |
| Split party | Each traveler keeps their own fare treatment. A split adds no penalty or fee (3.5). |
| Loyalty tier | Does not change fare treatment (4.2). |
