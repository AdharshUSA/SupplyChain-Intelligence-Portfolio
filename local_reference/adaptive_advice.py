"""Contextual recommendations: distinct views of the same evidence-backed review."""
from decimal import Decimal
from metric_response import valid_group,numeric_facts,coverage,fmt,identity,decimal
from scope_reasoning import CAP,DEMAND,STOCK,SUP,VAR,EVENT,WINDOW,EXPOSURE,REPL

# Generic role suggestions and prerequisites, not actual staffing or promises.
GUIDES={
 CAP:("peak_utilization_pct","Capacity planning","Reconcile modeled load against effective capacity for the affected resource. Evaluate feasible load smoothing or alternate capacity.","Verify weekly load, effective capacity, constraints and cost/service tradeoffs.","Could reduce modeled overload if feasible; actual fulfillment improvement is not established."),
 STOCK:("projected_shortage_units","Inventory planning","Check item/store stock, expected receipts and replenishment constraints before revising quantities.","Reconcile demand, inventory position, lead times and available supply.","Could reduce projected shortage exposure; actual avoided stockouts are not established."),
 DEMAND:("projected_demand","Demand planning","Validate forecast assumptions, product mix and forecast horizon before adjusting the plan.","Compare to compatible actual demand, forecast errors and changed assumptions.","Could improve forecast alignment; realized accuracy gains are not established."),
 SUP:("supplier_risk_score","Supplier management","Review the cited supplier's risk drivers and feasible alternative supply.","Verify supplier commitments, lead-time evidence, exposure and qualification constraints.","Could improve resilience; supplier failure probability or savings are not established."),
 VAR:("scenario_std_transit_days","Transportation planning","Review modeled contract transit variability and consider feasible carrier or buffer alternatives.","Check same-contract scenario assumptions against independent shipment observations.","Could improve planning robustness; actual carrier performance gains are not established."),
 EVENT:("mean_elapsed_minutes","Logistics operations","Review the selected observed event process and timestamp completeness.","Verify elapsed-time definition, eligible population and approved service targets.","Could inform process improvement; no SLA gain is established."),
 WINDOW:("within_window_pct_of_evaluable","Pickup operations","Review the distribution of early, within-window and late evaluable pickups.","Check window evaluability, denominator, scheduling definitions and missing coverage.","Could improve scheduling decisions; no SLA or OTIF gain is established."),
 REPL:("allocated_order_quantity","Replenishment planning","Reconcile proposed allocated and deferred quantities against replenishment demand.","Check item-level eligibility, allocation constraints and capacity before acting.","Could improve replenishment feasibility; no actual fulfillment gain is established."),
 EXPOSURE:("max_safety_stock_change_vs_contract_baseline_units","Inventory and transportation planning","Validate lead-time variability assumptions before reviewing inventory buffer exposure.","Match scenario, item/store, contract linkage and inventory policy assumptions.","Could improve buffer robustness; no approved stock change or realized savings is established.")
}
def build(groups,mode):
    if mode not in ("recommend","prioritize","priority_rationale","checks","owners","benefits","decision_plan","corrective_actions"):return None
    items=[];unavailable=[]
    for g in groups:
        if not valid_group(g):return None
        guide=GUIDES.get(g["tool_key"])
        if not guide:unavailable.append(g["title"]);continue
        metric,role,action,check,benefit=guide
        cs=numeric_facts(g,metric)
        if not cs:
            unavailable.append(g["title"]);continue
        # Same metric and exact scope; no network-wide or cross-domain ranking.
        if len({(str(c.get("unit")),str(c.get("source_datasets"))) for c in cs})!=1:
            unavailable.append(g["title"]);continue
        if g["tool_key"] in (CAP,STOCK,SUP,VAR):
            d=max(decimal(c["value"]) for c in cs);ties=[c for c in cs if decimal(c["value"])==d]
        else:ties=cs[:1]
        c=ties[0];d=decimal(c["value"])
        first=(g["tool_key"]==CAP and c.get("unit") in (None,"","%","pct","percent","percentage") and d>Decimal(100)) or (g["tool_key"]==STOCK and c.get("unit") in (None,"units","unit") and d>0)
        rationale=("A cited modeled constraint indicator is present." if first else "The evidence supports validation and review, but does not establish calibrated urgency.")
        signal="; ".join(identity(x)+" — "+fmt(x) for x in ties[:3])
        if len(ties)>3:signal+="; additional tied shown records are not listed"
        items.append(dict(title=g["title"],signal=signal,action=action,owner=role,check=check,benefit=benefit,rationale=rationale,
                          priority="Review first" if first else "Validate and review",scope=coverage(g),
                          dependencies=[x["fact_id"] for x in ties]))
    items.sort(key=lambda x:0 if x["priority"]=="Review first" else 1)
    if not items:return dict(mode=mode,items=[],unavailable=unavailable,boundary="No approved review rule has adequate matching evidence. Analyze or validate the requested metric first.")
    return dict(mode=mode,items=items,unavailable=unavailable,boundary="Suggested human review only. Different metrics and populations are not assigned a common economic priority; no gain or operational change is guaranteed.")

def text(p):
    if not p:return "No verified review is available."
    heads={"recommend":"Suggested next steps","prioritize":"Review priorities","priority_rationale":"Why these reviews are prioritized",
           "checks":"Before deciding, validate","owners":"Suggested review owners","benefits":"Potential benefits, not commitments",
           "decision_plan":"Decision support plan","corrective_actions":"Corrective action review"}
    lines=[heads[p["mode"]]]
    for x in p["items"]:
        lines.append(x["title"]+" — "+x["signal"])
        m=p["mode"]
        if m=="recommend":lines.append(x["action"])
        elif m=="prioritize":lines.append(x["priority"]+": "+x["action"])
        elif m=="priority_rationale":lines.append(x["priority"]+". "+x["rationale"])
        elif m=="checks":lines.append(x["check"])
        elif m=="owners":lines.append(x["owner"]+" (suggested role, not an assigned individual).")
        elif m=="benefits":lines.append(x["benefit"])
        else:lines.extend([x["priority"]+": "+x["action"],"Suggested owner: "+x["owner"],"Before deciding: "+x["check"]])
        lines.append(x["scope"])
    if p["unavailable"]:lines.append("No matching approved review for: "+", ".join(p["unavailable"])+".")
    lines.append(p["boundary"])
    return "\n\n".join(lines)
