import type { ConfirmResult, Info, Row, Status } from "./types";

const UNREACHABLE = "Could not reach the rebooking service.";

export async function fetchWaiting(): Promise<Row[]> {
  const r = await fetch("/api/bookings");
  if (!r.ok) throw new Error(UNREACHABLE);
  return r.json();
}

/** Never throws: a failed request comes back as an error the page can show with a Retry. */
export async function fetchSuggestion(id: string): Promise<Info> {
  try {
    const r = await fetch(`/api/bookings/${encodeURIComponent(id)}`);
    if (!r.ok) throw new Error();
    return await r.json();
  } catch {
    return { error: UNREACHABLE };
  }
}

export async function confirmBooking(
  id: string, suggestion_status: Status, option_key: string | undefined,
): Promise<{ ok: true; result: ConfirmResult } | { ok: false; error: string }> {
  try {
    const r = await fetch(`/api/bookings/${encodeURIComponent(id)}/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ suggestion_status, option_key }),
    });
    const body = await r.json();
    return r.ok ? { ok: true, result: body } : { ok: false, error: body.error ?? "Confirm failed. Nothing was recorded." };
  } catch {
    return { ok: false, error: `${UNREACHABLE} Nothing was recorded.` };
  }
}
