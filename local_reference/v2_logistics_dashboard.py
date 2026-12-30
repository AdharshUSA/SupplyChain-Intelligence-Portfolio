"""Reusable V2 dashboard component. No SQL, model calls, approval or writes."""
from pathlib import Path
import hashlib, importlib.util, json, sys, math
from uuid import uuid4
from decimal import Decimal, InvalidOperation
import pandas as pd
import altair as alt
import streamlit as st

FAMILIES={
    "observed_performance":("Observed logistics performance",5),
    "modeled_carrier_transit":("Modeled carrier transit",4),
    "optimization_disruption":("Optimization & disruption",13),
    "inventory_transport_feedback":("Inventory & transport feedback",8),
}
PAGES={v[0]:k for k,v in FAMILIES.items()}
GROUPS={"observed_performance":"observed","modeled_carrier_transit":"scenario","optimization_disruption":"case"}
SCOPE_COUNTS={"observed":2,"scenario":5,"case":54}
ROW_ONLY="mart_unresolved_inventory_review_queue"
BLOCKED="delivery_on_time_rate_pct"
CHARTS={
 "observed":("mart_observed_event_family","minutes","Observed elapsed time",
    ("mean_elapsed_minutes","median_elapsed_minutes","p95_elapsed_minutes")),
 "scenario":("mart_network_scenario_impact","days","Modeled transit time",
    ("unweighted_mean_eligible_scenario_mean_days","unweighted_mean_eligible_scenario_std_days","max_eligible_2_std_stress_days")),
 "case":("mart_transport_case_kpis","units","Modeled transportation units",
    ("allocated_transport_units","modeled_assigned_units","modeled_unserved_allocated_units")),
}
NOTES={
 "observed":"Pickup and delivery events are separate populations. Delivery on-time rate is unavailable.",
 "scenario":"Contract transit and inventory exposure are modeled scenario estimates, not actual carrier service.",
 "case":"Quantities and costs are modeled within one case; no actual dispatches, realized savings or totals across cases.",
}
RESULT_KEY="m19_v2_logistics_results"
READ_KEY="m19_v2_dataset_reads"
EXEC_KEY="m19_v2_executive_reads"

def require(ok,msg):
    if not bool(ok):raise ValueError(msg)
def load(p):return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def sha(p):
    with Path(p).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def checked(root,d):
    r=Path(d["relative_path"]);root=Path(root).resolve()
    require(not r.is_absolute() and not r.drive,"Absolute artifact descriptor")
    p=(root/r).resolve()
    require(p.is_relative_to(root) and p.is_file() and sha(p)==d["sha256"],"Protected input differs: "+str(r))
    return p
def adapter_module(p):
    spec=importlib.util.spec_from_file_location("m19_v2_governed_"+uuid4().hex,p)
    require(spec is not None and spec.loader is not None,"Approved adapter cannot load")
    m=importlib.util.module_from_spec(spec)
    # Adapter is the exact previously accepted module; do not import a Streamlit entry point.
    spec.loader.exec_module(m)
    return m

