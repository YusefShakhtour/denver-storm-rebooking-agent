import { useState } from "react";
import { isDetail, type Info } from "./types";

export const money = (n: number | null | undefined) => (n == null ? "unknown" : `$${n.toFixed(2)}`);
export const show = (v: unknown) => (v == null || v === "" ? "—" : String(v));
export const plural = (n: number, word: string) => `${n} ${word}${n > 1 ? "s" : ""}`;

export function Badge({ status }: { status?: string | null }) {
  return status ? <span className={`badge ${status}`}>{status}</span> : null;
}

export function suggestionText(info: Info | undefined) {
  if (!info) return "Loading suggestion…";
  if (info.error) return "Suggestion failed: use Retry";
  if (info.suggestion_status === "no_option_found") return "No flight met the rules";
  const legs = isDetail(info) ? info.suggestion?.legs ?? [] : [];
  if (legs.length === 1) return `${legs[0].flight_no} · ${legs[0].departure_datetime?.slice(5) ?? "—"}`;
  return legs.map((l) => `${l.flight_no} ×${l.travelers}`).join(" + ");
}

/** Confirmable when the model's suggestion loaded, or when there is nothing to suggest (sent to Revenue Management). */
const canConfirm = (info: Info | undefined) =>
  isDetail(info) && !info.error && (info.suggestion_status === "no_option_found" || !!info.suggestion);

/** The one Confirm for a booking (or Retry when its suggestion failed). Used in the list row and the panel. */
export function ConfirmButton({ info, big, onConfirm, onRetry }: {
  info: Info | undefined; big?: boolean; onConfirm: () => Promise<void>; onRetry: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const cls = `btn${big ? " big" : ""}`;
  if (info?.error) {
    return <button className={`${cls} ghost`} onClick={(e) => { e.stopPropagation(); onRetry(); }}>Retry</button>;
  }
  const toRM = info?.suggestion_status === "no_option_found";
  return (
    <button
      className={cls}
      disabled={busy || !canConfirm(info)}
      title={toRM ? "Records 'sent to Revenue Management'" : "Records the agent's confirmation"}
      onClick={async (e) => {
        e.stopPropagation();
        setBusy(true);
        try { await onConfirm(); } finally { setBusy(false); }
      }}
    >
      {toRM && big ? "Confirm: send to Revenue Management" : "Confirm"}
    </button>
  );
}
