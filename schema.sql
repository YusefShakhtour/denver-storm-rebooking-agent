-- Recreates all tables. Running this wipes confirmed rebookings and resets seat counts.
drop table if exists confirmed_rebookings, cancelled_bookings, flight_seat_availability;

create table cancelled_bookings (
  booking_id text primary key,
  party_size int,
  lead_passenger_name text,
  cancelled_flight_no text,
  origin_airport text,
  destination_airport text,
  scheduled_departure timestamp,
  cancellation_time timestamp,
  fare_class text,
  fare_paid_usd numeric(10,2),
  waiver_eligible boolean,
  onward_connection_flight_no text,
  has_checked_bags boolean,
  needs_wheelchair_assist boolean,
  travels_with_infant boolean,
  loyalty_tier text,
  hotel_voucher_issued boolean,
  earliest_acceptable_departure timestamp,
  agent_note text
);

create table flight_seat_availability (
  flight_no text primary key,
  origin_airport text,
  destination_airport text,
  departure_datetime timestamp,
  arrival_datetime timestamp,
  aircraft_type text,
  open_seats_total int,
  open_seats_adjacent_max int,
  fare_class_open text,
  base_fare_usd numeric(10,2),
  flight_status text,
  weather_risk_flag boolean
);

-- One row per flight used; a split party has several rows for one booking.
create table confirmed_rebookings (
  booking_id text references cancelled_bookings,
  flight_no text references flight_seat_availability,
  seats int not null,
  documentation_line text,
  confirmed_at timestamptz not null default now(),
  primary key (booking_id, flight_no)
);

-- The app connects as postgres and bypasses RLS; this keeps the public API keys out.
alter table cancelled_bookings enable row level security;
alter table flight_seat_availability enable row level security;
alter table confirmed_rebookings enable row level security;
