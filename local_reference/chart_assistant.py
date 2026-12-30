"""Module 19 Cell 6: ethical, deterministic charting of verified public turns.
No query engine, additional LLM calls, aggregation, external transfer or writes.
"""
import copy, math, re, threading
from decimal import Decimal, InvalidOperation
import relevance_panel as panel
import scope_assistant as scope

# Fixed mappings from the accepted V1 dashboard / evidence field contracts.
# No arbitrary column guessing, no model-generated plot specifications.
LEGACY="LEGACY_FIXED_PLANNING_SNAPSHOT"
OBS="OBSERVED_EVENT"
MODEL="MODELED_SCENARIO"
PROFILES={
 "legacy:weekly_demand_plan":(("forecast_week",),"projected_demand","Forecast week","Projected demand","Weekly demand forecast","line",LEGACY,None),
 "legacy:demand_by_category":(("cat_id",),"projected_demand","Product category","Projected demand","Demand by product category","bar",LEGACY,None),
 "legacy:demand_by_store":(("store_id",),"projected_demand","Store","Projected demand","Demand by store","bar",LEGACY,None),
 "legacy:highest_demand_products":(("item_id",),"projected_demand","Product","Projected demand","Highest-demand products in shown records","bar",LEGACY,None),
 "legacy:stockout_risk_by_store":(("store_id","inventory_risk_category"),"projected_shortage_units","Store / risk category","Projected shortage units","Modeled stockout exposure","bar",LEGACY,None),
 "legacy:ltcp_expansion_strategy":(("scenario","expansion_strategy"),"annual_fulfillment_pct","Scenario / strategy","Modeled annual fulfillment (%)","Stored expansion strategies","bar",LEGACY,None),
 "legacy:capacity_bottlenecks":(("resource_id",),"peak_utilization_pct","Resource","Modeled peak utilization (%)","Capacity bottlenecks • shown resources","bar",LEGACY,None),
 "legacy:highest_risk_suppliers":(("supplier_id",),"supplier_risk_score","Supplier","Supplier risk score","Supplier risk • shown records","bar",LEGACY,None),
 "legacy:supplier_lead_time_analysis":(("supplier_id",),"supplier_lead_time_days","Supplier","Supplier lead time (days)","Supplier lead times","bar",LEGACY,None),
 "legacy:simulation_cost_analysis":(("scenario_id",),"overall_fulfillment_pct","Stored scenario","Modeled fulfillment (%)","Stored scenario fulfillment","bar",LEGACY,None),
 "logistics:modeled_high_contract_variability":(("contract_id",),"scenario_std_transit_days","Contract","Modeled transit standard deviation (days)","Modeled carrier transit variability","bar",MODEL,"days"),
}
STATS={
 "logistics:observed_task_performance":(OBS,"minutes","Observed elapsed-time statistics","Elapsed time (minutes)",(
   ("mean_elapsed_minutes","Mean"),("median_elapsed_minutes","Median"),("p90_elapsed_minutes","P90"),("p95_elapsed_minutes","P95"))),
 "logistics:optimization_case_summary":(MODEL,"units","Modeled transportation units","Transportation units",(
   ("allocated_transport_units","Allocated transport target"),("modeled_assigned_units","Modeled assigned"),("modeled_unserved_allocated_units","Modeled unserved allocated"))),
}
# Only exact reviewed visualization requests are converted to the original approved
# business question. No chart prompt is delegated as SQL or a new scope.
FRESH={
 "weekly demand":"How does the forecast change from week to week?",
 "weekly demand forecast":"How does the forecast change from week to week?",
 "demand by category":"Show demand by category",
 "demand by store":"Show demand by store",
 "highest capacity utilization":"Which resources have the highest capacity utilization?",
 "capacity bottlenecks":"Which resources have the highest capacity utilization?",
 "highest risk suppliers":"Which suppliers have the highest risk scores?",
 "supplier risk":"Which suppliers have the highest supplier risk scores?",
 "supplier lead times":"Which suppliers have the longest lead times?",
 "safety stock":"How much safety stock do we need?",
}
REPLAY={
 "show that as a chart","show that in a chart","show a chart of that","show me a chart of that",
 "show it as a chart","plot that","plot it","visualize that","visualise that","chart that",
 "show a chart","show me a chart","show the chart","show chart","chart","show the previous result as a chart",
 "show that as a graph","plot the previous result","can you visualize that","can you show that as a chart",
 "can you show me a chart","show a bar chart of that","show a line chart of that",
}
def chart_request(q):
    n=scope.norm(q)
    if n in REPLAY:return ("replay","explain that")
    m=re.fullmatch(r"(?:please )?(?:plot|chart|visuali[sz]e|show (?:me )?(?:a )?(?:(?:bar|line) )?(?:chart|graph) (?:of|for))\s+(.+)",q.strip().rstrip("?!."),re.I)
    if m:
        body=m.group(1).strip(); label=scope.norm(body)
        if label.startswith("the "):label=label[4:]
        if label in FRESH:return ("fresh",FRESH[label])
        # Only Cell 5's full reviewed phrases; canonical scope resolution still
        # validates exact metadata and does not infer a missing scenario or case.
        for candidate in (body,"Show "+body):
            if scope.parse_reviewed(candidate):return ("fresh",candidate)
    return None

