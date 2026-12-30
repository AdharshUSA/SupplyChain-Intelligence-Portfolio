"""Bounded read-only portfolio analytics over the exported aggregate snapshot.
This is not the local Ollama/LangGraph assistant and makes no model or cloud calls.
"""
from decimal import Decimal, InvalidOperation
import json, hashlib, re
from pathlib import Path

PLANNING = ["Demand forecasting","Inventory planning","Long-term capacity planning",
            "Rough-cut capacity planning","Supplier risk & optimization","What-if simulation"]
LOGISTICS = ["Observed logistics performance","Modeled carrier transit","Optimization & disruption"]
PAGES = ["Executive overview", *PLANNING, *LOGISTICS, "Inventory & transport feedback", "AI assistant"]
SCENARIOS = ("BASELINE","MEAN_DELAY_20","VARIABILITY_50","COMBINED_STRESS","SEVERE_STRESS")

def require(ok,msg):
    if not ok: raise ValueError(msg)

def value(x):
    if x is None: return None
    require(isinstance(x,str),"Unexpected metric type")
    try: d=Decimal(x)
    except InvalidOperation: raise ValueError("Non-numeric metric") from None
    require(d.is_finite(),"Non-finite metric")
    return d

def fmt(x, unit=""):
    if x is None: return "Unavailable"
    d=value(x)
    shown=format(d,",.0f") if d==d.to_integral_value() else format(d,",.2f")
    if d!=0 and Decimal(shown.replace(",",""))==0: shown=format(d,"f")
    return shown+("%" if unit in {"percent","%"} or unit.endswith("(%)") else (" "+unit if unit else ""))

def load_snapshot(base):
    p=Path(base)/"data"/"dashboard_snapshot.json"
    manifest=json.loads((Path(base)/"data"/"snapshot_manifest.json").read_text(encoding="utf-8"))
    require(hashlib.sha256(p.read_bytes()).hexdigest()==manifest["sha256"],"Snapshot bytes changed")
    return validate(json.loads(p.read_text(encoding="utf-8")))

def validate(s):
    require(s["schema_version"]==1 and s["mode"]=="approved_aggregate_snapshot","Unsupported snapshot")
    require(len(s["planning"])==9 and len(s["logistics"])==61 and len(s["inventory_feedback"])==5,"Unexpected view coverage")
    require(set(v["page"] for v in s["planning"])==set(PLANNING),"Incomplete planning pages")
    require(len({v["query"] for v in s["planning"]})==9,"Duplicate planning query")
    for v in s["planning"]:
        require(v["population"]=="MODELED_PLANNING_SNAPSHOT" and v["page"] in PLANNING,"Planning population mismatch")
        require(v["returned_rows"]==len(v["records"])<=1000,"Planning population incomplete")
        for r in v["records"]: value(r["value"])
    require(set(v["page"] for v in s["logistics"])==set(LOGISTICS),"Incomplete logistics pages")
    require(len({(v["group"],v["scope"]) for v in s["logistics"]})==61,"Duplicate logistics scope")
    for group,n,page in zip(("observed","scenario","case"),(2,5,54),LOGISTICS):
        views=[v for v in s["logistics"] if v["group"]==group]
        require(len(views)==n and all(v["page"]==page for v in views),"Logistics scope mismatch")
        if group=="observed": require({v["scope"] for v in views}=={"pickup","delivery"},"Event family mismatch")
        if group=="scenario": require({v["scope"] for v in views}==set(SCENARIOS),"Modeled scenario mismatch")
        for v in views:
            require(v["population"]==("OBSERVED_EVENT" if group=="observed" else "MODELED_SCENARIO"),"Mixed logistics populations")
            for r in v["records"]:
                require(r["metric"]!="delivery_on_time_rate_pct","Unavailable metric exposed")
                value(r["value"])
    for v in s["inventory_feedback"]:
        require(v["population"]=="MODELED_SCENARIO" and v["total_records"]>=len(v["records"]),"Feedback population invalid")
        for r in v["records"]:
            require(set(r["values"])==set(v["metrics"]),"Feedback metrics changed")
            for x in r["values"].values(): value(x)
    return s

