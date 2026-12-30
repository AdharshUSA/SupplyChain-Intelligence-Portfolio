"""Staged V1 planning dashboards. Local fixed snapshots only; no agent/LLM or writes."""
from pathlib import Path
from collections import Counter
from decimal import Decimal, InvalidOperation
from uuid import uuid4
import hashlib, importlib.util, json, sys, math
import pandas as pd
import streamlit as st
import altair as alt

PAGES = {
    "Demand forecasting": ("Demand Planning",None,"weekly_demand_plan"),
    "Inventory planning": ("Inventory Optimization",None,"stockout_risk_by_store"),
    "Long-term capacity planning": ("Capacity Planning","ltcp_","ltcp_expansion_strategy"),
    "Rough-cut capacity planning": ("Capacity Planning","rccp_","capacity_bottlenecks"),
    "Supplier risk & optimization": ("Supplier Risk",None,"highest_risk_suppliers"),
    "What-if simulation": ("What-If Simulation",None,"simulation_cost_analysis"),
}
# These exact columns come from Module 18 explicit verified field contracts
# and the supplemental stockout contract; no arbitrary automatic unit inference.
# Each chart uses one metric only. Compound identities remain separate.
CHARTS = {
    "weekly_demand_plan": (("forecast_week",),"projected_demand","Forecast week","Projected demand","line"),
    "demand_by_category": (("cat_id",),"projected_demand","Product category","Projected demand","bar"),
    "demand_by_store": (("store_id",),"projected_demand","Store","Projected demand","bar"),
    "stockout_risk_by_store": (("store_id","inventory_risk_category"),"projected_shortage_units","Store / risk category","Projected shortage units","bar"),
    "ltcp_expansion_strategy": (("scenario","expansion_strategy"),"annual_fulfillment_pct","Scenario / strategy","Modeled annual fulfillment (%)","bar"),
    "capacity_bottlenecks": (("resource_id",),"peak_utilization_pct","Resource","Modeled peak utilization (%)","bar"),
    "highest_risk_suppliers": (("supplier_id",),"supplier_risk_score","Supplier","Supplier risk score","bar"),
    "supplier_lead_time_analysis": (("supplier_id",),"supplier_lead_time_days","Supplier","Supplier lead time (days)","bar"),
    "simulation_cost_analysis": (("scenario_id",),"overall_fulfillment_pct","Stored scenario","Modeled fulfillment (%)","bar"),
}
TITLES={
    "weekly_demand_plan":"Weekly demand forecast","stockout_risk_by_store":"Projected stockout exposure by store and risk category",
    "ltcp_expansion_strategy":"Long-term expansion strategy","capacity_bottlenecks":"Ranked resource capacity bottlenecks",
    "highest_risk_suppliers":"Reported highest-risk suppliers","simulation_cost_analysis":"Modeled scenario costs and fulfillment",
    "safety_stock_analysis":"Safety stock planning","supplier_lead_time_analysis":"Supplier lead times",
}
SESSION_KEY="m19_v1_dashboard_results"
COUNT_KEY="m19_v1_dashboard_loads"

def require(ok,msg):
    if not ok: raise ValueError(msg)
def load(p): return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def sha(p):
    with Path(p).open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def checked(root,d):
    root=Path(root).resolve(); rel=Path(d["relative_path"])
    require(not rel.is_absolute() and not rel.drive,"Absolute descriptor")
    p=(root/rel).resolve()
    require(p.is_relative_to(root) and p.is_file() and sha(p)==d["sha256"],"Protected input differs: "+str(rel))
    return p
def module(p):
    spec=importlib.util.spec_from_file_location("m19_v1_adapter_"+uuid4().hex,p)
    require(spec is not None and spec.loader is not None,"Approved adapter cannot load")
    m=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=m
    spec.loader.exec_module(m)
    return m

def read_catalog(root,config):
    c=load(checked(root,config["catalog"]))
    tools=c["tools"]
    require(c["tool_count"]==len(tools)==len({x["tool_key"] for x in tools})==125,"Catalog coverage")
    items={t["query_id"]:t for t in tools if t["route"]=="legacy"}
    require(len(items)==70,"Expected 70 approved V1 local queries")
    for q,t in items.items():
        require(t["approved"] is True and t["local_read_only"] is True and t["cloud_execution_allowed"] is False and
                t["operational_execution_allowed"] is False and t["execution_audit_passed"] is True and
                t["context_policy"]=="FIXED_SNAPSHOT_ONLY" and not t["required_context_filters"] and t["source_datasets"],
                "Unapproved V1 query: "+q)
    return items

def page_queries(items):
    out={k:[] for k in PAGES}
    for q,t in items.items():
        d=t["domain"]
        if d=="Capacity Planning":
            name="Long-term capacity planning" if q.startswith("ltcp_") else "Rough-cut capacity planning"
            require(q.startswith(("ltcp_","rccp_")) or q=="capacity_bottlenecks","Unmapped capacity query: "+q)
        else:
            matches=[n for n,(dom,prefix,default) in PAGES.items() if dom==d]
            require(len(matches)==1,"Unmapped V1 domain: "+str(d))
            name=matches[0]
        out[name].append(q)
    for name,ids in out.items():
        default=PAGES[name][2]
        require(default in ids,"Missing default approved query: "+default)
        out[name]=[default]+sorted(set(ids)-{default})
    require(sum(len(x) for x in out.values())==70 and len({q for xs in out.values() for q in xs})==70,"Page mapping coverage")
    return out