def finite(v):
    if type(v) not in (int,float,str,Decimal):return None
    try:
        d=Decimal(str(v));f=float(d)
        if not d.is_finite() or not math.isfinite(f) or (d!=0 and f==0) or abs(d)>2**53:return None
        return d
    except (InvalidOperation,OverflowError,ValueError,TypeError):return None

def exact(d):return format(d,"f")
def label_value(v):
    if type(v) not in (str,int,float) or (type(v)==float and not math.isfinite(v)):return None
    v=str(v)
    if not v.strip() or len(v)>200 or any(ord(x)<32 for x in v):return None
    return v

def section_citations(t,i,sec):
    # The accepted panel exposes only validated citations, not raw SQL results.
    # Re-check section/row/field identity, scope and population before drawing.
    key=sec["tool_key"]; ctx=sec["context"];pop=sec["evidence_population"]
    if (key not in t["selected_tool_keys"] or ctx!=t["context"] or
        type(sec["returned_rows"]) is not int or type(sec["displayed_rows"]) is not int or
        not 0<=sec["displayed_rows"]<=sec["returned_rows"]):return None
    prefix=f"E{i}:";cs=[];seen=set();identities={};sources=None
    for c in t["citations"]:
        ref=c["reference"]
        if not ref.startswith(prefix):continue
        m=re.fullmatch(r"E"+str(i)+r":R([1-9][0-9]*):([A-Za-z0-9_]+)",ref)
        if m is None or m.group(2)!=c["column"] or int(m.group(1))>sec["displayed_rows"] or ref in seen:return None
        if c["context"]!=ctx or c["evidence_population"]!=pop or type(c["row_identity"]) is not dict:return None
        if not c["source_datasets"] or not set(c["source_datasets"])<=set(t["source_datasets"]):return None
        if sources is None:sources=c["source_datasets"]
        if c["source_datasets"]!=sources:return None
        if key.startswith("logistics:") and not c["source_fact_id"]:return None
        r=int(m.group(1))
        if r in identities and identities[r]!=c["row_identity"]:return None
        identities[r]=copy.deepcopy(c["row_identity"]);seen.add(ref);cs.append((r,c))
    return cs

def row(label,d,ref,order,series=None):
    out={"label":label,"value":float(d),"exact":exact(d),"reference":ref,"order":order}
    if series is not None:out["series"]=series
    return out

def record_chart(key,sec,kind,title,axis,entity,rows,source_rows,unit,notes=""):
    return dict(tool_key=key,kind=kind,title=title,axis=axis,entity=entity,rows=rows,
        context=copy.deepcopy(sec["context"]),population=sec["evidence_population"],
        displayed_rows=sec["displayed_rows"],returned_rows=sec["returned_rows"],charted_source_rows=source_rows,
        unit=unit,notes=notes)