def scope_text(v):
    return " · ".join(f"{k.replace('_',' ').title()}: {x}" for k,x in v["context"].items()) or "Approved aggregate scope"

def views(s):
    out={}
    for v in s["planning"]: out["p:"+v["query"]]=v
    for v in s["logistics"]: out["l:"+v["group"]+":"+v["scope"]]=v
    for i,v in enumerate(s["inventory_feedback"]): out[f"f:{i}"]=v
    return out

def state():
    return {"history": [], "latest": [], "pending": None, "workflow": None, "entity_index": None}

def result(text,refs=(),display="none",metrics=()):
    return {"text":text,"refs":list(refs),"display":display,"metrics":list(metrics)}

def norm(q):
    return " ".join(re.findall(r"[a-z0-9]+",q.lower()))

def has(n,pat):return re.search(pat,n) is not None

def sorted_records(v):
    valid=[r for r in v["records"] if r["value"] is not None]
    return sorted(valid,key=lambda x: value(x["value"]),reverse=True)

def summary(v):
    if "query" in v:
        rows=sorted_records(v)
        if not rows: return v["title"]+": No numeric records available."
        if v["kind"]=="line":
            periods=v["records"]
            if v.get("chart_eligible") and v["query"]=="weekly_demand_plan" and all("forecast_week" in x["dimensions"] for x in periods):
                periods=sorted(periods,key=lambda x:Decimal(str(x["dimensions"].get("forecast_week",x["label"]))))
            first,last=periods[0],periods[-1]
            return f"{v['title']}: {len(v['records'])} returned records. The first and last shown periods report {fmt(first['value'])} and {fmt(last['value'])}."
        top=rows[0]
        ties=[r for r in rows if value(r["value"])==value(top["value"])]
        labels=", ".join(r["label"] for r in ties[:3])
        if len(ties)>3: labels+=f" and {len(ties)-3} other tied records"
        phrase=f"{v['title']}: {labels} {'have' if len(ties)>1 else 'has'} the highest shown value, {fmt(top['value'], '%' if v['axis'].endswith('(%)') else '')}."
        if v["query"]=="capacity_bottlenecks" and value(top["value"])>100:
            phrase+=f" This is {fmt(str(value(top['value'])-Decimal(100)))} percentage points above 100% modeled capacity."
        return phrase+f" Scope: {v['returned_rows']} returned aggregate records, not necessarily the full population."
    if "group" in v:
        wanted=v["chart_metrics"]
        rows=[r for r in v["records"] if r["metric"] in wanted and r["value"] is not None]
        if not rows: rows=[r for r in v["records"] if r["value"] is not None][:2]
        facts="; ".join(f"{r['label']}: {fmt(r['value'],r['unit'])}" for r in rows[:3])
        pop="Observed event aggregate" if v["group"]=="observed" else "Modeled scenario/case aggregate"
        return f"{pop} — {v['scope']}. "+(facts+"." if facts else "No available numeric metrics in this view.")
    return f"Inventory and transport feedback — {scope_text(v)}: {len(v['records'])} of {v['total_records']} aggregate records shown. Exposure and coverage are modeled, not actual stockouts."

def remember(st, ids):
    st["latest"]=list(ids);st["entity_index"]=None
    for ref in ids:
        if ref in st["history"]:st["history"].remove(ref)
        st["history"].append(ref)
    st["history"]=st["history"][-30:]

def domain_refs(n):
    refs=[]
    if has(n,r"\bdemand\b|\bforecast"):refs.append("p:demand_by_category" if "category" in n else "p:demand_by_store" if "store" in n else "p:weekly_demand_plan")
    if has(n,r"\binventory\b|\bstockouts?\b|\bshortage\b|\breplenish"):refs.append("p:stockout_risk_by_store")
    if has(n,r"\bcapacity\b|\bbottleneck|\butilization\b|\bresource\b|\bltcp\b|\brccp\b"):
        refs.append("p:ltcp_expansion_strategy" if has(n,r"long term|ltcp|expansion|growth") else "p:capacity_bottlenecks")
    if has(n,r"\bsuppliers?\b|\bsourcing\b|\bvendor"):refs.append("p:supplier_lead_time_analysis" if "lead time" in n else "p:highest_risk_suppliers")
    if has(n,r"\bwhat if\b|\bsimulation\b"):refs.append("p:simulation_cost_analysis")
    return list(dict.fromkeys(refs))

