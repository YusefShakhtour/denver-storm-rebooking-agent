import { useEffect, useRef } from "react";
import { Badge, plural, show } from "./shared";
import type { ConfirmResult } from "./types";

/** Success popup after Confirm: what was recorded and what the agent does next. */
export function ConfirmDialog({ result, onClose }: { result: ConfirmResult | null; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (result && !ref.current?.open) ref.current?.showModal();
  }, [result]);
  if (!result) return null;
  const rm = result.decision === "sent_to_revenue_management";
  return (
    <dialog ref={ref} aria-labelledby="done-title" onClose={onClose}>
      <h1 id="done-title">{rm ? "Sent to Revenue Management" : "Rebooking confirmed"}</h1>
      <div className="facts">
        <div><span className="k">Booking</span><strong>{result.booking_id}</strong></div>
        <div><span className="k">Lead passenger</span>{result.lead_passenger_name}</div>
        <div><span className="k">Status</span><Badge status={result.suggestion_status} /></div>
        <div><span className="k">Waiver eligible</span>{show(result.waiver_eligible)}</div>
      </div>
      {result.legs.map((l) => (
        <div className="leg" key={l.flight_no}>
          <strong>{l.flight_no}</strong> · departs {show(l.departure_datetime)} · {plural(l.travelers, "passenger")}
          {l.includes_lead_passenger && `, including ${result.lead_passenger_name}`}
        </div>
      ))}
      {result.documentation_line && (
        <p>Documentation line: <code>{result.documentation_line}</code>{result.legs.length > 1 && " (on each flight)"}</p>
      )}
      <p className="muted">{rm ? "The booking left the waiting list for Revenue Management review."
        : "Now book these flights in Southwest's reservation system. The booking has left the waiting list."}</p>
      <p className="dialog-actions"><button className="btn" onClick={() => ref.current?.close()}>Done</button></p>
    </dialog>
  );
}
