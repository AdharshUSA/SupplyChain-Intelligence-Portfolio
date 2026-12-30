# Supply Chain Intelligence | Agentic AI & Conversational BI

A supply chain analytics project combining demand forecasting, inventory planning, long- and rough-cut capacity planning, supplier risk, transportation modeling, and governed analytical workflows.

## Interactive portfolio

This repository contains a **cloud-portable Streamlit demonstration** of the completed local project. It queries a fixed, sanitized snapshot of approved aggregate results and supports interactive tables, charts, scoped comparisons, conversational follow-ups, and confirmed read-only review workflows.

**Hosted demo mode is deterministic.** It does not run an LLM, perform live cloud queries, approve decisions, dispatch shipments, or change operational policies. The full local application uses Ollama and the original approved analytical runtime; selected accepted Python components are included under `local_reference/` for technical review, not as a standalone executable distribution.

### Run locally

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open the URL printed by Streamlit. To validate the included portable application:

```bash
python test_portfolio.py --ui
```

### Try these questions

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
    H --> I[Deterministic conversational analytics]
```

The local project brings together Python, SQL, DuckDB, PyArrow, AWS analytics infrastructure, Streamlit, Tableau, LangGraph and Ollama. The hosted demonstration deliberately removes the machine-specific runtime and cloud credentials, using only the exported snapshot.

## Evidence and governance

- 9 planning views, 61 independent logistics scopes, 5 inventory-feedback scopes.
- Observed events and modeled outcomes are explicitly separated.
- No delivery on-time rate, actual carrier SLA, realized savings or network-wide causal claim is inferred from unavailable evidence.
- Selected business identifiers are replaced with presentation aliases; no mapping or raw events are included.
- The original local Module 24 release was validated with 29 automated live UI checks and six manual browser checks. Portfolio validation is separate.
- No operational actions or automated approvals are supported.

See [data notes](DATA_NOTES.md) and [local source reference](local_reference/README.md).