def regular(key,sec,cs):
    ids,metric,entity,axis,title,kind,pop,unit=PROFILES[key]
    if sec["evidence_population"]!=pop:return None
    values=[];seen=set();seen_rows=set();units=set()
    for r,c in cs:
        if c["column"]!=metric:continue
        raw=c["row_identity"];parts=[label_value(raw.get(k)) for k in ids]
        if any(x is None for x in parts):return None
        label=" / ".join(parts)
        if label in seen or r in seen_rows:return None
        seen.add(label);seen_rows.add(r)
        d=finite(c["value"])
        if d is None:return None
        u=c["unit"]
        if u is not None and type(u) is not str:return None
        units.add(u)
        if unit is not None and u!=unit:return None
        week=finite(raw.get("forecast_week")) if kind=="line" else None
        if kind=="line" and (week is None or week!=week.to_integral_value() or week<1):return None
        values.append((label,d,c["reference"],r,week))
    if len(units)!=1 or len(values)<2 or len(values)>20:return None
    if kind=="line":
        values.sort(key=lambda x:x[4])
        weeks=[v[4] for v in values]
        if len(values)!=sec["displayed_rows"] or any(b-a!=1 for a,b in zip(weeks,weeks[1:])):return None
    else:
        values.sort(key=lambda x:(-x[1],x[3]))
    rows=[row(a,b,c,i) for i,(a,b,c,_,_) in enumerate(values)]
    note=("Modeled assumptions, not observed carrier transit." if pop==MODEL else
          "Planning snapshot; only the cited records are charted, not a network-wide ranking.")
    if kind=="line":note="Forecast periods only, not historical actual sales."
    if key=="legacy:stockout_risk_by_store":note="Modeled shortage exposure; not actual stockouts or lost sales."
    return record_chart(key,sec,kind,title,axis,entity,rows,len(values),next(iter(units)),note)

def statistics(key,sec,cs):
    pop,unit,title,axis,fields=STATS[key]
    if sec["evidence_population"]!=pop or sec["displayed_rows"]!=1 or sec["returned_rows"]!=1:return None
    selected={c["column"]:c for r,c in cs if c["column"] in dict(fields)}
    rows=[]
    for col,label in fields:
        c=selected.get(col)
        if c is None:continue
        d=finite(c["value"])
        if c["unit"]!=unit or d is None or d<0:return None
        rows.append(row(label,d,c["reference"],len(rows)))
    if len(rows)<2:return None
    note=("Observed historical task elapsed times for one event family; not a carrier SLA." if pop==OBS else
          "One approved modeled case. Categories overlap; do not add the bars or interpret them as dispatched volume.")
    return record_chart(key,sec,"bar",title,axis,"Measure",rows,1,unit,note)

def safety(sec,cs):
    if sec["evidence_population"]!=LEGACY:return None
    groups={}
    for r,c in cs:
        if c["column"] in ("original_safety_stock","optimized_safety_stock"):
            groups.setdefault(r,{})[c["column"]]=c
    rows=[];units=set();matched=0
    for r,g in sorted(groups.items()):
        if set(g)!={"original_safety_stock","optimized_safety_stock"}:continue
        a,b=g["original_safety_stock"],g["optimized_safety_stock"]
        x,y=finite(a["value"]),finite(b["value"])
        if x is None or y is None or x<0 or y<0 or a["unit"]!=b["unit"] or a["row_identity"]!=b["row_identity"]:return None
        units.add(a["unit"]);matched+=1
        name="Returned record "+str(r)
        rows.extend([row(name,x,a["reference"],r,"Original"),row(name,y,b["reference"],r,"Optimized")])
    if not rows or len(units)!=1 or matched>10:return None
    return record_chart("legacy:safety_stock_analysis",sec,"pair","Original vs optimized safety stock","Safety stock (source values)","Matched planning record",rows,matched,next(iter(units)),
                         "Record numbers identify the same returned planning rows; unmatched records are not plotted. No network-wide total or policy change is implied.")

