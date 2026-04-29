# Microclimate Radar 🌦️

A real-time, hyperlocal weather radar for Singapore that helps outdoor enthusiasts find the nearest park that will stay **dry and cool for the next 2 hours**. Built on NEA / data.gov.sg open data and OneMap base layers, with a custom AI nowcasting model.

> **Status:** scaffolding — see [milestones](#milestones).

---

## Features (target)

- 🗺️ Interactive OneMap canvas with animated rain, wind, and lightning overlays.
- ⏱️ Fluid timeline scrubber from −1 h (history) to +2 h (forecast).
- 🌳 Color-coded park pins with a per-activity "outdoor score" (running, picnic, cycling, kids).
- 🤖 Custom ConvLSTM / optical-flow nowcasting model trained on 1-min NEA data.
- 📡 Live WebSocket updates as new station readings stream in.
- 📍 "Best parks near me" geolocation sort.

---

## Architecture

```
NEA APIs ─┐
OneMap ───┼─▶ ingest worker ─▶ Postgres (Timescale + PostGIS) ─▶ FastAPI ─▶ Next.js + MapLibre + deck.gl
          │                                            ▲
          └────────── Redis cache ─────────────────────┘
                              │
                          ONNX nowcaster (PyTorch ConvLSTM, baseline: optical flow)
```

Monorepo layout:

```
weather/
├── api/         # FastAPI: REST + WebSocket, ML serving
├── ingest/      # Python worker: polls NEA every 60s
├── ml/          # Notebooks + training code; exports ONNX → api/models/
├── web/         # Next.js 14 + TS + Tailwind + MapLibre + deck.gl
├── infra/
│   ├── db/init/ # SQL run on first DB boot (extensions, schema, seeds)
│   └── azure/   # Bicep / az-cli deployment scripts
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## Quick start (local)

**Prereqs:** Docker Desktop, Node 20+, Python 3.11+ (only needed if you want to run services outside Docker).

```bash
# 1. Clone & configure
cp .env.example .env
# Edit .env — fill in ONEMAP_EMAIL / ONEMAP_PASSWORD (or paste a ONEMAP_TOKEN for first boot)

# 2. Bring up everything
docker compose up --build

# 3. Open the app
open http://localhost:3000        # frontend
open http://localhost:8000/docs   # FastAPI Swagger
```

The ingestion worker starts polling immediately, so data accumulates in Postgres from minute 1.

---

## Data sources

All from [data.gov.sg](https://data.gov.sg/) (NEA realtime APIs) — no API key required.

We use the **v2** API at `https://api-open.data.gov.sg/v2/real-time/api`:

| Endpoint                | Stations | Cadence | Use                              |
| ----------------------- | -------- | ------- | -------------------------------- |
| `/air-temperature`      | 16       | 1 min   | Heat index, "cool" score         |
| `/rainfall`             | 63       | 5 min   | **Primary nowcast input**        |
| `/relative-humidity`    | 16       | 1 min   | Heat index                       |
| `/wind-speed`           | 17       | 1 min   | Wind particle layer + advection  |
| `/wind-direction`       | 17       | 1 min   | Wind particle layer + advection  |
| `/two-hr-forecast`      | 47 areas | 30 min  | Baseline / fallback forecast     |
| `/lightning` *(v1 only)*| n/a      | 1 min   | Safety alerts (currently 403)    |

Plus [OneMap](https://www.onemap.gov.sg/apidocs/) for tiles and the `nationalparks` / `sportsg_sport_facilities` themes.

---

## Milestones

- [x] **W1** — Repo + DB + ingestion writing rows  *(NEA v2 + 504 parks imported via OneMap themes)*
- [x] **W2** — MapLibre UI + live station markers + timeline + park leaderboard
- [x] **W3** — Optical-flow nowcaster (gridder) + animated rain layer (deck.gl `BitmapLayer`) + park scoring
- [ ] **W4** — ConvLSTM training + ONNX export + A/B switch
- [ ] **W5** — Wind particles, lightning alerts, activity filters, mobile polish
- [ ] **W6** — Azure deploy, monitoring, demo video

## Operations cheatsheet

```bash
# Re-import OneMap parks/sports facilities (idempotent)
docker compose exec ingest python -m worker.import_parks

# Run the gridder once on demand (normally runs every 5 min)
docker compose exec ingest python -c "from worker.gridder import run_once; print(run_once())"

# Inspect the stack
docker compose ps
docker compose logs --tail=80 -f ingest      # live ingest events
curl -s http://localhost:8000/api/now | jq
curl -s 'http://localhost:8000/api/forecast/grid?kind=forecast' | jq '.frames | length'
```

---

## Security

- **Never commit `.env`.** `.gitignore` covers it.
- The OneMap JWT is short-lived (~3 days). Backend auto-refreshes using `ONEMAP_EMAIL` / `ONEMAP_PASSWORD`.
- If you ever paste a token in chat or commit, **revoke it** by rotating your OneMap password and regenerating.

---

## License

MIT (placeholder — change as needed).