class LogisticsData:
    def __init__(self,root,configuration):
        self.root=Path(root).resolve()
        c=load(configuration)
        require(c["module"]==19 and c["cell"]==3 and c["local_only"] is True and
                c["operational_execution_allowed"] is False and c["automatic_approval"] is False,"Invalid preview policy")
        cfg=load(checked(self.root,c["original_dashboard_config"]))
        require(cfg["module"]==17 and cfg["cell"]==9 and cfg["cloud_queries_enabled"] is False and
                cfg["operational_execution_enabled"] is False and cfg["automatic_approval_allowed"] is False,"Dashboard policy")
        m=adapter_module(checked(self.root,c["original_dashboard_adapter"]))
        require(m.FAMILIES==FAMILIES and m.SCOPE_COUNTS==SCOPE_COUNTS and m.ROW_ONLY_DATASET==ROW_ONLY and m.BLOCKED==BLOCKED,"Dashboard contract mismatch")
        self.adapter=m.DashboardData(self.root,cfg)
        self.sources=self.adapter.sources
        self.contexts=self.adapter.contexts
        self.metrics=self.adapter.metrics
        self.views=self.adapter.views
        self.cases=self.adapter.cases
        self.row_only=self.adapter.row_only_datasets
        require(self.row_only=={ROW_ONLY},"Review queue contract")
    def names(self,family):
        require(family in FAMILIES,"Unknown dashboard family")
        return sorted(k for k,d in self.sources.items() if d["dashboard_family"]==family)
    def read(self,family,name,context,selected):
        require(name in self.names(family),"Dataset not approved for this page")
        require(context in self.contexts[name],"Choose an approved exact context")
        d=self.sources[name]; f,n,_=self.contexts[name][context]
        require(type(selected) is list and len(selected)==len(set(selected)),"Invalid KPI selection")
        if name in self.row_only:
            require(not selected,"Review queue has no numerical KPI contract")
            cols=list(d["approved_columns"])
        else:
            require(selected and set(selected)<=set(self.metrics[name].column_name) and BLOCKED not in selected,"Choose approved KPIs")
            cols=list(dict.fromkeys(d["grain_columns"]+d["required_context_filters"]+selected))
        frame,count=self.adapter.read(name,f,cols,limit=500)
        require(count==n and len(frame)==min(n,500) and list(frame.columns)==cols,"Result population/schema mismatch")
        return frame,count
    def executive(self,group,scope):
        require(group in SCOPE_COUNTS and isinstance(scope,str) and scope in set(self.views[group].scope_id),"Choose exactly one approved scope")
        frame=self.adapter.executive(group,scope)
        require(not frame.empty and frame.scope_id.eq(scope).all() and
                not frame.duplicated(["scope_id","kpi_id","source_dataset"]).any() and
                frame.metric_name.ne(BLOCKED).all(),"Executive scope/grain mismatch")
        pop="OBSERVED_EVENT" if group=="observed" else "MODELED_SCENARIO"
        require(frame.source_evidence_population.eq(pop).all(),"Mixed populations")
        return frame

def decimal_value(value):
    if isinstance(value,bool) or value is None:return None
    try:
        result=Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation,ValueError,TypeError):return None
def number(value,unit):
    d=decimal_value(value)
    if d is None:return "Unavailable"
    if unit=="percent":return f"{d:,.2f}%"
    if unit in ("days","minutes"):return f"{d:,.2f}"
    return f"{d:,.0f}" if d==d.to_integral_value() else f"{d:,.4f}".rstrip("0").rstrip(".")

def chart_frame(frame,group,scope):
    """Only the original approved single-source metric sets. Never aggregate."""
    require(group in CHARTS and isinstance(scope,str) and not frame.empty and frame.scope_id.eq(scope).all(),"Chart needs one exact scope")
    pop="OBSERVED_EVENT" if group=="observed" else "MODELED_SCENARIO"
    require(frame.source_evidence_population.eq(pop).all(),"Mixed chart evidence")
    source,unit,title,metrics=CHARTS[group]
    rows=frame[frame.source_dataset.eq(source)&frame.metric_name.isin(metrics)]
    require(rows.metric_name.is_unique and rows.display_label.is_unique and rows.unit.eq(unit).all(),"Ambiguous chart metric or unit")
    records=[]
    for metric in metrics:
        selected=rows[rows.metric_name.eq(metric)]
        if selected.empty:continue
        r=selected.iloc[0]
        value=decimal_value(r.kpi_value)
        if value is None or not math.isfinite(float(value)):continue
        records.append({"metric":metric,"label":str(r.display_label),"value":float(value)})
    return pd.DataFrame(records,columns=["metric","label","value"])

def executive_table(frame):
    require(frame.metric_name.ne(BLOCKED).all(),"Unavailable delivery KPI must not be fabricated")
    base=frame[["display_label","unit"]].copy()
    base.insert(1,"value",[number(v,u) for v,u in zip(frame.kpi_value,frame.unit)])
    base.columns=["KPI","Value","Unit"]
    return base

def draw_chart(frame,group,scope):
    rows=chart_frame(frame,group,scope)
    if rows.empty:
        st.caption("No eligible numeric chart values for this scope.")
        return
    _,unit,title,_=CHARTS[group]
    st.subheader(title)
    y=alt.Y("label:N",title=None,sort=rows.label.tolist())
    x=alt.X("value:Q",title=unit.capitalize(),scale=alt.Scale(zero=True))
    bars=alt.Chart(rows).mark_bar(color="#2563EB").encode(x=x,y=y,
           tooltip=[alt.Tooltip("label:N",title="KPI"),alt.Tooltip("value:Q",title=unit,format=",.2f")])
    st.altair_chart(bars.properties(height=max(150,65*len(rows))),use_container_width=True)