def build_charts(t):
    # Only complete answered turns or explicitly requested full evidence replay.
    # Recaps can expose a small citation subset; advice is never charted as facts.
    if t.get("status")!="Answered" and not (t.get("status")=="Memory" and t.get("turn_kind")=="replay_explain" and t.get("chart_requested") is True):return []
    if t.get("recommendations") or not t.get("citations") or not t.get("sections"):return []
    result=[]
    for i,sec in enumerate(t["sections"],1):
        try:
            key=sec["tool_key"]
            cs=section_citations(t,i,sec)
            if not cs:continue
            if key in PROFILES:info=regular(key,sec,cs)
            elif key in STATS:info=statistics(key,sec,cs)
            elif key=="legacy:safety_stock_analysis":info=safety(sec,cs)
            else:info=None
            if info is not None:result.append(info)
        except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError):continue
    return result

def altair_chart(info):
    import altair as alt
    import pandas as pd
    # Exact string stays in tooltip; rendering takes a bounded finite number.
    # Reference IDs are retained in the private projection, not sent to the chart.
    frame=pd.DataFrame([{k:v for k,v in r.items() if k!="reference"} for r in info["rows"]])
    labels=list(dict.fromkeys(frame["label"]))
    tt=[alt.Tooltip("label:N",title=info["entity"]),alt.Tooltip("exact:N",title=info["axis"])]
    if info["kind"]=="line":
        ch=alt.Chart(frame).mark_line(point=True,color="#2563EB").encode(
          x=alt.X("label:O",title=info["entity"],sort=labels),y=alt.Y("value:Q",title=info["axis"],scale=alt.Scale(zero=True)),tooltip=tt)
    elif info["kind"]=="pair":
        ch=alt.Chart(frame).mark_bar().encode(
          x=alt.X("value:Q",title=info["axis"],scale=alt.Scale(zero=True)),
          y=alt.Y("label:N",title=info["entity"],sort=labels),
          yOffset=alt.YOffset("series:N",sort=["Original","Optimized"]),
          color=alt.Color("series:N",title=None,scale=alt.Scale(domain=["Original","Optimized"],range=["#94A3B8","#2563EB"])),
          tooltip=tt+[alt.Tooltip("series:N",title="Planning value")])
    else:
        ch=alt.Chart(frame).mark_bar(color="#2563EB").encode(
          x=alt.X("value:Q",title=info["axis"],scale=alt.Scale(zero=True)),y=alt.Y("label:N",title=info["entity"],sort=labels),tooltip=tt)
    return ch.properties(height=max(190,min(440,(42 if info["kind"]=="pair" else 30)*len(labels)+42)))

