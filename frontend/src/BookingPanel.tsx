import type { ReactNode } from "react";
import { Badge, ConfirmButton, money, plural, show } from "./shared";
import { isDetail, type ListRow, type Leg, type Option } from "./types";

function LegCard({ leg, lead }: { leg: Leg; lead: string }) {
  const who = leg.includes_lead_passenger
    ? `${plural(leg.travelers, "passenger")}, including lead passenger ${lead}`
    : `${leg.travelers} other passenger${leg.travelers > 1 ? "s" : ""}`;
  const together = leg.travelers > 1
    ? (leg.travelers <= (leg.open_seats_adjacent_max || 1) ? ", seated together" : ", NOT seated together") : "";
  return (
    <div className="leg">
      <strong>{leg.flight_no}</strong> · {who}{together}
      <div className="facts">
        <div><span className="k">Departs</span><strong>{show(leg.departure_datetime)}</strong></div>
        <div><span className="k">Arrives</span>{show(leg.arrival_datetime)}</div>
        <div><span className="k">open_seats_total</span><strong>{show(leg.open_seats_total)}</strong></div>
        <div><span className="k">open_seats_adjacent_max</span><strong>{show(leg.open_seats_adjacent_max)}</strong></div>
        <div><span className="k">Status</span>
          {leg.flight_status === "delayed" ? <span className="badge warn">delayed</span> : show(leg.flight_status)}</div>
        <div><span className="k">Weather risk</span>
          {leg.weather_risk_flag === "yes" ? <span className="badge warn">yes</span> : show(leg.weather_risk_flag)}</div>
      </div>
    </div>
  );
}

function OtherOptions({ options }: { options: Option[] }) {
  // View-only: other flights that pass the rules, in rule order. Only the suggestion can be confirmed.
  return (
    <details>
      <summary><h2>Other options ({options.length})</h2></summary>
      <p className="muted small">For reference only. These pass the rules but can't be confirmed here.</p>
      <table>
        <thead><tr><th>Flight</th><th>Departs</th><th>Pax</th><th>Open / side by side</th><th>Flags</th><th>Pays</th></tr></thead>
        <tbody>
          {options.map((o) => {
            const flags = [o.view_only && "keeps party together", o.seated_apart && "seated apart", o.weather_risk && "weather risk", o.delayed && "delayed",
                           o.missing.length > 0 && "missing info"].filter((f): f is string => !!f);
            const lines = (f: (l: Leg) => ReactNode) => o.legs.map((l) => <div key={l.flight_no}>{f(l)}</div>);
            return (
              <tr key={o.key} className={o.view_only ? "together" : undefined}>
                <td>{lines((l) => l.flight_no)}</td>
                <td>{lines((l) => show(l.departure_datetime))}</td>
                <td>{lines((l) => l.travelers)}</td>
                <td>{lines((l) => `${show(l.open_seats_total)} / ${show(l.open_seats_adjacent_max)}`)}</td>
                <td>{flags.length ? flags.map((f) => <span key={f} className={`badge ${f === "keeps party together" ? "ok" : "warn"}`}>{f}</span>)
                                  : <span className="muted">none</span>}</td>
                <td>{money(o.customer_pays)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </details>
  );
}

export function BookingPanel({ row, onConfirm, onRetry }: {
  row: ListRow | undefined; onConfirm: () => Promise<void>; onRetry: () => void;
}) {
  if (!row) return <p className="muted">Click a booking to see its suggested rebooking, seats, departure time and waiver status.</p>;
  const info = row.info;
  const heading = (
    <h1>{row.booking_id} · {row.lead_passenger_name} <Badge status={info?.suggestion_status ?? row.suggestion_status} /></h1>
  );
  if (!info) return <>{heading}<p className="muted">Loading the suggestion…</p></>;
  if (!isDetail(info)) {
    return <>{heading}<div className="notice bad">{info.error}</div>
      <ConfirmButton info={info} big onConfirm={onConfirm} onRetry={onRetry} /></>;
  }
  const s = info.suggestion;
  return (
    <>
      {heading}
      <div className="facts">
        <div><span className="k">Route</span>{info.origin_airport} → {info.destination_airport}</div>
        <div><span className="k">Party</span>{info.party_size}</div>
        <div><span className="k">Earliest departure</span>{show(info.earliest_acceptable_departure)}</div>
        <div><span className="k">Waiver eligible</span><strong>{show(info.waiver_eligible)}</strong></div>
        <div><span className="k">Fare class</span>{show(info.fare_class)}</div>
        <div><span className="k">Cancelled</span>{show(info.cancellation_time)}</div>
      </div>
      {info.error && <div className="notice bad">{info.error}</div>}
      {s && (
        <>
          <h2>Suggested rebooking</h2>
          {s.legs.map((l) => <LegCard key={l.flight_no} leg={l} lead={info.lead_passenger_name} />)}
          <div className="facts">
            <div><span className="k">Customer pays</span><strong>{money(s.customer_pays)}</strong></div>
            <div><span className="k">Fare difference without waiver</span>{money(s.fare_difference_no_waiver)}</div>
          </div>
          {s.missing.length > 0 && <div className="notice bad">Missing on this flight: {s.missing.join(", ")}</div>}
          <div className="reason"><strong>Why this flight (model):</strong> {info.reason}</div>
        </>
      )}
      {info.suggestion_status === "no_option_found" && (
        <div className="notice bad"><strong>No flight met the rules for this booking.</strong>{" "}
          Confirm records it as sent to Revenue Management.</div>
      )}
      {info.notices.map((n) => <div key={n} className="notice warn">{n}</div>)}
      {info.agent_note && <p><span className="muted">Agent note:</span> {info.agent_note}</p>}
      <p className="confirm-row"><ConfirmButton info={info} big onConfirm={onConfirm} onRetry={onRetry} /></p>
      <p className="muted small">Confirm once the customer has agreed. This records the decision; the booking itself is
        made in Southwest's reservation system.</p>
      {info.other_options.length > 0 && <OtherOptions options={info.other_options} />}
      {info.excluded.length > 0 && (
        <details open={!s}>
          <summary><h2>Flights on this route that can't be used ({info.excluded.length})</h2></summary>
          <table>
            <thead><tr><th>Flight</th><th>Departs</th><th>Reason</th></tr></thead>
            <tbody>{info.excluded.map((x) => (
              <tr key={x.flight_no}><td>{x.flight_no}</td><td>{show(x.departure_datetime)}</td><td>{x.reason}</td></tr>
            ))}</tbody>
          </table>
        </details>
      )}
    </>
  );
}
