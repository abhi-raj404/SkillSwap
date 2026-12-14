# SkillSwap — Peer Skill Exchange & Time-Credit Platform

**Roll No. / Enrolment ID:** 2601040079  
**Pitch:** "Teach one hour. Learn one hour. Keep every credit honest."

## Features Implemented
- **Dedicated Landing Page (`/`)**: Value proposition, platform snapshot metrics, trust & credit-rule overview, 3-step onboarding flow, 3 featured skill previews, and CTAs into the Marketplace.
- **Skill Marketplace (`/marketplace`)**: 14 seeded offers across 6 categories, personalized category recommendations, search by title or mentor, category and level filters, sorting (rating, cost low-to-high, cost high-to-low), `Fully Booked` and `Your offer` badges.
- **Session Booking (`/offer/<id>`, `POST /book/<slot_id>`, `GET /bookings/<code>`)**: Server-enforced validation (own offer, missing/past/taken slot, max 3 active bookings, time-overlap detection, sufficient credits), atomic serialized transactions with partial unique index, Post-Redirect-Get confirmation, and unique `SS-XXXXXXXX` booking codes.
- **Credit Wallet (`/wallet`, `/wallet/export.csv`)**: Derived balance (`10 + SUM(ledger_entries)`), KPI breakdown, chronological running balance, full reconciliation line, and CSV-injection-safe export.
- **My Sessions (`/my-sessions`)**: Status tabs (`All`, `Booked`, `Completed`, `Cancelled`), List + Calendar Views, 2-hour cancellation refund rule (100% if `>= 2h`, `floor(50%)` if `< 2h`, forfeited credits tracked in `platform_pool`), and one-time 1–5 star ratings on completed sessions.
- **Mentor Desk (`/mentor`)**: Offer creation with field-level validation (title, category, level, 30/60 min, 1–5 credits, 1+ future slots within 7 days, max 20 slots, no overlaps), mentor KPIs, and `Mark completed` after session start time.
- **Integrity Check (`/admin/integrity`), Demo Reset (`POST /admin/reset`), & Health (`/health`)**: Verifies per-member reconciliation (I1), non-negative balances (I2), and global credit conservation (I3). Protected by CSRF and gated by `DEMO_MODE` / `ADMIN_TOKEN` in production.
- **Enhancements**: Personalized category recommendations, Calendar View, CSV Ledger Export, Top Mentors Leaderboard (`/leaderboard`), and Dark Mode.

## Security & Persistence Architecture
- **Secrets & Environment Separation**: Production (`APP_ENV=production`) requires `SECRET_KEY` from the environment. `DEMO_MODE=false` disables demo seeding, member switching, and public resets unless authorized with `ADMIN_TOKEN`.
- **CSRF & Strict Headers**: Synchronizer CSRF tokens protect all `POST` forms; responses enforce `Content-Security-Policy` (`script-src 'self'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `HttpOnly`/`SameSite=Lax` cookies.
- **Database Support**:
  - **PostgreSQL (`DATABASE_URL`)**: Pure-Python `pg8000` driver with `schema_pg.sql` and advisory transaction locks — persists across restarts and multiple serverless/worker instances.
  - **SQLite (`DATABASE_PATH`)**: Local/single-disk mode with WAL journal mode and `BEGIN IMMEDIATE` transactions.

## Local Setup & Run
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
flask --app wsgi:app run --port 8000
```

## Run Tests
```bash
pytest -v
```

## Production Deployment (GitHub + Vercel or Render/PythonAnywhere)
1. Copy `.env.example` values into your host's Environment Variables:
   - `APP_ENV=production`
   - `SECRET_KEY=<random 32+ char hex string>`
   - `DEMO_MODE=true` (for the public unauthenticated demo challenge; use `false` for private deployments)
   - `ADMIN_TOKEN=<random token>` (required when `DEMO_MODE=false`)
   - `TIMEZONE=Asia/Kolkata`
2. **Database configuration**:
   - **On Vercel (`vercel.json` + `api/index.py`)**: Set `DATABASE_URL` to a hosted PostgreSQL connection string (e.g., Neon / Vercel Postgres / Supabase with `?sslmode=require`) for multi-instance persistence across restarts. *(For temporary non-persistent previews only, set `ALLOW_EPHEMERAL_DB=true`.)*
   - **On Render / Railway / PythonAnywhere**: Either set `DATABASE_URL` (PostgreSQL) OR mount a persistent disk and set `DATABASE_PATH=/data/skillswap.db`, running `gunicorn wsgi:app`.
3. Push the repo to GitHub and connect it to your host. Do not commit `.env`, `.dev_secret`, or `*.db`.
