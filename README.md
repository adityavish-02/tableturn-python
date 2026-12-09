# TableTurn

A restaurant waitlist for Kothari's, Baner: parties are quoted a wait, seated by size, and the tables turn over all
evening. This folder is the finished project.

## What is here

| Part | What it does |
|---|---|
| Tables | 22 tables in three sections loaded once from `seed/tables.csv`; `GET /branches/{branch}/tables` filterable by section and state, state derived from the seating — no stored flag. |
| Waitlist | `POST /waitlist` with real constraints; 422 for a malformed body, 400 party-too-big for a size no table could seat; `GET /parties/{id}` |
| Quote | The quote stamped at join and the real wait stamped at seating, both from an injected clock |
| Seating | `POST /seatings` with three refusals — table-too-small, already-seated, table-not-cleared — raised in the service, mapped once |
| Turn | `POST /seatings/{id}/leave` and `/clear`: turn time is seated → left, the clear is one transaction, both idempotent by refusal |
| Events | An append-only event log per party (joined, quoted, seated, left, cleared); the database refuses UPDATE and DELETE |
| The API | Routers per resource, one error shape for every error, docs that list what each endpoint can answer |
| Rules | `tests/rules.csv` — the rule table under all three `SMALL_PARTY_UPGRADE` settings; `GET /settings` |
| The image | A Dockerfile; the app binds `HOST=0.0.0.0`, so the floor is reachable from the kitchen screen |
| Running it | Data on a volume, every setting from an env-file, `.dockerignore`, logs on stdout |

## Run it

The two commands:

```bash
docker build -t tableturn .
docker run -p 8001:8001 tableturn
```

For the till PC, run it with the database on a named volume and the settings from the env-file — copy
`.env.example` to `.env` first:

```bash
docker run -d --name tableturn -p 8001:8001 -v tableturn-data:/data --env-file .env tableturn
```

The image starts the app with

```dockerfile
CMD ["sh", "-c", "python -m uvicorn tableturn.app:app --host $HOST --port $PORT"]
```

so `HOST` and `PORT` come from the environment: the image sets `HOST=0.0.0.0` and `PORT=8001`, and the env-file can
change them without a rebuild. `DATABASE_URL` is not baked into the image; the env-file points it at the volume.

Open `http://<till-pc-ip>:8001/` from the kitchen screen — the floor, the waitlist, one party, the rule book, the API
and the runtime, with a walkthrough. Docs at `/docs`, health at `/healthz`, logs with
`docker logs -f tableturn`.

The nightly power cut: `docker rm -f tableturn`, then the same `docker run` — every party and their quoted time
are still on the list, because the database lives on the `tableturn-data` volume. To change a rule, edit one line of
the env-file and run the container again; no rebuild:

```
DATABASE_URL=sqlite:////data/tableturn.db
DEFAULT_QUOTE_MINUTES=40
SMALL_PARTY_UPGRADE=when_nobody_larger_waits     # never | when_nobody_larger_waits | always
SEED_DIR=seed

HOST=0.0.0.0
PORT=8001
```

## Verified on this build

Run on 2026-10-29 on this machine (Docker 29.8.0) with the image tagged `tableturn-q2`, host port 8182, a named
volume and a copy of `.env.example` as the env-file:

- `docker build` succeeds; the image is <size> MB (<bytes> bytes).
- `GET /healthz` → `200 {"status":"ok"}` from the host, and `b'{"status":"ok"}'` from another container
  (`docker run --rm --entrypoint python <image> -c "…urlopen('http://host.docker.internal:8182/healthz')…"`);
  `GET /branches/Baner/tables` from another container → `200`, 22 tables, 22 free.
- The door-to-bill curls above: W001 joined (201, `Location: /parties/W001`), seated at T20, left, cleared; W002
  seated at T11; W003 waiting. `docker rm -f` and the same `docker run` on the same volume: `GET /parties/W001..W003`
  and the seated tables compared byte for byte before and after — unchanged.
- `DEFAULT_QUOTE_MINUTES=30` in a copy of the env-file, container re-run: `GET /settings` →
  `{"default_quote_minutes":30,…}`; a new party is quoted 30, the parties already on the list keep 40. `PORT=9000` in
  another copy (mapped `-p 8182:9000`): the app logs `ready host=0.0.0.0 port=9000` and answers — no rebuild.
- `docker logs`: one line per request (`request method=POST path=/waitlist status=201 request_id=…`) and one per
  event (`event kind=joined party_id=W001 seating_id=- branch=Baner`); no guest name or phone number appears.
- `docker diff <container>` shows only `A /data` (the volume mount point) — nothing written under `/app`.
- `docker run --rm --entrypoint pip <image> freeze` equals `requirements.lock`: the same 17 pins (pip, setuptools
  and wheel aside). `find /app -name __pycache__ -o -name '*.db' -o -name sandbox -o -name tests` prints nothing.
- The browser against the container: Leave and Clear on the floor, the party card's 'turn N min', the rule book's
  rows under each setting, and Before restart → `docker rm -f` + `docker run` → After restart: "unchanged — the same
  3 parties".

