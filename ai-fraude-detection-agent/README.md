# RiskPulse — AI-Powered Financial Fraud Detection & Investigation System

**RiskPulse** is an end-to-end AI fraud detection and investigation platform for real-time Indian UPI and digital banking transactions. It combines **XGBoost**, **Isolation Forest**, **SHAP explainability**, **NetworkX fraud graph analysis**, a **Google ADK multi-agent investigation pipeline**, and a dark SOC **React + Vite + Tailwind CSS v4** dashboard backed by **PostgreSQL 16** and **FastAPI**.

> **Status:** Working end-to-end MVP / demo platform. ML models are trained on a synthetic 5,000-transaction Indian UPI dataset, and Redpanda (Kafka-compatible broker) is provisioned via Docker Compose on `localhost:9092` ready for streaming workers.

---

## Architecture

```mermaid
flowchart LR
  UI["React + Vite + Tailwind v4<br/>Dashboard (:5173)"] -->|"REST (CORS)"| API["FastAPI Backend (:8000)"]
  API -->|"WS /ws/alerts"| UI
  API --> PG["PostgreSQL 16<br/>(fraud_db :5432)"]
  RP["Redpanda Kafka Broker<br/>(localhost:9092)"]

  API --> NET["NetworkX DiGraph<br/>Mule Rings & Shared Devices"]
  NET <--> PG

  API --> ML["XGBoost + Isolation Forest<br/>+ SHAP Explainer"]
  ML <--> PG

  API -->|"risk_score >= 60"| ADK["Google ADK root_agent<br/>(SequentialAgent)"]
  subgraph Stage1["Stage 1 — ParallelAgent"]
    BA["behavioral_agent"]
    GA["geo_velocity_agent"]
    NA["network_graph_agent"]
    PA["policy_agent"]
  end
  ADK --> Stage1
  Stage1 --> SYN["Stage 2 — investigation_synthesizer<br/>(InvestigationReport JSON)"]
  SYN --> PG
```

### How Scoring & Investigation Work
1. **Feature Engineering & Geo-Velocity:** Queries customer history in PostgreSQL to compute rolling 10-minute / 1-hour velocity, failed attempts, new-device flags, and Haversine travel distance/speed (`km/h`).
2. **ML & Anomaly Detection:** Runs **XGBoost** (raw features for unit-accurate SHAP values) and **Isolation Forest** (fitted strictly on normal baseline rows) and extracts the top 3–5 **SHAP** attributions.
3. **Graph Relationship Analysis:** Builds a **NetworkX** directed graph (`Account`, `Device`, `Phone` nodes; `TRANSFERRED_TO`, `USED_DEVICE`, `USES_PHONE` edges) to detect **Fan-in / Money Mule Rings** and **Shared Device Clusters**.
4. **Calibrated Dynamic Risk Score (`0–100`):** Combines ML probability, anomaly score, domain flags, and scoped network risk into `LOW (<40)`, `MEDIUM (40–59)`, `HIGH (60–84)`, and `CRITICAL (>=85)`.
5. **Multi-Agent Investigation (`risk_score >= 60`):** Launches four concurrent **Google ADK** specialist agents with isolated DB sessions, synthesizes a strict Pydantic `InvestigationReport`, persists it in `fraud_alerts.agent_report_json` (`JSONB`), and pushes a live event over `WS /ws/alerts`.
6. **Deterministic Fallback:** If `GOOGLE_API_KEY` is missing or Gemini hits rate limits, a clearly tagged rule-based fallback report (`investigation_source: "fallback_rule_based"`) ensures the API remains responsive.

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | React 19, Vite 6, Tailwind CSS v4 (`@tailwindcss/vite`), `lucide-react`, `recharts`, `react-force-graph-2d` |
| **Backend** | Python (3.12+ / verified on 3.14), FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2, `psycopg2-binary`, WebSockets |
| **ML & Explainability** | XGBoost, Scikit-learn (`IsolationForest`, `StandardScaler`), SHAP (`TreeExplainer`), Pandas, NumPy |
| **Graph Analysis** | NetworkX (`DiGraph`) |
| **Agentic AI** | Google ADK (`LlmAgent`, `ParallelAgent`, `SequentialAgent`, `Runner`, `InMemorySessionService`), Gemini (`gemini-3.1-flash-lite` configurable via `GEMINI_MODEL`) |
| **Database & Infra** | PostgreSQL 16, Redpanda (Kafka-compatible API on `localhost:9092`), Docker Compose |
| **Testing** | Pytest, FastAPI `TestClient` |

