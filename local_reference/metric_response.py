"""Answer from exact projected facts; requested metric first; no model claims."""
import re
from decimal import Decimal,InvalidOperation
from semantic_intent import norm
from scope_reasoning import EVENT,WINDOW,CAP,VAR,DEMAND,STOCK,SUP,REPL,EXPOSURE

def decimal(v):
    if v is None or isinstance(v,bool):return None
    try:d=Decimal(str(v))
    except (ValueError,InvalidOperation):return None
    return d if d.is_finite() else None

def requested_metric(q):
    n=norm(q)
    if re.search(r"\b(?:affect|impact|influence)\b",n) and re.search(r"\b(?:inventory|safety stock)\b",n) and "transit variability" in n:
        return ("max_safety_stock_change_vs_contract_baseline_units",)
    rules=[
      (r"\b(?:within window|scheduled window|evaluable pickup windows|recorded window)\b",("within_window_pct_of_evaluable",)),
      (r"\b(?:average|mean)\b.*\belapsed time\b",("mean_elapsed_minutes",)),
      (r"\bmedian\b.*\belapsed time\b",("median_elapsed_minutes",)),
      (r"\b(?:p95|95th percentile)\b.*\belapsed time\b",("p95_elapsed_minutes",)),
      (r"\b(?:overloaded weeks|weeks.*overload)\b",("overloaded_weeks",)),
      (r"\b(?:peak utilization|highest capacity utilization|highest utilization)\b",("peak_utilization_pct",)),
      (r"\b(?:supplier risk score|highest risk suppliers)\b",("supplier_risk_score",)),
      (r"\b(?:lowest reliability|least reliable)\b",("reliability_pct",)),
      (r"\b(?:transit variability|transit time variability)\b",("scenario_std_transit_days",)),
      (r"\b(?:projected shortage|shortage units)\b",("projected_shortage_units",))]
    found=[]
    for p,fs in rules:
        if re.search(p,n):found.extend(fs)
    return tuple(dict.fromkeys(found))

def numeric_facts(g,metric):
    return [c for c in g["facts"] if c["column"]==metric and decimal(c["value"]) is not None]

def valid_group(g):
    f=g.get("facts",[])
    return bool(f) and len({x["fact_id"] for x in f})==len(f) and all(x.get("tool_key")==g.get("tool_key") and x.get("context")==g.get("context") and x.get("evidence_population")==g.get("population") for x in f)

def fmt(c):
    d=decimal(c["value"])
    if d is None:return "Unavailable" if c["value"] is None else str(c["value"])
    s=f"{d:,.2f}".rstrip("0").rstrip(".") if d!=d.to_integral_value() else f"{d:,.0f}"
    u=c.get("unit")
    if u in ("percent","pct","percentage","%"):return s+"%"
    return s+(" "+str(u) if u else "")

def identity(c):
    return ", ".join(str(k).replace("_"," ")+": "+str(v) for k,v in c["row_identity"].items() if v is not None) or "Returned record "+str(c["row_number"])

def fact_line(c):return identity(c)+" — "+c["column"].replace("_"," ")+": "+fmt(c)+"."
def coverage(g):
    ctx=", ".join(k+"="+str(v) for k,v in g["context"].items())
    return str(g["population"])+"; "+(ctx or "fixed approved scope")+". "+str(g["displayed_rows"])+" of "+str(g["returned_rows"])+" returned records shown."

PRIMARY={EVENT:("mean_elapsed_minutes","median_elapsed_minutes","p95_elapsed_minutes"),
 WINDOW:("within_window_pct_of_evaluable","within_window_count","evaluable_window_count"),
 CAP:("peak_utilization_pct","overloaded_weeks"),VAR:("scenario_std_transit_days",),
 DEMAND:("projected_demand",),STOCK:("projected_shortage_units",),SUP:("supplier_risk_score",),EXPOSURE:("max_safety_stock_change_vs_contract_baseline_units","max_rop_gap_units")}
