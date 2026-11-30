"""Recreate the tables and load both CSVs. Wipes any confirmed rebookings."""
import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation

from db import ROOT, connect

FILES = {
    "cancelled_bookings": "Cancelled Bookings - Denver Storm Queue.csv",
    "flight_seat_availability": "Open Seat Availability - Rebooking Window.csv",
}


def parse(value, pg_type):
    """Blank or unparseable values load as NULL, so the row is kept and flagged later."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        if pg_type == "timestamp without time zone":
            return datetime.fromisoformat(value)
        if pg_type == "integer":
            return int(value)
        if pg_type == "numeric":
            return Decimal(value)
        if pg_type == "boolean":
            return {"true": True, "false": False}[value.lower()]
    except (ValueError, KeyError, InvalidOperation):
        print(f"  unreadable {pg_type} {value!r}, loaded as NULL")
        return None
    return value


def main():
    with connect() as conn:
        conn.execute((ROOT / "schema.sql").read_text())
        for table, filename in FILES.items():
            types = {r["column_name"]: r["data_type"] for r in conn.execute(
                "select column_name, data_type from information_schema.columns "
                "where table_schema = 'public' and table_name = %s", [table])}
            with open(ROOT / filename, encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            cols = list(rows[0].keys())
            assert set(cols) == set(types), f"{filename} columns don't match {table}"
            with conn.cursor() as cur:
                cur.executemany(
                    f"insert into {table} ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})",
                    [[parse(r[c], types[c]) for c in cols] for r in rows])
            print(f"{table}: {len(rows)} rows")


if __name__ == "__main__":
    main()