def scenario_matches(n):
    aliases={"BASELINE":"baseline","MEAN_DELAY_20":"mean delay 20","VARIABILITY_50":"variability 50",
             "COMBINED_STRESS":"combined stress","SEVERE_STRESS":"severe stress"}
    return [s for s,a in aliases.items() if has(n,r"\b"+a+r"\b")]

def topic_history(n,st,all_views):
    if "capacity" in n: suffixes={"capacity_bottlenecks","ltcp_expansion_strategy"}
    elif "inventory" in n: suffixes={"stockout_risk_by_store"}
    elif "supplier" in n: suffixes={"highest_risk_suppliers","supplier_lead_time_analysis"}
    elif "demand" in n or "forecast" in n: suffixes={"weekly_demand_plan","demand_by_category","demand_by_store"}
    else:return list(st["latest"])
    return [k for k in st["history"] if all_views[k].get("query") in suffixes]

def advice(vs,n,st):
    # Suggestions are human review, not actual approvals or changes.
    if not vs:return "Analyze an approved snapshot view first so review suggestions are grounded."
    if has(n,r"\b(?:who|owner|responsible)\b"):
        owners={"capacity_bottlenecks":"Capacity planning and outbound operations","ltcp_expansion_strategy":"Strategic capacity planning",
                "stockout_risk_by_store":"Inventory planning","highest_risk_suppliers":"Procurement and supplier management",
                "supplier_lead_time_analysis":"Procurement","weekly_demand_plan":"Demand planning"}
        roles=list(dict.fromkeys(owners.get(v.get("query"),"Logistics/planning review team") for v in vs))
        return "Suggested review owners: "+ "; ".join(roles)+". These are roles, not assigned tasks."
    if has(n,r"\b(?:check|validate|verify)\b"):
        return "Before deciding, confirm the data scope, time horizon, current resource calendars, feasible alternatives and service/cost tradeoffs. The stored snapshot is not a live execution plan."
    if "benefit" in n:
        return "Potential benefits include fewer planning exceptions and improved resource allocation. Quantified benefits require a validated scenario and comparable baseline; this snapshot does not establish realized savings."
    capacity=[v for v in vs if v.get("query")=="capacity_bottlenecks"]
    if capacity:
        rows=[r for r in sorted_records(capacity[0]) if value(r["value"])>100]
        if rows:
            if st["entity_index"] is not None:
                ranked=sorted_records(capacity[0]);i=st["entity_index"]
                if i<len(ranked) and value(ranked[i]["value"])>100: rows=[ranked[i]]
            top=rows[0];name=top["label"]
            if "why" in n: return f"{name} is above 100% modeled peak load ({fmt(top['value'],'%')}). Review whether the schedule is feasible; the number does not prove actual service failures."
            if "priorit" in n: return "Review modeled overloaded resources in descending peak utilization: "+", ".join(f"{r['label']} ({fmt(r['value'],'%')})" for r in rows[:3])+". This is a utilization ordering, not financial impact ranking."
            return f"Start by reviewing {name}'s modeled load ({fmt(top['value'],'%')}). Compare feasible rescheduling, alternate resources and overtime with the capacity planning team. No change is executed."
    if any(v.get("query")=="stockout_risk_by_store" for v in vs):return "Review the largest shown modeled shortages, check replenishment timing and validate buffers against demand and lead-time assumptions. Do not infer actual lost sales or change inventory policies."
    if any(v.get("query")=="highest_risk_suppliers" for v in vs):return "Review the highest shown supplier risk scores, confirm their reliability drivers and assess alternative sourcing feasibility before making a procurement decision."
    return "Review the verified metric scope and compare feasible alternatives under matching assumptions. Quantified business impact is not established by these independent snapshots."