def validate_result(item,raw,normalize):
    require(isinstance(raw,dict) and raw.get("query_id")==item["query_id"] and raw.get("domain")==item["domain"] and
            raw.get("backend")=="local_duckdb","Wrong query/domain/backend")
    require(set(raw.get("source_datasets",[]))==set(item["source_datasets"]),"Unapproved source")
    require(raw.get("cloud_queries_executed",0)==0 and raw.get("operational_action_executed",False) is False,"Unsafe execution envelope")
    rows=normalize(raw["records"])
    require(raw.get("record_count")==len(rows)<=1000,"Invalid row count")
    fields=item["field_names"]
    require(len(fields)==len(set(fields)) and all(set(r)==set(fields) for r in rows),"Audited field schema differs")
    return {"query_id":item["query_id"],"fields":fields,"rows":rows,"returned_rows":len(rows),"scope":item["scope"],"source_datasets":item["source_datasets"]}

class PlanningData:
    """One local query per explicit Load button click; original adapter is closed in finally."""
    def __init__(self,root,config_path):
        self.root=Path(root).resolve()
        self.v1=self.root.with_name("SupplyChain-Agentic-AI").resolve()
        cp=Path(config_path).resolve()
        require(cp.is_relative_to(self.root),"Config outside V2")
        self.conf=load(cp)
        require(self.conf["module"]==19 and self.conf["cell"]==2 and self.conf["local_only"] is True,"Configuration policy")
        baseline=load(checked(self.root,self.conf["cell1_report"]))
        require(baseline["validation_passed"] is True and baseline["ready_for_cell2"] is True,"Cell 1 not accepted")
        require(self.conf["catalog"]=={k:baseline["findings"]["assistant"]["catalog"][k] for k in ("relative_path","sha256")},"Catalog differs from Cell 1")
        manifest_desc={k:baseline["findings"]["assistant"]["runtime_manifest"][k] for k in ("relative_path","sha256")}
        manifest=load(checked(self.root,manifest_desc))
        require(manifest["module"]==18 and manifest["cell"]==8 and manifest["local_only"] is True and
                manifest["automatic_approval"] is False and manifest["operational_execution_allowed"] is False and
                self.conf["adapter_config"]==manifest["artifacts"]["config"] and
                self.conf["catalog"]==manifest["artifacts"]["catalog"],"Runtime manifest differs from accepted Cell 1")
        self.items=read_catalog(self.root,self.conf)
        self.pages=page_queries(self.items)
    def read(self,page,q):
        require(page in self.pages and q in self.pages[page],"Unknown or out-of-page approved query")
        item=self.items[q]
        cfgp=checked(self.root,self.conf["adapter_config"])
        cfg=load(cfgp)
        require(cfg["module"]==17 and cfg["cell"]==10 and cfg["local_only"] is True and cfg["automatic_approval"] is False,"Original adapter policy")
        # Same protected inputs and source identities as the accepted service.
        for version,entries in cfg["frozen_inputs"].items():
            require(version in {"V1","V2"},"Unknown frozen project")
            for rel,h in entries.items():checked(self.v1 if version=="V1" else self.root,{"relative_path":rel,"sha256":h})
        ad=checked(self.root,self.conf["legacy_adapter"])
        require(ad==cfgp.parent/"legacy_relevance.py" and sha(ad)==cfg["legacy_relevance_sha256"],"Adapter identity mismatch")
        path_before=list(sys.path); before=sys.dont_write_bytecode
        obj=None
        try:
            sys.dont_write_bytecode=True
            m=module(ad)
            obj=m.ApprovedLegacyAdapter(self.v1,cfg["v1_adapter_sources"])
            require(set(obj.catalog)==set(self.items),"Runtime and audited catalog differ")
            a=obj.get_capabilities()
            require(a["data_backend"]=="local_duckdb" and a["cloud_queries_allowed"] is False and
                    a["arbitrary_sql_allowed"] is False and a["operational_execution_allowed"] is False,"Runtime safety mismatch")
            local=obj.catalog[q]
            require(local["domain"]==item["domain"] and set(local["datasets"])==set(item["source_datasets"]),"Runtime tool differs")
            result=obj.engine.execute(q,expected_domain=item["domain"])
            return validate_result(item,result,m.normalize_records)
        finally:
            try:
                if obj is not None:obj.close()
            finally:
                sys.path[:]=path_before;sys.dont_write_bytecode=before

def decimal_value(value):
    if value is None or isinstance(value,bool):return None
    if not isinstance(value,(int,float,str,Decimal)):return None
    try:
        d=Decimal(str(value))
        if not d.is_finite() or not math.isfinite(float(d)) or (d != 0 and float(d)==0):return None
        return d
    except (InvalidOperation,ValueError,TypeError,OverflowError):return None