---

## Project Structure

```text
.
├── docker-compose.yml            # PostgreSQL 16 + Redpanda
├── .env.example                  # Placeholder environment variables
├── .gitignore
├── PROJECT_SPEC.md               # Problem statement & demo scenario specs
├── README.md
├── backend/
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py               # FastAPI app, REST endpoints, WS /ws/alerts, demos
│   │   ├── schemas.py            # Pydantic request/response & InvestigationReport schemas
│   │   ├── ws.py                 # WebSocket AlertConnectionManager
│   │   ├── db/
│   │   │   ├── database.py       # SQLAlchemy engine, SessionLocal, init_db()
│   │   │   └── models.py         # Customer, Transaction, FraudAlert, AnalystFeedback
│   │   ├── ml/
│   │   │   ├── features.py       # Shared feature names & Haversine helper
│   │   │   ├── train.py          # Synthetic data generator & model trainer
│   │   │   ├── scorer.py         # Real-time scorer, SHAP & risk calibration
│   │   │   └── artifacts/        # xgb_model.joblib, isolation_forest.joblib, scaler.joblib, metadata.json
│   │   ├── graph/
│   │   │   └── network.py        # NetworkX fraud network analyzer
│   │   └── agents/
│   │       ├── tools.py          # 4 ADK specialist tool functions
│   │       └── agent.py          # ParallelAgent + SequentialAgent ADK pipeline
│   └── tests/
│       ├── test_phase2.py        # ML, SHAP, geo-velocity & graph tests
│       └── test_phase3.py        # ADK wiring, policy, tools, REST & WS tests
└── frontend/
    ├── package.json
    ├── vite.config.js
    ├── index.html
    └── src/
        ├── App.jsx
        ├── index.css             # Tailwind v4 (@import "tailwindcss";)
        ├── api/client.js         # REST + auto-reconnecting WebSocket client
        ├── utils/format.js       # INR formatting, badges, SHAP labels
        └── components/           # TopBar, KpiBar, RiskTrendChart, AlertFeed, CaseDrawer, ShapChart, NetworkGraph, ToastStack
```

---

## Practical Demo Scenarios

All three scenarios can be triggered with one click from the dashboard top bar or via REST:

1. **Scenario 1 — Unusual UPI Burst (`POST /api/demo/scenario-1`):** A small-UPI customer (avg `₹450`) experiences failed attempts followed by rapid high-value transfers (`₹45,000–₹85,000`) from an unrecognized device.
2. **Scenario 2 — Mule Network Ring (`POST /api/demo/scenario-2`):** Five accounts funnel funds to a single common hub account within 12 minutes while multiple accounts share the same `device_id`.
3. **Scenario 3 — Impossible Travel (`POST /api/demo/scenario-3`):** Transactions from Visakhapatnam and Mumbai occur 15 minutes apart (`~1,102 km`, `~4,408 km/h`).

---

## Getting Started

### Prerequisites
- **Docker Desktop** (running)
- **Python 3.12+** (tested on Python 3.14.4)
- **Node.js 20+** and **npm**
- A **Google AI Studio** API key (`GOOGLE_API_KEY`) for live multi-agent Gemini reports *(optional — falls back cleanly to rule-based reports without a key)*

