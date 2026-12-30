"""Explicit threshold assessment of reverified session evidence; no new data/model tools."""
import copy
from decimal import Decimal
import workflow_reporting_assistant as reporting
import relevance_panel as panel
import scope_assistant as scope
import fact_assistant as facts
import memory_assistant as memory

# These are mathematical/model review boundaries, not contractual targets or
# an approved service policy. No assumption about actual operational performance.
RULES=(
    dict(id="peak_capacity",tool="legacy:capacity_bottlenecks",metric="peak_utilization_pct",
         label="Modeled peak utilization",unit="%",threshold="100",criterion="> 100%",
         boundary="Modeled resource load exceeds modeled capacity."),
    dict(id="weekly_capacity",tool="legacy:rccp_resource_utilization",metric="utilization_pct",
         label="Modeled weekly utilization",unit="%",threshold="100",criterion="> 100%",
         boundary="Modeled weekly stage load exceeds modeled stage capacity."),
    dict(id="projected_shortage",tool="legacy:stockout_risk_by_store",metric="projected_shortage_units",
         label="Projected shortage",unit="units",threshold="0",criterion="> 0 units",
         boundary="Positive modeled shortage exposure; not an actual stockout or lost sale."),
)
CATALOG_QUESTIONS={"show kpi monitoring rules","show monitoring rules","what are the kpi monitoring rules","show kpi thresholds"}
CHECK_QUESTIONS={"check kpi thresholds","evaluate kpi thresholds","check monitoring thresholds","review kpi thresholds"}
LIMIT="Only the reverified shown records from the current analysis are checked. These are fixed planning snapshots, not live telemetry, an SLA, a forecast of realized service failures, or a network-wide assessment."
UNCONFIGURED="No reviewed numerical threshold is configured for this evidence source. It is not classified as safe or risky."
def request(q):
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    n=scope.norm(q)
    if n in CATALOG_QUESTIONS:return "catalog"
    if n in CHECK_QUESTIONS:return "check"
    return None

def monitoring_cue(q):
    if not isinstance(q,str):return False
    n=scope.norm(q)
    return any(n.startswith(x+" ") or n.startswith(x+";") for x in CATALOG_QUESTIONS|CHECK_QUESTIONS)

def catalog_rows():
    return [{"KPI":r["label"],"Review condition":r["criterion"],"Meaning":r["boundary"]} for r in RULES]

def valid_metric(c,r):
    d=facts.exact_value(c)
    if d is None or d<0:return None
    u=c["unit"]
    if r["unit"]=="%":
        if not facts.pct(c):return None
    elif u is not None and (type(u) is not str or u.strip().lower() not in {"units","unit"}):return None
    return d

def evaluate(t):
    """Reproduce the review solely from accepted public fact projection."""
    try:
        if t.get("status")!="Memory" or t.get("recommendations") or not memory.verified_groups(t):return None
        groups=memory.verified_groups(t)
        sections=[]
        for g in groups:
            matching=[r for r in RULES if r["tool"]==g["tool_key"] and g["population"]==facts.LEGACY and g["context"]=={}]
            s=dict(component=g["component"],section=g["section"],title=g["title"],tool_key=g["tool_key"],
                   scope=g["scope"],population=g["population"],context=copy.deepcopy(g["context"]),
                   displayed_rows=g["displayed_rows"],returned_rows=g["returned_rows"],rule_id=None,rows=[],counts=None)
            if matching:
                if len(matching)!=1:return None
                r=matching[0];s["rule_id"]=r["id"]
                s["criterion"]=r["criterion"];s["label"]=r["label"];s["boundary"]=r["boundary"]
                rows=[];source=g["facts"];threshold=Decimal(r["threshold"])
                for i in range(1,g["displayed_rows"]+1):
                    row=[c for c in source if c["row_number"]==i]
                    values=[c for c in row if c["column"]==r["metric"]]
                    ident=facts.identity(row[0]) if row else "Returned record "+str(i)
                    c=values[0] if len(values)==1 else None
                    d=valid_metric(c,r) if c else None
                    state="Not evaluable" if d is None else "Above threshold" if d>threshold else "Within threshold"
                    rows.append(dict(row_number=i,identity=ident,value=None if d is None else format(d,"f"),
                                     unit=r["unit"],state=state,dependencies=[] if c is None else [c["fact_id"]]))
                s["rows"]=rows
                s["counts"]={k:sum(x["state"]==k for x in rows) for k in ("Above threshold","Within threshold","Not evaluable")}
                if len(rows)!=s["displayed_rows"] or sum(s["counts"].values())!=len(rows):return None
            sections.append(s)
        return dict(sections=sections,boundary=LIMIT,thresholds_are_review_only=True)
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError,AssertionError):return None

