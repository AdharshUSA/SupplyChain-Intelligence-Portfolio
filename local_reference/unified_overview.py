"""Executive presentation only: two independent, explicitly loaded evidence views."""
import pandas as pd
import streamlit as st
from decimal import Decimal, InvalidOperation

PLANNING_FOCUS={
 "Demand outlook":("Demand forecasting","weekly_demand_plan"),
 "Projected stockout exposure":("Inventory planning","stockout_risk_by_store"),
 "Resource capacity":("Rough-cut capacity planning","capacity_bottlenecks"),
 "Supplier risk":("Supplier risk & optimization","highest_risk_suppliers"),
}
LOGISTICS_FOCUS={"Observed events":"observed","Modeled transit":"scenario","Modeled optimization":"case"}
LOGISTICS_HEADLINE={
 "observed":("mean_elapsed_minutes","Mean elapsed time"),
 "scenario":("unweighted_mean_eligible_scenario_mean_days","Mean modeled transit time"),
 "case":("modeled_assigned_units","Modeled assigned units"),
}
OV_PLAN="m19_overview_plan_result"
OV_LOG="m19_overview_log_result"
OV_PLAN_READS="m19_overview_plan_reads"
OV_LOG_READS="m19_overview_log_reads"

def require(ok,message):
    if not bool(ok):raise ValueError(message)
def match_result(stored,signature):
    return stored["result"] if stored and stored["signature"]==signature else None
def focus_contract(planning):
    require(all(page in planning.PAGES and planning.PAGES[page][2]==q and q in planning.CHARTS
                for page,q in PLANNING_FOCUS.values()),"Planning focus contract differs from validated dashboard")
def fmt(exact,axis):
    try:
        d=Decimal(str(exact))
        if not d.is_finite():return "Unavailable"
        suffix="%" if axis.endswith("(%)") else ""
        if d==d.to_integral_value():return f"{d:,.0f}"+suffix
        v=f"{d:,.2f}"
        if d!=0 and Decimal(v.replace(",",""))==0:
            v=format(d,"f")
        return v+suffix
    except (InvalidOperation,ValueError,TypeError):return "Unavailable"

def planning_headline(res,info):
    """Use only chart-eligible returned rows, never network-wide totals."""
    if info is None or info["frame"].empty:return None
    f=info["frame"];axis=info["axis"]
    row=f.iloc[-1] if info["kind"]=="line" else f.iloc[0]
    if info["kind"]=="line":
        label="Last returned forecast week · "+str(row.entity)
    else:
        label="Highest among charted returned records"
    note=axis+" · "+str(row.entity)
    if info["kind"]!="line":
        ties=sum(Decimal(str(x))==Decimal(str(row.exact)) for x in f.exact)
        if ties>1:note+=" · "+str(ties)+" shown records tied"
    return {"label":label,"value":fmt(row.exact,axis),"note":note}

def logistics_headline(logistics,frame,group,scope):
    # chart_frame verifies population, exact scope, single-source unit and identity.
    cf=logistics.chart_frame(frame,group,scope)
    metric,label=LOGISTICS_HEADLINE[group]
    source,unit,_,_=logistics.CHARTS[group]
    rows=frame[frame.source_dataset.eq(source)&frame.metric_name.eq(metric)&frame.unit.eq(unit)]
    if metric not in set(cf.metric) or len(rows)!=1:return None
    value=rows.iloc[0].kpi_value
    return {"label":label,"value":logistics.number(value,unit),"unit":unit}

def render_overview(root,plan_config,log_config,planning,logistics):
    focus_contract(planning)
    st.title("Executive overview")
    st.caption("Planning outlook and logistics performance. Each panel uses its own evidence population and scope.")
    for k,v in ((OV_PLAN,None),(OV_LOG,None),(OV_PLAN_READS,0),(OV_LOG_READS,0)):
        if k not in st.session_state:st.session_state[k]=v
    left,right=st.columns(2,gap="large")
    with left:
        st.header("Planning outlook")
        st.caption("Fixed planning snapshot · projections and modeled results, not operational actuals.")
        focus=st.selectbox("Planning focus",[None]+list(PLANNING_FOCUS),format_func=lambda x:"Choose a planning focus" if x is None else x,key="m19_overview_focus")
        if focus is not None:
            page,q=PLANNING_FOCUS[focus]
            sig=("planning",focus,page,q)
            if st.button("Load planning outlook",key="m19_overview_plan_load",type="primary"):
                st.session_state[OV_PLAN]=None
                try:
                    data=planning.PlanningData(root,plan_config)
                    res=data.read(page,q)
                    require(res["query_id"]==q,"Unexpected planning response")
                    st.session_state[OV_PLAN]={"signature":sig,"result":res}
                    st.session_state[OV_PLAN_READS]+=1
                except Exception:
                    st.error("Unable to verify the selected planning outlook.")
            res=match_result(st.session_state[OV_PLAN],sig)
            if res is not None:
                info,note=planning.chart_data(res)
                h=planning_headline(res,info)
                if h:
                    st.metric(h["label"],h["value"])
                    st.caption(h["note"])
                    planning.draw_chart(info)
                    st.caption(f"Chart: {info['chart_rows']} of {res['returned_rows']} returned records; {info['missing_rows']} missing metric values.")
                else:st.caption(note or "No eligible chart values.")
                if res["rows"]:
                    st.dataframe(pd.DataFrame(res["rows"],columns=res["fields"]).rename(columns=lambda c:c.replace("_"," ").capitalize()),hide_index=True,use_container_width=True)
                    st.caption(res["scope"])
                else:st.info("No rows returned; the metric is not established as zero.")
    with right:
        st.header("Logistics performance")
        label=st.selectbox("Evidence view",[None]+list(LOGISTICS_FOCUS),format_func=lambda x:"Choose an evidence view" if x is None else x,key="m19_overview_log_group")
        if label is not None:
            group=LOGISTICS_FOCUS[label]
            st.caption(logistics.NOTES[group])
            try:data=logistics.LogisticsData(root,log_config)
            except Exception:
                st.error("Unable to verify approved logistics evidence.");return
            options=sorted(data.views[group].scope_id.unique().tolist())
            scope=st.selectbox("Scope",[None]+options,format_func=lambda x:"Choose one scope" if x is None else str(x),key="m19_overview_scope_"+group)
            if scope is not None:
                sig=("logistics",group,scope)
                if st.button("Load logistics KPIs",key="m19_overview_log_load",type="primary"):
                    st.session_state[OV_LOG]=None
                    try:
                        frame=data.executive(group,scope)
                        logistics.chart_frame(frame,group,scope)
                        st.session_state[OV_LOG]={"signature":sig,"result":frame}
                        st.session_state[OV_LOG_READS]+=1
                    except Exception:
                        st.error("Unable to verify the selected logistics scope.")
                frame=match_result(st.session_state[OV_LOG],sig)
                if frame is not None:
                    h=logistics_headline(logistics,frame,group,scope)
                    if h:st.metric(h["label"],h["value"]+" "+h["unit"])
                    if group=="case":
                        meta=data.cases[data.cases.case_uid.eq(scope)].iloc[0]
                        st.caption(" | ".join(str(meta[k]) for k in ["planning_case_id","optimization_model_variant","scenario_id","capacity_regime","objective_profile"] if k in meta))
                    logistics.draw_chart(frame,group,scope)
                    st.dataframe(logistics.executive_table(frame),hide_index=True,use_container_width=True)