## Run it locally

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt
python -m uvicorn tableturn.app:app --host 127.0.0.1 --port 8001
python -m pytest            # each test on its own SQLite file with a clock it controls
```

## One party, door to bill

```bash
curl -s -X POST http://localhost:8001/waitlist -H 'content-type: application/json' -d '{"name":"Kulkarni","covers":6,"phone":"+919876543210"}'
# {"party_id":"W001","name":"Kulkarni","covers":6,"position":1,"joined_at":"…","quoted_minutes":40,"quoted_at":"…"}   ← the quote
curl -s http://localhost:8001/parties/W001
# state waiting, quoted 40, the joined and quoted events
curl -s -X POST http://localhost:8001/seatings -H 'content-type: application/json' -d '{"party_id":"W001","table":"T20"}'
# {"seating_id":"S001","party_id":"W001","table":"T20","seated_at":"…","waited_minutes":47}             ← the real wait
curl -s -X POST http://localhost:8001/seatings/S001/leave
# the table shows uncleared until Joseph wipes it
curl -s -X POST http://localhost:8001/seatings/S001/clear
# {"seating_id":"S001","table":"T20","turn_minutes":83,"cleared_at":"…"}
curl -s http://localhost:8001/parties/W001
# cleared; events joined → quoted → seated → left → cleared
```

Refusals to try: `{"covers":9}` → 400 party-too-big with `max_covers`; seat a six at `T11` → 409 table-too-small;
seat a seated party again → 409 already-seated; seat anyone at a table whose party has left → 409 table-not-cleared;
seat a two at a four-top while a four is waiting → 409 overtaking with `must_seat_first`.

## Conventions

- Every error is `application/problem+json`: `type, title, status, detail` plus the fields the ticket names — domain
  refusals, validation, an unknown path (404 `/errors/not-found`) or method (405 `/errors/method-not-allowed`), and the
  one 500 (`/errors/internal`, generic detail, a request id).
- Ids are opaque strings (`W031`, `S204`, `T09`); database integers never reach the wire or the logs. Timestamps are
  UTC with a Z.
- A party's size is `covers`; a table's capacity is `seats`. Minutes are whole numbers, rounded down.
- Logs are one line per request and per event on stdout; a guest's phone number never appears in a log line or an event.

<!-- learntube:start -->
---

[![tests](https://github.com/adityavish-02/tableturn-python/actions/workflows/tests.yml/badge.svg)](https://github.com/adityavish-02/tableturn-python/actions/workflows/tests.yml)

### Progress

- [x] Ticket 1 · The floor, as something you can look at
- [x] Ticket 2 · A party joins the list
- [x] Ticket 3 · The wait you quote, and the wait they actually have
- [x] Ticket 4 · Three ways to say no
- [x] Ticket 5 · The table turns
- [x] Ticket 6 · A board nobody can wipe
- [x] Ticket 7 · One file becomes an app
- [x] Ticket 8 · The rule table, and then the rule changes
- [x] Ticket 9 · It runs on the machine by the till
- [x] Ticket 10 · It survives the nightly power cut

Built by Aditya Kumar Vishwakarma on [LearnTube Guided Projects](https://guidedprojects.learntube.ai).
<!-- learntube:end -->

---

## Full-Stack & Production Enhancements

- **Live API & Swagger Docs**: [https://tableturn-api-u0ck.onrender.com/docs](https://tableturn-api-u0ck.onrender.com/docs) (`/health`, `/ready`, `/metrics`). *(Note: Free-tier Render instances sleep after ~15 min idle and take 30–60s to wake.)*
- **PostgreSQL & Migrations**: Supports local SQLite (`sqlite:///./tableturn.db`) and Neon/Render PostgreSQL via `DATABASE_URL` (`normalize_database_url` handles `postgres://` / `postgresql://` + `sslmode=require`), Alembic migrations (`python -m tableturn.start`), and append-only `events` triggers tested on both SQLite and PostgreSQL.
- **Auth, RBAC & Hardening**: Argon2id password hashing, HS256 JWT access/refresh tokens (`/auth/login`, `/auth/refresh`, `/auth/me`, `/users`), `OpsUserDep`/`ManagerUserDep` route protection, sliding-window rate limits on `/auth/*` and `/guest/*`, strict `CORS_ORIGINS` allow-list, structured JSON logs with `X-Request-ID`, and optimistic concurrency locking (`DiningTable.version`, `Party.version`).
- **Real-Time Sync (SSE)**: Post-commit in-memory `RealtimeBroker` powering `GET /stream/staff` and code-scoped `GET /stream/guest/{guest_code}` (`Last-Event-ID` catch-up replay + 15s heartbeats).
- **Quality & Coverage**: Ruff + Mypy clean; **`112` passed (`96%` coverage; `98%` on `routers/stream.py`)**, `pip-audit` `0` vulnerabilities. See `../docs/DEPLOYMENT.md` for deployment steps and env variables.