def table_rows(s):
    return [{"Record":x["identity"],s["label"]:("Unavailable" if x["value"] is None else x["value"]+(" %" if x["unit"]=="%" else " "+x["unit"])),
             "Review condition":s["criterion"],"Result":x["state"]} for x in s["rows"]]

class MonitoringController(reporting.ReportingWorkflowController):
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            mode=request(q)
            if mode is None and not monitoring_cue(q):return super().ask(q)
            # Original user wording is always evaluated before any reviewed alias.
            if not self.scope._policy(q):return super().ask(q)
            before=self.counters()
            if mode is None:
                t=self._message(q,"Threshold checks apply only to the current verified evidence. First request the exact analysis and scope, then ask Check KPI thresholds. No filters were silently dropped.","monitoring_scope")
            elif mode=="catalog":
                t=self._message(q,"Here are the current read-only review rules. They are mathematical planning boundaries, not business-approved service targets.","monitoring_catalog","Conversation")
            elif self.pending_workflow is not None or self.draft is not None or self._has_pending() or not self._has_anchor():
                t=self._message(q,"Complete a verified analysis or a confirmed workflow first, then ask Check KPI thresholds. I will not use an unresolved or unrelated earlier result.","monitoring_missing")
            elif not self.scope._policy("Show key business facts"):
                t=self._message(q,"I cannot reverify the prior analysis for monitoring.","monitoring_missing")
            else:
                t=super().ask("Show key business facts")
                panel.require(self.turns[-1]==t,"Monitoring replay history mismatch")
                last=self.turns[-1]
                if t["status"] not in {"Blocked","Failed"}:
                    last["question"]=q
                    p=evaluate(last)
                    if p is None:
                        last.clear();last.update(panel.dialogue_view(q,"No complete verified evidence is available for this threshold review. Run the relevant analysis first.","monitoring_missing",status="Clarification"))
                    else:
                        last["kpi_monitoring"]=p
                        last["response"]="Here is the threshold review of your current verified analysis. No new analytical query or model call was made."
                    t=copy.deepcopy(last)
            panel.require(self.counters()==before,"Threshold review unexpectedly executed analysis")
            return t

def start_controller(root,config):
    return MonitoringController(reporting.synthesis.progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    if t.get("turn_kind")=="monitoring_catalog":
        with st.chat_message("user"):st.text(t["question"])
        with st.chat_message("assistant"):
            st.markdown("**KPI monitoring rules**")
            st.table(catalog_rows())
            st.caption("Supplier risk, observed elapsed times and modeled transit variability do not have approved thresholds in this revision. Rules do not modify planning policies or establish service levels.")
        return
    if not t.get("kpi_monitoring"):return reporting.render_turn(st,t)
    p=evaluate(t)
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        if not p or p!=t["kpi_monitoring"] or request(t["question"])!="check":
            st.caption("This KPI review is no longer verifiable. Run the analysis again.")
            return
        st.markdown("**KPI threshold review**")
        for s in p["sections"]:
            st.markdown(panel.safe_md("**"+s["title"]+"**"))
            label=panel.scope_text(s["context"]) if s["context"] else "Fixed approved planning population"
            st.caption(label+" · "+str(s["displayed_rows"])+" of "+str(s["returned_rows"])+" returned records shown.")
            if s["rule_id"] is None:
                st.caption(UNCONFIGURED)
                continue
            counts=s["counts"]
            st.write(f"{counts['Above threshold']} above threshold · {counts['Within threshold']} within threshold · {counts['Not evaluable']} unavailable")
            st.table(table_rows(s))
            st.caption(s["boundary"])
        st.caption(p["boundary"]+" No new data query or model call was made.")

# Reuse exact prior session, UI widgets and workflow-download handling.
from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question, plan a review, or check KPI thresholds after a verified analysis.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 22 Cell 1, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
                if reporting.synthesis.workflow.intent(q)==("run",None) and c.pending_workflow is not None:
                    slot=st.empty()
                    c.progress_notify=lambda s:reporting.synthesis.render_live(st,slot,s)
                    try:t=c.ask(q)
                    finally:
                        c.progress_notify=None
                        slot.empty()
                else:
                    with st.spinner("Understanding your question…"):t=c.ask(q)
                render_turn(st,t)
        else:
            if st.button("Analyze selected scope",key="m18_analyze",disabled=not scoped_ready,type="primary"):
                with st.spinner("Analyzing the selected scope…"):t=c.analyze_scope(tid,key,offset)
                render_turn(st,t)
        if mode==GENERAL:reporting.render_download(st,c)
    except Exception:
        try:c.close()
        finally:
            if SESSION_KEY in st.session_state:del st.session_state[SESSION_KEY]
        st.error("The response could not be verified. Start a new local session. No operational action was executed.")