def render_v2_logistics(root,configuration,page):
    require(page in PAGES,"Unknown logistics page")
    family=PAGES[page]
    st.title(page)
    st.caption("Observed event data" if family=="observed_performance" else "Modeled planning results")
    try:data=LogisticsData(root,configuration)
    except Exception as exc:
        st.error("Dashboard integrity check failed. Revalidate the approved Module 17 dashboard inputs.")
        return
    for key,value in ((RESULT_KEY,{}),(READ_KEY,0),(EXEC_KEY,0)):
        if key not in st.session_state:st.session_state[key]=value
    group=GROUPS.get(family)
    mode=st.radio("View",["KPI overview","Dataset analysis"],horizontal=True,key="m19_v2_mode_"+family) if group else "Dataset analysis"
    if mode=="KPI overview":
        st.caption(NOTES[group])
        options=sorted(data.views[group].scope_id.unique().tolist())
        scope=st.selectbox("Scope",[None]+options,format_func=lambda v:"Choose a scope" if v is None else str(v),key="m19_v2_scope_"+group)
        if scope is None:
            st.caption("Choose one scope to display its KPI values.")
            return
        sig=("executive",group,scope)
        if st.button("Load KPIs",key="m19_v2_exec_"+group):
            st.session_state[RESULT_KEY].pop(family,None)
            try:
                frame=data.executive(group,scope)
                # Validate the chart contract before storing or rendering.
                chart_frame(frame,group,scope)
                st.session_state[RESULT_KEY][family]=(sig,frame,len(frame))
                st.session_state[EXEC_KEY]+=1
            except Exception:
                st.error("Unable to load the selected scope from the approved evidence.")
                return
        item=st.session_state[RESULT_KEY].get(family)
        if item is None or item[0]!=sig:return
        frame=item[1]
        if group=="case":
            meta=data.cases[data.cases.case_uid.eq(scope)].iloc[0]
            st.caption(" | ".join(str(meta[k]) for k in ["planning_case_id","optimization_model_variant","scenario_id","capacity_regime","objective_profile"] if k in meta))
        left,right=st.columns([1,1])
        with left:
            st.subheader("KPI detail")
            st.dataframe(executive_table(frame),hide_index=True,use_container_width=True)
        with right:draw_chart(frame,group,scope)
        return

    name=st.selectbox("Approved dataset",[None]+data.names(family),
           format_func=lambda v:"Choose a dataset" if v is None else v.removeprefix("mart_").replace("_"," ").title(),key="m19_v2_dataset_"+family)
    if name is None:return
    d=data.sources[name]; options=data.contexts[name]; kpis=data.metrics[name]
    st.caption(d["evidence_basis"])
    if not options:
        require(d["empty_result_allowed"] and d["source_row_count"]==0,"Unapproved empty population")
        st.info("No eligible source rows for this dataset.")
        return
    context=st.selectbox("Approved context",[None]+list(options),format_func=lambda v:"Choose an exact context" if v is None else options[v][2],key="m19_v2_context_"+name)
    if name in data.row_only:
        st.caption("Review queue: original rows only; no numerical KPI is defined.")
        selected=[]
    else:
        labels=kpis.set_index("column_name").display_label.to_dict()
        selected=st.multiselect("KPI columns",kpis.column_name.tolist(),format_func=labels.get,key="m19_v2_kpis_"+name)
    if context is None or (not selected and name not in data.row_only):return
    sig=("dataset",name,context,tuple(selected))
    if st.button("Load verified rows",key="m19_v2_read_"+name):
        st.session_state[RESULT_KEY].pop(family,None)
        try:
            frame,count=data.read(family,name,context,selected)
            st.session_state[RESULT_KEY][family]=(sig,frame,count)
            st.session_state[READ_KEY]+=1
        except Exception:
            st.error("Unable to load the selected approved source rows.")
            return
    item=st.session_state[RESULT_KEY].get(family)
    if item is None or item[0]!=sig:return
    _,frame,count=item
    st.caption(f"Showing {len(frame):,} of {count:,} matching source rows. No cross-context aggregation.")
    st.dataframe(frame,hide_index=True,use_container_width=True)
    if selected:
        st.subheader("KPI definitions")
        st.dataframe(kpis[kpis.column_name.isin(selected)][["display_label","unit","definition","denominator_or_scope","null_interpretation"]],hide_index=True,use_container_width=True)