class ChartController:
    def __init__(self,base):
        self.base=base;self.lock=threading.RLock()
    def __getattr__(self,name):return getattr(self.base,name)
    def ask(self,q):
        with self.lock:
            panel.require(not self.base.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            intent=chart_request(q)
            if not intent or not self.base._policy(q):return self.base.ask(q)
            # Original text is policy-checked before any reviewed alias.
            # Existing governed session validates the full prior answer for replay.
            before=self.base.counters()
            t=self.base.ask(intent[1])
            if intent[0]=="replay" and self.base.counters()!=before:
                self.close();raise ValueError("Chart replay unexpectedly queried new evidence")
            # Change only displayed request; verified evidence and original
            # integrated runtime history remain untouched.
            if t["status"] not in {"Blocked","Failed"}:
                self.base.turns[-1]["analysis_question"]=self.base.turns[-1]["question"]
                self.base.turns[-1]["question"]=q
                self.base.turns[-1]["chart_requested"]=True
                t=copy.deepcopy(self.base.turns[-1])
            return t
    def close(self):
        with self.lock:self.base.close()

def start_controller(root,config):return ChartController(scope.start_controller(root,config))

def draw(st,t):
    charts=build_charts(t)
    for info in charts:
        try:
            chart=altair_chart(info)
            st.markdown("**"+panel.safe_md(info["title"])+"**")
            st.altair_chart(chart,use_container_width=True)
            note=(f"{info['charted_source_rows']} charted source record(s), {info['displayed_rows']} cited/displayed of {info['returned_rows']} returned. "+info["notes"])
            if info["context"]:note+=" Scope: "+panel.scope_text(info["context"])+"."
            st.caption(note)
        except Exception:
            st.caption("This visual could not be rendered; the verified table remains available.")
    if t.get("chart_requested") and not charts and t.get("status") in {"Answered","Memory"}:
        st.info("A reliable chart is not available for this result. The verified values remain in the table.")

def render_turn(st,t):
    import pandas as pd
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        business_turn={**t,"question":t.get("analysis_question",t["question"])}
        panel.render_business(st,business_turn,pd)
        draw(st,t)
        if t["context"]:st.caption("Scope: "+panel.scope_text(t["context"]))
        groups=panel.group_recommendations(t["recommendations"])
        if groups:
            st.subheader("Recommended next steps")
            st.caption("Evidence-backed suggestions for human review, not approved decisions.")
            for group in groups:
                r=group["card"]
                with st.container(border=True):
                    st.markdown("**"+panel.safe_md(r["title"])+"**")
                    st.markdown(panel.safe_md(r["action"]))
                    st.caption("Proposed review owner: "+r["proposed_review_owner"])
                    st.markdown("**Supporting evidence**")
                    for evidence in group["evidence"]:
                        facts=panel.recommendation_facts(t,evidence)
                        if facts:st.dataframe(pd.DataFrame(facts).fillna("Not in evidence"),hide_index=True,width="stretch")
                        else:st.markdown(panel.safe_md(panel.hide_refs(evidence["why"],t["citations"])),unsafe_allow_html=False)
                    # Keep the decision boundary visible; detailed checks
                    # and exact citations remain in the verified session turn.
                    st.caption(r["interpretation_boundary"])
        # No technical detail panels in normal chat. The verified public
        # turn still contains exact citations, original analysis, source
        # datasets, recommendation checks and execution counts in session memory.
        # An explicit sources request continues through the existing governed
        # assistant route; no query, policy or memory behavior is changed.


from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text
def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a supply-chain question or request a chart. I will ask when scope is missing; recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Cell 8, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
        return
    c=st.session_state[SESSION_KEY]
    left,right=st.columns([3,1])
    with left:st.caption("6 agents · 125 approved tools · Session-only conversation")
    with right:
        if st.button("Clear conversation",key="m18_clear"):
            try:c.close()
            finally:
                del st.session_state[SESSION_KEY]
                for k in list(st.session_state):
                    if k.startswith("m18_"):del st.session_state[k]
            st.rerun()
    mode=st.radio("Question mode",[GENERAL,SCOPED],horizontal=True,key="m18_mode")
    tid=None;key=None;offset=0;scoped_ready=False
    if mode==SCOPED:
        with st.container(border=True):
            tid=st.selectbox("Logistics analysis",[None]+sorted(c.tools),format_func=lambda x:"Choose an analysis" if x is None else readable(x),key="m18_tool")
            if tid is not None:
                try:
                    opts,total=c.context_page(tid)
                    if total>100:
                        page=st.number_input("Context page",min_value=1,max_value=(total+99)//100,value=1,step=1,key="m18_page_"+tid)
                        offset=(int(page)-1)*100;opts,total=c.context_page(tid,offset)
                    key=st.selectbox("Exact approved context",[None]+list(opts),format_func=lambda x:"Choose a scope" if x is None else scope_text(opts[x]),key="m18_context_"+tid+"_"+str(offset))
                    if key is not None:
                        question=c.scoped_question(tid,opts[key]);scoped_ready=question is not None
                        if scoped_ready:st.caption("Analysis: "+question)
                        else:st.info("No exact governed question is available for this tool. Try a different analysis.")
                    if total==0:st.info("No eligible context tuples are available.")
                except Exception:st.error("Approved contexts could not be verified.")
    for t in c.turns:render_turn(st,t)
    try:
        if mode==GENERAL:
            q=st.chat_input("Ask a question about supply chain…",max_chars=2000,key="m18_question")
            if q:
                with st.spinner("Understanding your question…"):t=c.ask(q)
                render_turn(st,t)
        else:
            if st.button("Analyze selected scope",key="m18_analyze",disabled=not scoped_ready,type="primary"):
                with st.spinner("Analyzing the selected scope…"):t=c.analyze_scope(tid,key,offset)
                render_turn(st,t)
    except Exception:
        try:c.close()
        finally:
            if SESSION_KEY in st.session_state:del st.session_state[SESSION_KEY]
        st.error("The response could not be verified. Start a new local session. No operational action was executed.")
