# Denver Storm Rebooking Agent

Proposes rebookings for Denver storm cancellations. The rules are in [REBOOKING_SPEC.md](REBOOKING_SPEC.md).

```
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
python load_data.py      # recreates the Supabase tables from the two CSVs (wipes confirmations)
python app.py            # http://127.0.0.1:5000
python -m pytest
```

`.env` needs `SUPABASE_DB_URL` set to the Session pooler connection string.
