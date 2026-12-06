// Shapes returned by the FastAPI rebooking service (app.py).

export type Status = "ready_to_confirm" | "split_party_confirm" | "no_option_found";

export interface Row {
  booking_id: string;
  lead_passenger_name: string;
  party_size: number;
  origin_airport: string;
  destination_airport: string;
  earliest_acceptable_departure: string | null;
  cancellation_time: string | null;
  suggestion_status: Status;
}

export interface Leg {
  flight_no: string;
  travelers: number;
  includes_lead_passenger: boolean;
  departure_datetime: string | null;
  arrival_datetime: string | null;
  open_seats_total: number | null;
  open_seats_adjacent_max: number | null;
  flight_status: string | null;
  weather_risk_flag: string | null; // "yes" / "no"
}

export interface Option {
  key: string;
  legs: Leg[];
  weather_risk: boolean;
  delayed: boolean;
  seated_apart: boolean;
  missing: string[];
  fare_difference_no_waiver: number | null;
  customer_pays: number | null;
  view_only: boolean; // keep-together alternative for a split booking; never confirmable
}

export interface Detail extends Row {
  waiver_eligible: string | null; // "yes" / "no"
  fare_class: string | null;
  agent_note: string | null;
  notices: string[];
  documentation_line: string | null;
  excluded: { flight_no: string; departure_datetime: string | null; reason: string }[];
  suggestion: Option | null;
  reason: string | null;
  error: string | null;
  other_options: Option[];
}

/** A booking's loaded suggestion, or just an error if the service couldn't be reached. */
export type Info = Detail | { error: string; suggestion_status?: undefined };

export interface ConfirmResult {
  booking_id: string;
  lead_passenger_name: string;
  suggestion_status: Status;
  waiver_eligible: string | null;
  decision: "rebooked" | "sent_to_revenue_management";
  legs: Leg[];
  documentation_line: string | null;
}

export type ListRow = Row & { info?: Info };

export const isDetail = (i: Info | undefined): i is Detail => !!i && "booking_id" in i;
