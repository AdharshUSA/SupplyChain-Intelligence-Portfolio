# Supply Chain Intelligence | Agentic AI & Conversational BI

A supply chain analytics project combining demand forecasting, inventory planning, long- and rough-cut capacity planning, supplier risk, transportation modeling, and governed analytical workflows.

## Interactive portfolio

This repository contains a **cloud-portable Streamlit demonstration** of the completed local project. It queries a fixed, sanitized snapshot of approved aggregate results and supports interactive tables, charts, scoped comparisons, conversational follow-ups, and confirmed read-only review workflows.

**Hosted demo mode supports optional live Gemini 3.5 Flash-Lite inference via Google AI Studio.** The model interprets eligible questions and generates general explanations; verified deterministic analytics supply all business figures. It never executes model-generated SQL, live company queries, approvals, dispatches, or policy changes. If the live model is disabled or unavailable, snapshot analytics remain available. The full local application uses Ollama and the original approved analytical runtime; selected accepted Python components are included under `local_reference/` for technical review, not as a standalone executable distribution.

### Run locally

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open the URL printed by Streamlit. To validate the included portable application:

```bash
python test_portfolio.py --ui
```

### Enable live AI (optional)

Use a Gemini API key from an eligible free-plan account, without upgrading to paid billing if zero cost is required. Confirm your current limits in the Google AI Studio rate limits dashboard. For the already-deployed Streamlit app, open its app settings and add these entries in **Secrets**:

```toml
PORTFOLIO_LLM_ENABLED = true
GEMINI_API_KEY = "REPLACE_WITH_YOUR_PRIVATE_KEY"
```

Never commit the real key or paste it into chat, logs, or notebooks. Local testing may use equivalent environment variables. The public UI discloses that the current visitor question may be sent to Google Gemini and lets visitors turn live AI off. Free-tier prompts may be used to improve Google's products. Do not enter personal or confidential information. Snapshot rows, prior turns, databases, and executable tools are not sent to the provider.

Request caps: twelve attempted calls per browser session, three per minute and thirty per rolling day per app process. Restarting the app resets process caps; the provider's project quota is authoritative. No automatic retries or paid-provider failover. Free access is not guaranteed. The app labels each successful live response and fallback separately; all automated transport tests use a mock, not actual API calls.

### Try these questions

- Explain EOQ in simple terms (live general explanation).
- Where are the choke points in the network? (live intent interpretation).
- Which resources have the highest capacity utilization?
- What about the second resource?
- What actions would you recommend?
- Show that as a chart.
- Compare pickup and delivery elapsed times.
- Compare baseline and severe stress transportation scenarios.
- Plan a review of demand, inventory and capacity.
- Run workflow.

## Business capabilities

| Planning | Logistics |
| --- | --- |
| Demand forecast and product/store breakdowns | Observed pickup and delivery elapsed time |
| Modeled stockout exposure | Modeled transit variability |
| Long-term expansion strategies | Transportation optimization and disruption scenarios |
| Rough-cut capacity bottlenecks | Inventory and transport feedback |
| Supplier risk and lead-time analysis | Independent scenario scope selection |
| Stored what-if simulation | Human-reviewed decision support |

## Architecture

```mermaid
flowchart TD
    A[Planning and logistics data engineering] --> B[Validated local analytical datasets]
    B --> C[Approved read-only analytical tools]
    C --> D[Local agent and Ollama inference]
    C --> E[Verified dashboard aggregates]
    D --> F[Local unified Streamlit app]
    E --> G[Sanitized fixed portfolio snapshot]
    G --> H[Portable Streamlit app]
    H --> I[Verified read-only conversational analytics]
    H --> J[Optional hosted LLM intent and education]
    J --> K[Validated route selection]
    K --> I
```

The local project brings together Python, SQL, DuckDB, PyArrow, AWS analytics infrastructure, Streamlit, Tableau, LangGraph and Ollama. The hosted demonstration deliberately removes the machine-specific runtime and cloud credentials, using the exported snapshot for all analytical facts.

## Evidence and governance

- 9 planning views, 61 independent logistics scopes, 5 inventory-feedback scopes.
- Observed events and modeled outcomes are explicitly separated.
- No delivery on-time rate, actual carrier SLA, realized savings or network-wide causal claim is inferred from unavailable evidence.
- Selected business identifiers are replaced with presentation aliases; no mapping or raw events are included.
- The original local Module 24 release was validated with 29 automated live UI checks and six manual browser checks. Portfolio validation is separate.
- No operational actions or automated approvals are supported.

See [data notes](DATA_NOTES.md) and [local source reference](local_reference/README.md).