def answer(question,s,st):
    vv=views(s)
    q=question.strip(); n=norm(q)
    if not q or len(q)>1000:return result("Please enter a shorter business question.")
    if has(n,r"\b(?:dispatch|approve|delete|modify|update|execute|place|send|cancel)\b.*\b(?:shipments?|purchase orders?|database|inventory polic(?:y|ies)|recommendations?|orders?)\b"):
        return result("This is a read-only demonstration. No approval, dispatch, database write or operational change is available.")
    if n in {"hi","hello","hey","good morning","good afternoon","thanks","thank you"}:
        return result("Hello! Explore the exported demand, inventory, capacity, supplier and logistics aggregates. Try asking for capacity bottlenecks or comparing elapsed times.")
    if has(n,r"\b(?:what can you|capabilities)\b"):
        return result("I can analyze the included snapshots, show charts, recall earlier views and suggest review actions. This public demo uses bounded deterministic analytics, not Ollama inference.")
    if has(n,r"\b(?:what is|define|explain)\b") and "safety stock" in n and not has(n,r"\bour\b|how much|current"):
        return result("Safety stock is extra inventory held to absorb uncertainty in demand or replenishment lead time. This is a general explanation, not an analysis of company data.")
    if "delivery" in n and has(n,r"on time|scheduled window|sla") and "pickup" not in n:
        return result("Delivery on-time performance is not established by this evidence. Observed delivery elapsed time is available instead.")
    if "safety stock" in n and has(n,r"our|how much|current|need"):return result("The hosted snapshot does not include verified safety-stock quantities. Use the full local assistant for that analysis.")
    if has(n,r"\bcancel workflow\b"):
        st["workflow"]=None; return result("The pending read-only review was cancelled.")
    if has(n,r"\b(?:show|display) workflow plan\b"):
        return result("No pending review." if not st["workflow"] else "Pending read-only review: "+ "; ".join(vv[k].get("title",vv[k]["page"]) for k in st["workflow"])+". Ask Run workflow to confirm.")
    if has(n,r"\brun workflow\b"):
        ids=st["workflow"]
        if not ids:return result("No review is awaiting confirmation. Ask Plan a review of demand, inventory and capacity first.")
        st["workflow"]=None;remember(st,ids)
        return result("Review completed using independent aggregate views. "+" ".join(summary(vv[k]) for k in ids),ids,"table")
    if has(n,r"\b(?:plan|create|build)\b.*\b(?:review|workflow)\b"):
        ids=domain_refs(n)
        if not ids:return result("Choose demand, inventory, capacity or supplier risk for the portfolio review.")
        st["workflow"]=ids
        return result("Proposed read-only review: "+ "; ".join(vv[k]["title"] for k in ids)+". No analysis has run. Ask Run workflow to confirm, or Cancel workflow.")
    if has(n,r"\b(?:summarize|summarise|recap)\b"):
        ids=topic_history(n,st,vv)
        if not ids:return result("There is no earlier result for that topic in this conversation. Ask to analyze it first.")
        st["latest"]=ids;st["entity_index"]=None
        return result("Earlier findings: "+" ".join(summary(vv[k]) for k in ids),ids)
    if has(n,r"\b(?:second|third|first|fourth|fifth)\b.*\b(?:resource|supplier|record)\b") and st["latest"]:
        idx=next((i for i,w in enumerate(("first","second","third","fourth","fifth")) if w in n.split()),0)
        key=st["latest"][-1];v=vv[key]
        if "query" in v and v["kind"]=="bar":
            rows=sorted_records(v)
            if idx<len(rows):
                st["entity_index"]=idx;r=rows[idx]
                return result(f"{r['label']} is shown at {fmt(r['value'],'%' if v['axis'].endswith('(%)') else '')} in the {v['title'].lower()} view.",[key])
        return result("That ranked record is not established in the current result.")
    if has(n,r"\b(?:recommend|recommendations?|prioritize|prioritise|priorities|responsible|owner|benefits?|what should we check|why is that|why are these)\b|\bwhat actions\b"):
        ids=topic_history(n,st,vv) if domain_refs(n) else st["latest"]
        return result(advice([vv[k] for k in ids],n,st),ids)
    chart=has(n,r"\b(?:chart|plot|graph|visualize|visualise)\b")
    table=has(n,r"\b(?:table|details|show all)\b")
    if (chart or table) and has(n,r"\b(?:that|it|previous|these|those)\b"):
        if not st["latest"]:return result("Analyze a view first.")
        return result("Here is the earlier verified snapshot.",st["latest"],"chart" if chart else "table")
    # Handle explicit scope replies to the most recent unresolved query.
    scenarios=scenario_matches(n)
    observed=any(x in n.split() for x in ("pickup","pickups","delivery","deliveries"))
    if st["pending"]=="scenario" and scenarios: st["pending"]=None
    if st["pending"]=="observed" and observed: st["pending"]=None
    refs=domain_refs(n)
    transit=has(n,r"\b(?:transit|transportation|carrier|logistics)\b")
    if observed:
        families=[]
        if has(n,r"\bpickups?\b"):families.append("pickup")
        if has(n,r"\bdeliver(?:y|ies)\b"):families.append("delivery")
        ids=["l:observed:"+a for a in families]
        metrics=[]
        if has(n,r"within|scheduled window|late|delay"):
            if families != ["pickup"]:return result("Pickup schedule-window evidence and delivery elapsed time are separate. Delivery on-time rate is unavailable.")
            records=vv[ids[0]]["records"]
            matches=[r for r in records if ("within_window" in r["metric"] and "pct" in r["metric"]) or "evaluable_window_count" in r["metric"]]
            if not matches:return result("The hosted snapshot does not establish a pickup schedule-window percentage.")
            metrics=[r["metric"] for r in matches]
        elif "median" in n: metrics=["median_elapsed_minutes"]
        elif "p95" in n or "95th" in n: metrics=["p95_elapsed_minutes"]
        elif "average" in n or "mean" in n or len(ids)>1:metrics=["mean_elapsed_minutes"]
        if metrics:
            lines=[]
            for k in ids:
                rr=[r for r in vv[k]["records"] if r["metric"] in metrics]
                lines.append(vv[k]["scope"].title()+": "+("; ".join(f"{r['label']} {fmt(r['value'],r['unit'])}" for r in rr) if rr else "Requested metric unavailable"))
            text=". ".join(lines)+". Observed event populations remain separate; elapsed time is not an SLA failure."
            remember(st,ids)
            return result(text,ids,"chart" if chart else "table" if table else "none",metrics)
        refs+=ids
    elif has(n,r"\belapsed\b|\bobserved logistics\b") and not scenarios:
        st["pending"]="observed";return result("Which observed event family should I use: pickup or delivery?")
    if scenarios and (transit or not refs or "inventory" in n):
        refs += ["l:scenario:"+a for a in scenarios]
        if "inventory" in n:
            refs+=[k for k,v in vv.items() if k.startswith("f:") and any(a in v["context"].values() for a in scenarios)]
    elif transit and not observed and not refs:
        st["pending"]="scenario";return result("Choose an approved modeled scenario (baseline, mean delay 20, variability 50, combined stress, severe stress), or ask about observed pickup/delivery elapsed time.")
    refs=list(dict.fromkeys(k for k in refs if k in vv))
    if not refs:
        return result("I can query the portfolio snapshots for demand, inventory shortages, capacity, supplier risk, logistics elapsed time and modeled scenarios. Ask a specific question or use the example prompts.")
    remember(st,refs)
    txt=" ".join(summary(vv[k]) for k in refs)
    if len(refs)>1:txt+=" These are separate evidence views; the demo does not establish a joined causal or fulfillment conclusion."
    return result(txt,refs,"chart" if chart else "table" if table or has(n,r"highest|rank|which|compare") else "none")
