import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { AgGridReact, type CustomCellRendererProps } from "ag-grid-react";
import type { ColDef, GetRowIdParams } from "ag-grid-community";
import { confirmBooking, fetchSuggestion, fetchWaiting } from "./api";
import { BookingPanel } from "./BookingPanel";
import { ConfirmDialog } from "./ConfirmDialog";
import { Badge, ConfirmButton, suggestionText } from "./shared";
import type { ConfirmResult, ListRow } from "./types";

interface GridContext {
  load: (id: string, force?: boolean) => void;
  confirm: (id: string) => Promise<void>;
}
type Cell = CustomCellRendererProps<ListRow, unknown, GridContext>;

// Fill on scroll: AG Grid only mounts cells for rows on screen, so each one asks for its own suggestion.
function SuggestionCell({ data, context }: Cell) {
  useEffect(() => {
    if (data && !data.info) context.load(data.booking_id);
  }, [data, context]);
  return <>{suggestionText(data?.info)}</>;
}

function ConfirmCell({ data, context }: Cell) {
  if (!data) return null;
  return <ConfirmButton info={data.info} onConfirm={() => context.confirm(data.booking_id)}
                        onRetry={() => context.load(data.booking_id, true)} />;
}

const text = (field: keyof ListRow, extra: Partial<ColDef<ListRow>> = {}): ColDef<ListRow> =>
  ({ field, headerName: field, filter: "agTextColumnFilter", floatingFilter: true, ...extra });

const COLUMNS: ColDef<ListRow>[] = [
  text("booking_id", { width: 105 }),
  text("lead_passenger_name", { flex: 1, minWidth: 125 }),
  { field: "party_size", headerName: "party_size", filter: "agNumberColumnFilter", floatingFilter: true, width: 75 },
  text("origin_airport", { width: 80 }),
  text("destination_airport", { width: 95 }),
  text("earliest_acceptable_departure", { flex: 1, minWidth: 145 }),
  // Status, suggestion and Confirm are pinned so they never scroll out of view.
  text("suggestion_status", { pinned: "right", width: 150, cellRenderer: (p: Cell) => <Badge status={p.value as string} /> }),
  { field: "info", colId: "suggestion", headerName: "suggested rebooking", pinned: "right", width: 200,
    sortable: false, cellRenderer: SuggestionCell },
  { field: "info", colId: "confirm", headerName: "", pinned: "right", width: 100, sortable: false, cellRenderer: ConfirmCell },
];

const PANEL_DEFAULT = 380, PANEL_MIN = 300, LIST_MIN = 420;