### 1. Configure Environment
From the project root (`docker-compose.yml` directory):

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set your real `GOOGLE_API_KEY` (never commit `.env`):

```env
DATABASE_URL=postgresql+psycopg2://fraud_user:fraud_pass@localhost:5432/fraud_db
KAFKA_BOOTSTRAP_SERVERS=localhost:9092
GOOGLE_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.1-flash-lite
```

> **Note:** On newer Gemini API keys, `gemini-2.5-flash` may return `404 NOT_FOUND`; `gemini-3.1-flash-lite` is set as the default and works reliably with Google ADK.

### 2. Start Docker Infrastructure (PostgreSQL 16 & Redpanda)

```powershell
cd path\to\ai-fraude-detection-agent
docker compose up -d
docker compose ps
```

- **PostgreSQL 16:** `localhost:5432` (`fraud_db`, user `fraud_user`, password `fraud_pass`)
- **Redpanda Kafka API:** `localhost:9092` (Admin API: `9644`)

### 3. Set Up & Run the FastAPI Backend

```powershell
cd path\to\ai-fraude-detection-agent
python -m venv backend\.venv
.\backend\.venv\Scripts\pip.exe install -r backend\requirements.txt

# (Optional if artifacts already exist) Generate synthetic data & train ML models
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe -m app.ml.train

# Start FastAPI server (auto-creates database tables on startup)
.\backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --reload --port 8000
```

Verify health: `http://localhost:8000/health` → `{"status":"ok","database":"connected"}`  
Interactive API docs: `http://localhost:8000/docs`

*(On macOS/Linux, replace `.\backend\.venv\Scripts\...` with `backend/.venv/bin/...`.)*

### 4. Set Up & Run the React Dashboard

Open a new terminal in the project root:

```powershell
cd path\to\ai-fraude-detection-agent
npm --prefix frontend install
npm --prefix frontend run dev
```

Open **`http://localhost:5173`**.

*(Production build: `npm --prefix frontend run build` → outputs to `frontend/dist/`.)*

---

## Key API Endpoints

| Method & Path | Description |
| --- | --- |
| `GET /health` | Verifies PostgreSQL connectivity |
| `GET /api/stats` | Live KPI aggregates (transactions, active alerts, confirmed fraud, avg score) |
| `POST /api/transactions/score` | Stores & scores a transaction; runs ADK investigation + WS broadcast when `risk_score >= 60` |
| `GET /api/alerts` | Lists alerts (`?risk_level=&status=&limit=`) |
| `GET /api/alerts/{alert_id}` | Full alert detail: SHAP factors, AI report, specialist findings, NetworkX subgraph, feedback history |
| `POST /api/alerts/{alert_id}/action` | Analyst decision (`APPROVE`, `HOLD`, `REQUEST_MFA`, `CONFIRM_FRAUD`, `FALSE_POSITIVE`) + optional notes |
| `POST /api/demo/scenario-1` | Triggers Scenario 1 (Unusual UPI Burst) |
| `POST /api/demo/scenario-2` | Triggers Scenario 2 (Mule Network Ring) |
| `POST /api/demo/scenario-3` | Triggers Scenario 3 (Impossible Travel) |
| `WS /ws/alerts` | Real-time `alert_created` and `alert_updated` broadcasts |

---

## Running Tests

With PostgreSQL running (`docker compose up -d`):

```powershell
cd path\to\ai-fraude-detection-agent
$env:PYTHONPATH = "backend"
# Set a placeholder key to run offline without consuming Gemini API quota
$env:GOOGLE_API_KEY = "your_offline_test"
.\backend\.venv\Scripts\pytest.exe backend\tests\test_phase2.py backend\tests\test_phase3.py -v
```

---

## Security Notes Before Pushing to GitHub
- Confirm `.env` is **not** staged (`git status` should never list `.env`).
- Only `.env.example` (with placeholder values) should be committed.
- If a real API key was ever pasted into a tracked file or shared publicly, rotate it in Google AI Studio.
