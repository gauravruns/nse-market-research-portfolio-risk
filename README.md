# 📊 NSE Market Research & Portfolio Risk Platform

**Indian Capital Markets Research, Volatility Intelligence & Portfolio Risk Dashboard**

🌐 **Live App (Railway):** [https://greek-gods-trading-arena-production.up.railway.app](https://greek-gods-trading-arena-production.up.railway.app)  
📦 **GitHub Repository:** [https://github.com/gauravruns/nse-market-research-portfolio-risk](https://github.com/gauravruns/nse-market-research-portfolio-risk)

An end-to-end Indian securities research, volatility analysis, scenario stress-testing, and portfolio risk management platform powered by **live NSE India market feeds (MCP)**, **Black-Scholes-Merton / Binomial valuation**, and **historical tail-risk analytics (VaR / CVaR)**.

---

## ✨ Key Features

- **🔍 Global NSE Security Search & Intelligence Modal:** Search any NSE-listed equity or index (e.g., `RELIANCE`, `TCS`, `HDFCBANK`, `NIFTY`, `BANKNIFTY`) directly from the navbar to view live spot price, 52-week range, realized volatility (`20D` / `60D`), **India VIX**, `99% 1D VaR`, and an interactive **ATM ± 5 BSM Option Chain** with one-click export into Calculator, Volatility Engine, or Scenarios.
- **⚡ Volatility Engine (`/volatility-engine`):** Live NSE / India VIX regime classifier (`HIGH` / `LOW` / `NEUTRAL`), 52-week HV Rank & Percentile, multi-horizon **Realized Volatility Cone (`10D / 20D / 60D / 120D`)**, and historical VaR/CVaR metrics.
- **⏱ Weekly Decay Optimizer (`/decay-optimizer`):** Entry/exit timing engine modeling non-linear time decay and gamma risk across 0–7 DTE windows.
- **📐 Strategy Lab (`/strategy-lab`):** Interactive multi-leg strategy architect, payoff visualizer (Chart.js), strategy comparison, and macro scenario simulator.
- **🔢 Pricing & Parity Calculator (`/calculator`):** Closed-form **Black-Scholes-Merton**, single-pass 200-step **Binomial (CRR)** tree, and **Put-Call Parity** arbitrage detector with one-click NSE Spot & HV auto-fill.
- **🌩 Scenario Stress Engine (`/scenarios`):** Stress-tests positions across 6 classic market shocks plus **symbol-specific empirical VaR & worst 5-day historical drawdown shocks** computed from NSE EOD history.
- **📊 Portfolio Risk Dashboard (`/portfolio`):** Multi-position portfolio aggregation with live NSE spot lookup, desk risk-limit gauges, and automated hedging recommendations.
- **🏟 Greek Gods Arena (`/arena`):** 6-level interactive portfolio hedging simulation campaign with XP progression.

---

## 📁 Project Structure

```text
nse-market-research-portfolio-risk/
├── app.py                     ← Flask app factory, structured logging & global error handlers
├── config.py                  ← Env-driven config (Dev/Prod/Test, desk limits, NSE MCP URLs)
├── Procfile                   ← Production Gunicorn entrypoint for Railway / Render
├── requirements.txt           ← Python dependencies (Flask 3.0.3, Gunicorn 22.0.0)
├── routes/
│   ├── ui.py                  ← UI Blueprint serving all 9 HTML pages & form workflows
│   └── api.py                 ← Versioned JSON REST API (/api/v1 & /api compatibility)
├── services/
│   ├── nse_client.py          ← Streamable HTTP MCP client (NSE CM Market & Bhavcopy) + TTL cache
│   ├── quant_analytics.py     ← Volatility Cone, 52W HV Rank, Historical VaR & Expected Shortfall
│   ├── pricing.py             ← BSM, single-pass CRR Binomial, Put-Call Parity, Portfolio Risk
│   └── arena_engine.py        ← 6-level Arena simulation engine
├── utils/
│   └── helpers.py             ← Safe numeric parsing & dynamic form-row extraction
├── tests/
│   └── test_app.py            ← 20 unit & integration tests (pricing, analytics, MCP, routes, API)
├── templates/                 ← Jinja2 templates (unified dark-gold UI shell)
└── static/                    ← Stylesheets & JS assets
```

---

## 📡 NSE India MCP Integration

The backend connects directly to NSE India's official **Streamable HTTP** Model Context Protocol (MCP) endpoints:

| Endpoint | Purpose | Caching & Capabilities |
| :--- | :--- | :--- |
| `https://mcp.nseindia.in/cmmkt/mcp` | Live / intraday Capital Market snapshots (`18` tools) | `60s` TTL cache — `cm_get_stock_quote`, `cm_get_index_quote` (`NIFTY 50`, `NIFTY BANK`, `INDIA VIX`) |
| `https://mcp.nseindia.in/bhavcopy/cm/mcp` | Historical daily EOD Bhavcopy data (`25` tools) | `6h` TTL cache — `search_symbols`, chunked 1-year `get_stock_history`, `get_index_history` (`India VIX`) |

- **Resilient Fallback:** If upstream NSE MCP endpoints are unreachable or disabled (`NSE_MCP_ENABLED=false`), API payloads explicitly set `is_live: false` (`source: "reference_fallback"`) and serve deterministic reference data so the UI stays functional.
- **Scope Note:** NSE's MCP endpoints serve the **Capital Market (CM)** segment (cash equities, indices, and India VIX), so option chains displayed in the UI are theoretical BSM values derived from live CM spot prices and realized volatility / India VIX.

---

## 📊 Pages & API Endpoints

### Web Pages
| Page | URL | Purpose |
| :--- | :--- | :--- |
| Home | `/` | Platform overview, Greek guide, and navigation |
| Study Hub | `/study` | Primary & advanced Greeks, formulas, and market case studies |
| Volatility Engine | `/volatility-engine` | Live NSE/VIX regime analysis, Volatility Cone, and Historical VaR |
| Decay Optimizer | `/decay-optimizer` | Weekly time-decay curve and entry/exit timing engine |
| Strategy Lab | `/strategy-lab` | Multi-leg payoff builder, library, and comparison charts |
| Calculator | `/calculator` | BSM, CRR Binomial, and Put-Call Parity calculator with NSE auto-fill |
| Scenarios | `/scenarios` | Classic + empirical NSE VaR/Crash stress testing |
| Portfolio Dashboard | `/portfolio` | Multi-leg risk aggregation, limit gauges, and recommendations |
| Arena | `/arena` | 6-level interactive hedging game |

### REST API (`/api/v1`)
- `GET /api/v1/health` — Service health check
- `GET /api/v1/market/mcp-status` — Live connection & tool discovery status for both NSE MCP servers
- `GET /api/v1/market/search?q=<query>` — Live NSE equity & index symbol search
- `GET /api/v1/market/quote?symbol=<sym>` — Live/cached spot quote & 52-week range
- `GET /api/v1/market/analytics?symbol=<sym>&days=7` — Full volatility cone, VaR/CVaR, India VIX, and BSM option chain
- `GET /api/v1/market/option-chain?symbol=<sym>&days=7` — Theoretical BSM option chain (ATM ± 5 strikes)
- `POST /api/v1/iv-rank` — IV Rank, IV Percentile & regime signal
- `POST /api/v1/theta-timing` — Weekly DTE timing signal
- `POST /api/v1/arena/start` & `POST /api/v1/arena/move` — Arena simulation endpoints

---

## 🚀 Running Locally & Testing

### 1. Install Dependencies & Run
```bash
pip install -r requirements.txt
python app.py
```
Open **http://127.0.0.1:5000** in your browser.

### 2. Run Automated Tests
```bash
python -m unittest discover -s tests -v
```

### 3. Deploy to Railway
```bash
railway up
```
*(Uses [Procfile](Procfile): `web: gunicorn app:app --bind 0.0.0.0:${PORT:-5000} --workers 2 --threads 4`.)*

---

## 📚 Case Studies Covered

- **GameStop Gamma Squeeze (Jan 2021)** — Gamma amplification and short-option convexity risk
- **XIV Volatility Collapse (Feb 2018)** — Short-volatility tail risk and VIX spike dynamics
- **Bank Nifty Weekly Options (India)** — Expiry-week time decay acceleration and pin risk
- **LTCM Collapse (1998)** — Correlation breakdown and portfolio risk limits failure

---

*ZeTheta Algorithms Private Limited · Market Research & Portfolio Risk Platform*  
*For educational and research purposes only. Not investment advice.*
