from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).parent


def env(name):
    for line in (ROOT / ".env").read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() == name:
            return value.strip()
    raise KeyError(f"{name} missing from .env")


def connect():
    return psycopg.connect(env("SUPABASE_DB_URL"), row_factory=dict_row)