/** Width of the details panel: drag the divider, use arrow keys, double-click to reset. Remembered per browser. */
function usePanelWidth(main: RefObject<HTMLElement | null>) {
  const [width, setWidth] = useState(() => {
    try { return Number(localStorage.getItem("panelWidth")) || PANEL_DEFAULT; } catch { return PANEL_DEFAULT; }
  });
  const clamp = useCallback((w: number) => {
    const room = (main.current?.clientWidth ?? 1600) - 40 - LIST_MIN - 16;
    return Math.max(PANEL_MIN, Math.min(w, room));
  }, [main]);
  const set = useCallback((w: number) => {
    const c = clamp(w);
    setWidth(c);
    try { localStorage.setItem("panelWidth", String(c)); } catch { /* storage blocked: width just isn't remembered */ }
  }, [clamp]);
  useEffect(() => {
    const onResize = () => setWidth((w) => clamp(w));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [clamp]);
  return [width, set] as const;
}

export default function App() {
  const [rows, setRows] = useState<ListRow[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [done, setDone] = useState<ConfirmResult | null>(null);
  const [dragging, setDragging] = useState(false);
  const mainRef = useRef<HTMLElement>(null);
  const [panelWidth, setPanelWidth] = usePanelWidth(mainRef);
  const rowsRef = useRef<ListRow[]>([]);
  const pending = useRef(new Set<string>());
  rowsRef.current = rows ?? [];

  useEffect(() => {
    fetchWaiting().then(setRows).catch((e: Error) => setListError(e.message));
  }, []);

  const load = useCallback((id: string, force = false) => {
    if (pending.current.has(id) && !force) return;
    pending.current.add(id);
    if (force) setRows((rs) => rs && rs.map((r) => (r.booking_id === id ? { ...r, info: undefined } : r)));
    fetchSuggestion(id).then((info) => {
      pending.current.delete(id);
      setRows((rs) => rs && rs.map((r) => r.booking_id !== id ? r
        : { ...r, info, suggestion_status: info.suggestion_status ?? r.suggestion_status }));
    });
  }, []);

  const confirm = useCallback(async (id: string) => {
    const row = rowsRef.current.find((r) => r.booking_id === id);
    if (!row?.info?.suggestion_status) return;
    const option = "suggestion" in row.info ? row.info.suggestion?.key : undefined;
    const res = await confirmBooking(id, row.info.suggestion_status, option);
    if (!res.ok) {
      alert(res.error);
      load(id, true);
      return;
    }
    setDone(res.result);
    setRows((rs) => rs && rs.filter((r) => r.booking_id !== id));
    // Seats on this route just changed, so the other loaded suggestions for it are re-checked.
    rowsRef.current
      .filter((r) => r.booking_id !== id && r.info && r.origin_airport === row.origin_airport
                     && r.destination_airport === row.destination_airport)
      .forEach((r) => load(r.booking_id, true));
  }, [load]);

  const context = useMemo<GridContext>(() => ({ load, confirm }), [load, confirm]);
  const open = rows?.find((r) => r.booking_id === openId);
  useEffect(() => {
    if (open && !open.info) load(open.booking_id);
  }, [open, load]);

  const startDrag = (e: ReactPointerEvent<HTMLDivElement>) => {
    const el = e.currentTarget, main = mainRef.current;
    if (!main) return;
    el.setPointerCapture(e.pointerId);
    setDragging(true);
    const right = main.getBoundingClientRect().right - parseFloat(getComputedStyle(main).paddingRight);
    const move = (ev: PointerEvent) => setPanelWidth(right - ev.clientX - 8);
    const up = () => { setDragging(false); el.removeEventListener("pointermove", move); el.removeEventListener("pointerup", up); };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
  };

  return (
    <div className={dragging ? "resizing" : undefined}>
      <header>Denver Storm Rebooking</header>
      <main ref={mainRef} style={{ "--panel-width": `${panelWidth}px` } as CSSProperties}>
        <section>
          <h1>Waiting for rebooking <span className="muted">({rows?.length ?? "…"})</span>{" "}
            <span className="muted small">newest cancellation first</span></h1>
          {listError ? <div className="notice bad">{listError}</div> : (
            <div className="grid ag-theme-quartz">
              <AgGridReact<ListRow>
                rowData={rows}
                columnDefs={COLUMNS}
                context={context}
                getRowId={(p: GetRowIdParams<ListRow>) => p.data.booking_id}
                defaultColDef={{ sortable: true, resizable: true, suppressHeaderMenuButton: true,
                                 wrapHeaderText: true, autoHeaderHeight: true }}
                suppressColumnVirtualisation
                onRowClicked={(e) => e.data && setOpenId(e.data.booking_id)}
              />
            </div>
          )}
        </section>
        <div
          className={`divider${dragging ? " dragging" : ""}`}
          role="separator" aria-orientation="vertical" aria-label="Resize list and details"
          aria-valuenow={panelWidth} tabIndex={0} title="Drag to resize. Double-click to reset."
          onPointerDown={startDrag}
          onDoubleClick={() => setPanelWidth(PANEL_DEFAULT)}
          onKeyDown={(e) => {
            if (e.key === "ArrowLeft") setPanelWidth(panelWidth + 20);
            else if (e.key === "ArrowRight") setPanelWidth(panelWidth - 20);
            else return;
            e.preventDefault();
          }}
        />
        <section className="panel" aria-live="polite">
          {openId && !open && done?.booking_id === openId
            ? <p className="muted">Click the next booking.</p>
            : <BookingPanel row={open} onConfirm={() => confirm(open!.booking_id)}
                            onRetry={() => open && load(open.booking_id, true)} />}
        </section>
      </main>
      <ConfirmDialog result={done} onClose={() => setDone(null)} />
    </div>
  );
}