def chart_data(result):
    spec=CHARTS.get(result["query_id"])
    if spec is None:return None,"No independently mapped visual metric for this view; use the verified table."
    ids,metric,label,axis,kind=spec
    if not set(ids+(metric,))<=set(result["fields"]):
        return None,"Chart fields are unavailable; the approved rows remain in the table."
    rows=result["rows"]; ordered=[];seen=set();missing=0
    for i,row in enumerate(rows):
        identity=tuple(row[k] for k in ids)
        if any(v is None or isinstance(v,bool) for v in identity):
            return None,"Chart row identities are incomplete; see table."
        label_value=" / ".join(str(v) for v in identity)
        # Reject repeated labels, never merge records or silently aggregate.
        if label_value in seen:return None,"Chart identities are not unique; the full rows are shown instead."
        seen.add(label_value)
        val=decimal_value(row[metric])
        if val is None:
            if row[metric] is not None:return None,"Chart contains a non-numeric metric; see table."
            missing+=1;continue
        if kind=="line":
            week=decimal_value(identity[0])
            if week is None or week!=week.to_integral_value():return None,"Forecast week is not an integer period; see table."
        else:week=None
        ordered.append((label_value,val,week,i))
    if not ordered:return None,"No valid chart values were returned."
    if kind=="line":
        ordered.sort(key=lambda x:x[2])
        weeks=[x[2] for x in ordered]
        if len(weeks)!=len(set(weeks)) or missing or any(b-a!=1 for a,b in zip(weeks,weeks[1:])):
            return None,"Forecast periods are missing or nonconsecutive; the table preserves the gap."
        if len(ordered)<2:return None,"Not enough forecast periods for a line chart."
    else:
        ordered.sort(key=lambda x:(-x[1],x[3]))
    selected=ordered
    if kind=="bar" and len(ordered)>15:
        cutoff=ordered[14][1]; selected=[x for x in ordered if x[1]>=cutoff]
        if len(selected)>50:return None,"Too many tied chart records; use the complete table."
    frame=pd.DataFrame([{"entity":a,"value":float(b),"exact":format(b,"f"),"order":i} for i,(a,b,w,j) in enumerate(selected)])
    return {"frame":frame,"kind":kind,"label":label,"axis":axis,"chart_rows":len(frame),"valid_rows":len(ordered),"missing_rows":missing},None

def draw_chart(info):
    f=info["frame"]
    tips=[alt.Tooltip("entity:N",title=info["label"]),alt.Tooltip("exact:N",title=info["axis"])]
    if info["kind"]=="line":
        chart=alt.Chart(f).mark_line(point=True,color="#2563EB").encode(
            x=alt.X("entity:O",title=info["label"],sort=f.entity.tolist()),y=alt.Y("value:Q",title=info["axis"]),tooltip=tips)
    else:
        chart=alt.Chart(f).mark_bar(color="#2563EB").encode(
            x=alt.X("value:Q",title=info["axis"]),y=alt.Y("entity:N",title=info["label"],sort=f.entity.tolist()),tooltip=tips)
    chart=chart.properties(height=max(200,min(480,26*len(f)+35)))
    st.altair_chart(chart,use_container_width=True)

def title(q):return TITLES.get(q,q.replace("_"," ").capitalize())
def render_v1_planning(root,config_path,page):
    st.title(page)
    st.caption("V1 fixed planning snapshot • Forecasts and modeled outcomes are not current operational actuals.")
    try:data=PlanningData(root,config_path)
    except Exception:
        st.error("Planning dashboard validation failed. Re-run the approved integration assessment.")
        return
    if page not in data.pages:
        st.error("Unknown planning page.");return
    q=st.selectbox("Analysis",data.pages[page],format_func=title,key="m19_query_"+page)
    st.caption(data.items[q]["scope"])
    key=(page,q)
    if SESSION_KEY not in st.session_state:st.session_state[SESSION_KEY]={}
    if COUNT_KEY not in st.session_state:st.session_state[COUNT_KEY]=0
    if st.button("Load planning data",key="m19_load_"+page):
        st.session_state[SESSION_KEY].pop(key,None)
        try:
            with st.spinner("Reading approved planning snapshot…"):
                res=data.read(page,q)
            st.session_state[SESSION_KEY][key]=res
            st.session_state[COUNT_KEY]+=1
        except Exception:
            st.error("The approved planning result could not be validated. No figures are displayed.")
            return
    res=st.session_state[SESSION_KEY].get(key)
    if res is None:return
    if not res["rows"]:
        st.info("No rows returned. This does not mean the metric is zero.");return
    info,note=chart_data(res)
    if info:
        draw_chart(info)
        st.caption(f"Chart: {info['chart_rows']} of {res['returned_rows']} returned records. Missing metric values: {info['missing_rows']}.")
    else:st.caption(note)
    st.dataframe(pd.DataFrame(res["rows"],columns=res["fields"]).rename(columns={x:x.replace("_"," ").capitalize() for x in res["fields"]}),
                 hide_index=True,use_container_width=True)
    st.caption(f"{res['returned_rows']} returned record(s). This is the approved query result, not necessarily the entire network or dataset.")