def summarize(groups,q,mode="summary",rank=False,force_metrics=()):
    if not groups or not all(valid_group(g) for g in groups):return None
    wanted=tuple(force_metrics) or requested_metric(q)
    sections=[];missing=[]
    for g in groups:
        fs=g["facts"]; chosen=[]
        if wanted:
            for metric in wanted:
                items=numeric_facts(g,metric)
                if not items:continue
                # Rank only one explicitly requested numeric metric at a time,
                # on shown records with matching units and source population.
                if rank and len({(str(c.get("unit")),str(c.get("source_datasets"))) for c in items})==1:
                    items=sorted(items,key=lambda c:decimal(c["value"]),reverse=True)
                    if "lowest" in norm(q):items=list(reversed(items))
                    bound=decimal(items[0]["value"])
                    items=[c for c in items if decimal(c["value"])==bound]
                chosen.extend(items[:5])
            if not chosen:continue
        else:
            # Prefer a reviewed relationship, otherwise choose numeric fields before labels.
            for f in PRIMARY.get(g["tool_key"],()):
                items=numeric_facts(g,f)
                if not items:continue
                if g["tool_key"] in (CAP,STOCK,SUP,VAR):
                    high=max(decimal(c["value"]) for c in items)
                    # Other metrics are shown for the same selected record, not their independent maxima.
                    if not chosen:chosen.extend([c for c in items if decimal(c["value"])==high][:3])
                    else:chosen.extend(c for c in items if c["row_number"]==chosen[0]["row_number"])
                elif g["tool_key"]==DEMAND:chosen.extend(items[:4])
                else:chosen.extend(items[:1])
            chosen=chosen[:5] or [c for c in fs if decimal(c["value"]) is not None][:3] or fs[:2]
        lines=[fact_line(c) for c in chosen]
        deps=[c["fact_id"] for c in chosen]
        if mode=="explain":
            r=next((r for r in g.get("relationships",[]) if set(r["dependencies"])<=set(c["fact_id"] for c in fs)),None)
            if r:
                lines=[r["interpretation"]];deps=r["dependencies"]
            else:lines.append("The recorded metric describes this population; a causal explanation requires compatible driver evidence.")
        if g["tool_key"]==WINDOW:
            den=numeric_facts(g,"evaluable_window_count")
            if den:lines.append("Denominator: "+fmt(den[0])+" evaluable recorded pickup windows.");deps.append(den[0]["fact_id"])
            lines.append("This is not contractual SLA or OTIF performance.")
        if g["tool_key"]==EVENT:lines.append("Observed task elapsed time, not carrier transit or a service-window attainment rate.")
        sections.append(dict(title=g["title"],lines=lines,coverage=coverage(g),dependencies=list(dict.fromkeys(deps))))
    for f in wanted:
        if not any(numeric_facts(g,f) for g in groups):missing.append(f.replace("_"," "))
    if not sections:return dict(sections=[],missing=missing or ["requested metric"],boundary="That metric is not in the verified evidence. I will not substitute another metric.")
    return dict(sections=sections,missing=missing,boundary="Separate populations are not additive or causal." if len(groups)>1 else "")

def text(plan):
    if not plan:return "The evidence could not be verified."
    lines=[]
    for s in plan["sections"]:
        lines.extend([s["title"],*s["lines"],s["coverage"]])
    if plan["missing"]:lines.append("Not available in the verified evidence: "+", ".join(plan["missing"])+".")
    lines.extend(plan.get("interpretation",[]))
    if plan["boundary"]:lines.append(plan["boundary"])
    return "\n\n".join(lines)


def chart_plan(groups,q):
    out=[]
    for g in groups:
        if not valid_group(g):return None
        for field in requested_metric(q) or PRIMARY.get(g["tool_key"],()):
            cs=numeric_facts(g,field)
            if not cs or len({(str(c.get("unit")),str(c.get("source_datasets"))) for c in cs})!=1:continue
            labels=[identity(c) for c in cs]
            if len(labels)!=len(set(labels)) or len(labels)>50:continue
            vals=[float(decimal(c["value"])) for c in cs]
            if any(not __import__("math").isfinite(v) for v in vals):continue
            out.append(dict(title=g["title"],metric=field.replace("_"," ")+(f" ({cs[0]['unit']})" if cs[0].get("unit") else ""),labels=labels,values=vals,scope=coverage(g),dependencies=[c["fact_id"] for c in cs]))
            break
    return out
