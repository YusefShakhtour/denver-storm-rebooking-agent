# Denver Storm Rebooking Assistant: Spec

An assistant for contact center agents rebooking customers whose flights were cancelled by the Denver snowstorm (15–18 Nov 2026). It covers the three slowest steps in the readout: Find Open Flights, Check Waiver Rules and Reseat Party. Fare rules come from the Storm Travel Waiver Fare Rules Bulletin (issued 15 Nov 2026).

## Suggestions

- The assistant proposes. It never books, changes or cancels anything.
- It searches every departure at once and lists only flights that pass the fare rules below and have enough open seats.
- Each suggestion shows the flight number, departure and arrival times, open seats, cost per traveler, and which traveler goes on which flight.
- It suggests the earliest flight that seats the whole party together first.
- Every waiting booking gets exactly one suggestion and one status: `ready_to_confirm` (the whole party on one flight), `split_party_confirm` (the party split across two flights, see below) or `no_option_found` (no flight meets the rules).
- The OpenRouter model picks that one suggestion from the options that pass these rules, and gives a short reason. The service rejects any pick that is not one of those options.
- A flight missing its seat count, departure time or status is shown to the agent with that reason, but is never suggested.
- A flight with `flight_status = delayed` or `weather_risk_flag = true` is flagged on the proposal, not removed. It is dropped only if the family turns it down.
- Requests outside the waiver window, rebookings to a different airport, and requests made after 23 Nov go to Revenue Management. The assistant flags them and suggests no flights (bulletin 2.5, 4.3). Confirm on a `no_option_found` booking records it as sent to Revenue Management.

## Agent confirmation

- Only the agent can confirm a rebooking, and only after the customer has agreed to it.
- Before confirming, the agent sees on the same screen: the new flight(s), their departure and arrival times, `open_seats_total`, `open_seats_adjacent_max`, `waiver_eligible`, any cost of the rebooking (or $0 under the waiver), who is on each flight, and the model's reason.
- The opened booking also lists the other flights that pass the rules, collapsed under "Other options", for reference only. Only the one suggestion has a Confirm button.
- Confirm records the agent's decision and the booking leaves the waiting list. The flights themselves are booked in Southwest's reservation system. Nothing is confirmed automatically.
- The assistant checks seat counts again just before the agent confirms, because seats can disappear during the call.
- When the agent confirms a waiver booking, the assistant drafts the documentation line `STORM WAIVER DEN NOV26` plus the original confirmation number for the agent to check (bulletin 3.6). Ineligible bookings get no waiver line (bulletin 4.4).

## Split parties

1. A flight can take the whole party when its `open_seats_total` is at or above `party_size`. Flights that seat the whole party side by side (`open_seats_adjacent_max` at or above `party_size`) rank first, earliest first, then the other flights, earliest first. A suggestion whose seats aren't all side by side is flagged so the agent can tell the family, but it is not split.
1a. The one exception, from the handoff acceptance criteria: a party of 4 whose best flight has `open_seats_adjacent_max` of exactly 3 is split (`split_party_confirm`). Three passengers, lead passenger included, sit together on that flight, and the fourth goes on a second flight that meets the same departure, status, seat and waiver rules. All four are never put on that flight.
1b. If no single flight has enough open seats, the suggestion is a split: as many as fit on the flight with the most side-by-side seats, lead passenger included, and the rest on a second flight with enough open seats. No flight ever gets more travelers than its `open_seats_total`.
2. The assistant suggests a split only after the family turns down the whole-party option.
3. A booking with `travels_with_infant = true` counts as having a traveler under 18, and the rules below apply to it. The flag covers infants only, so before any split goes to the family, the agent also checks each traveler's age with them and marks who is under 18.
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

## Source prompts

The requests this spec was written from, word for word.

**1. Initial request**

> Here is a Waiver rules document as well as a readout for further context. I need a SPEC.md. Keep it to one page with short headed sections for suggestions, agent confirmations, split parties, and fare rules. Here are the rules that I've come up with thus far:
>
> The assistant proposes and never finalizes. The agent sees all relavant infromation before confirming such as the new flight(s), the times for those flights, and costs associated with the rebooking if there are any.
>
> The family case is more sensitive and will likely require more information presented to the agent. Here's how it should operate:
>
> If children under 18 are involved, the agent should always suggest a flight that has the children and an adult together. The split should only occur on adults and anyone under 18 should never be suggested to fly alone by the assistant (that would be a call made for the agent).
>
> The information should be presented as follow: The flights, their associated times and costs, and who is on what flight.
>
> If there is a flight that can fit the entire family, that should the proposed to the agent to take to the family. If the family refuses that flight, only then will a split be proposed and taken to the family for confirmation.
>
> Heres are the files: @"Denver Storm Rebooking Step-Time Breakdown and Readout.docx" @"Storm Travel Waiver Fare Rules Bulletin (Denver, November 2026).pdf"
>
> Put together the spec for me to review saving it as REBOOKING_SPEC.md. Afterwards we'll want to init a new GH repo with the spec at the root.

**2. Traveler ages**

> I see, okay the regarding the ages. For now, have the spec say the agent checks the travelers' ages with the family before any split goes out.

**3. Weather risk**

> Get rid of the flight weatehr risk as well. If anything, that should just be a flag on the proposal to the agent, but that shouldnt automatically disqualify a flight unless the family decided on it

**4. Repository**

> private repo, call it denver-storm-rebooking-agent
