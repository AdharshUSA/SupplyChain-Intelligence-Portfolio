"""Read-only evidence-driven diagnostic review. Findings are not causal attributions."""
import copy
from decimal import Decimal,localcontext
import cross_domain_insight_assistant as insights
import exception_assistant as exceptions
import fact_assistant as facts
import response_assistant as response
import memory_assistant as memory
import relevance_panel as panel
import scope_assistant as scope

monitoring=exceptions.monitoring
reporting=exceptions.reporting
workflow=exceptions.workflow
composed=exceptions.composed
PLAN={"plan root cause review","plan a root cause review","plan root cause analysis"}
DIAGNOSE={"show root cause analysis","analyze root causes","explain possible causes","why are we seeing these exceptions","why is this happening"}|facts.FACT_REQUESTS["causal"]
CANONICAL="Plan a review of demand, inventory risk, and capacity bottlenecks"
KEYS=("legacy:weekly_demand_plan","legacy:stockout_risk_by_store","legacy:capacity_bottlenecks")
CAP=KEYS[2];STOCK=KEYS[1];DEMAND=KEYS[0];VAR=scope.VARIABILITY;EVENT=scope.FAMILY
WEEK="legacy:rccp_resource_utilization"
BOUNDARY="The verified findings do not establish a root cause. Potential drivers are questions, not demonstrated explanations. The planning snapshot, modeled scenarios and observed events are separate evidence populations; no cross-domain causal linkage, realized loss or service failure is established."
# Each investigation question identifies what additional *matched* evidence
# would be needed. No availability of those datasets or automatic access implied.
QUESTIONS={
 "capacity":(
   ("Demand or load concentration?","Matched resource-by-week load, demand assignments and release timing."),
   ("Available capacity constraint?","Matched resource calendar, effective capacity, availability and planned downtime for the same weeks.")),
 "shortage":(
   ("Demand and available inventory mismatch?","Matched item/store demand, opening stock, and inventory position for the planning horizon."),
   ("Replenishment constraint or timing?","Matched item/store replenishment decisions, receipt timing, and applicable allocation constraints.")),
 "demand":(
   ("Is the forecast pattern driven by mix or forecasting assumptions?","Week-specific item/store forecast inputs, sales history and model assumptions on a comparable grain."),),
 "transit":(
   ("Which scenario input contributes to modeled variability?","The same contract under reviewed scenario assumptions, with input changes isolated and comparable transit metrics."),
   ("Is there a corresponding observed performance issue?","Verified contract-to-event mapping, comparable time windows and an approved observed performance definition.")),
 "observed":(
   ("What explains the longer elapsed-time tail?","Matched event timestamps, stage durations, geography and resource assignments for the same event family and observation period."),
   ("Is this a service failure?","An approved service-window definition and eligible event-level target comparisons.")),
 "observed_summary":(
   ("What explains the recorded elapsed time?","Matched event timestamps, stage durations, geography and resource assignments for the same event family and observation period."),
   ("Can the elapsed-time tail be assessed?","Compatible median and P95 for the same observed event-family record, in minutes."),
   ("Is this a service failure?","An approved service-window definition and eligible event-level target comparisons.")),
}
OBSERVED_TIMING_FIELDS={
    "mean_elapsed_minutes":"Mean elapsed time",
    "median_elapsed_minutes":"Median elapsed time",
    "p90_elapsed_minutes":"P90 elapsed time",
    "p95_elapsed_minutes":"P95 elapsed time",
    "std_elapsed_minutes":"Standard deviation of elapsed time",
}
def observed_timing_facts(g):
    # Only metrics from the exact verified event-family summary; do not
    # combine rows, infer units, or substitute the mean for a percentile.
    if g["displayed_rows"]!=1 or g["returned_rows"]!=1:return []
    if g["context"] not in ({"event_family":"pickup"},{"event_family":"delivery"}):return []
    out=[]
    for col in OBSERVED_TIMING_FIELDS:
        cs=unique_metric(g,col,lambda c:c["unit"]=="minutes" and facts.exact_value(c) is not None and facts.exact_value(c)>=0)
        out.extend(cs)
    return out

def request(q):
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    n=scope.norm(q)
    return "plan" if n in PLAN else "diagnose" if n in DIAGNOSE else None
def cue(q):
    if not isinstance(q,str):return False
    n=scope.norm(q)
    return any(n.startswith(a+" ") or n.startswith(a+";") for a in PLAN|DIAGNOSE)

def review_contract(p):
    try:
        d=composed.compose_request(CANONICAL)
        return bool(p and p["source"]=="composed" and p["goal"]==d["goal"] and p["tasks"]==d["tasks"]
            and len(p["plan"])==len(d["tasks"])==3 and tuple(x["key"] for x in p["plan"])==KEYS
            and all(x["context"]=={} and x["question"]==task["question"] for x,task in zip(p["plan"],d["tasks"]))
            and workflow.requirements(p["plan"])==(3,0,0,0))
    except (KeyError,TypeError,ValueError,AttributeError,AssertionError):return False

def finding(text,cs):
    return response.line(text,cs)

def unique_metric(g,column,valid):
    # Only one compatible metric per displayed row; identical or duplicate
    # entity labels never imply the same record across sections.
    out=[]
    for i in range(1,g["displayed_rows"]+1):
        cs=[x for x in g["facts"] if x["column"]==column and x["row_number"]==i]
        if len(cs)==1 and valid(cs[0]):out.append(cs[0])
    return out

def section_diagnostic(g,s):
    k=g["tool_key"];p=g["population"]
    entry={a:copy.deepcopy(g[a]) for a in ("component","section","tool_key","title","context","population","displayed_rows","returned_rows")}
    entry.update(scope_note=response.scope_note(g),state="No reviewed diagnostic conclusion",findings=[],questions=[],mechanism=None,coverage=None)
    ruled={r["id"]:r for r in monitoring.RULES}
    kind=None
    if s["rule_id"] in ruled:
        r=ruled[s["rule_id"]]
        xs=unique_metric(g,r["metric"],lambda c:monitoring.valid_metric(c,r) is not None)
        entry["coverage"]=dict(evaluated=s["evaluated"],unavailable=s["unavailable"],not_shown=s["not_shown"])
        if len(xs)!=s["evaluated"]:return None
        if not xs:
            entry["state"]="Insufficient evaluable records"
        elif s["exceptions"]:
            by={c["fact_id"]:c for c in xs}
            failing=[by[x["dependencies"][0]] for x in s["exceptions"]]
            peak=s["exceptions"][0];c=by[peak["dependencies"][0]]
            high=facts.exact_value(c);ties=[x for x in failing if facts.exact_value(x)==high]
            entry["state"]="Modeled threshold exception"
            entry["findings"].append(finding(f"{len(failing)} of {len(xs)} evaluated shown records exceed {r['criterion'].removeprefix('> ')}.",xs))
            unit="%" if r["unit"]=="%" else " units"
            entry["findings"].append(finding(f"Highest breached value: {peak['value']}{unit} ({len(ties)} shown record(s)), including {facts.identity(c)}.",failing))
            if k in {CAP,WEEK}:
                entry["mechanism"]=finding(f"At that value, modeled utilization exceeds the available-capacity benchmark by {peak['excess']} percentage points. This describes a modeled load/capacity imbalance, not why it occurred.",ties)
                # A matched recurrence measure strengthens evidence about
                # persistence, not attribution. Never borrow another row.
                if k==CAP and len(ties)==1:
                    ws=[x for x in g["facts"] if x["row_number"]==c["row_number"] and x["row_identity"]==c["row_identity"] and x["column"]=="overloaded_weeks"]
                    if len(ws)==1:
                        v=facts.exact_value(ws[0])
                        if v is not None and 0<=v<=4 and v==v.to_integral_value() and ws[0]["unit"] in (None,"weeks","week"):
                            entry["findings"].append(finding(f"The same shown resource has {int(v)} overloaded week(s) in the four-week planning view.",[c,ws[0]]))
                kind="capacity"
            elif k==STOCK:
                entry["mechanism"]=finding("Positive projected shortage indicates modeled unmet inventory requirements for that record. It does not prove an actual stockout, lost sale or its cause.",ties)
                kind="shortage"
        else:
            entry["state"]="No breach among evaluated records"
            entry["findings"].append(finding(f"No configured threshold breach was found in {len(xs)} evaluated shown records; the uncovered population remains unknown.",xs))
    elif k==DEMAND and p==facts.LEGACY:
        rel=response.selection(g,"forecast_shown_range")
        if rel:
            cs=response.related(g,rel)
            low=min(facts.exact_value(c) for c in cs);high=max(facts.exact_value(c) for c in cs)
            u=cs[0]["unit"] or "forecast units"
            entry["state"]="Verified forecast pattern"
            entry["findings"].append(finding(f"The {len(cs)} shown forecast weeks have "+(f"equal projected demand of {format(low,'f')} {u}." if low==high else f"projected demand ranging from {format(low,'f')} to {format(high,'f')} {u}."),cs))
            if low!=high:kind="demand"
        else:entry["state"]="Insufficient comparable forecast weeks"
    elif k==VAR and p==facts.MODEL:
        cs=unique_metric(g,"scenario_std_transit_days",lambda c:c["unit"]=="days" and facts.exact_value(c) is not None and facts.exact_value(c)>=0 and bool(c["row_identity"].get("contract_id")))
        if cs:
            entry["state"]="Modeled variability finding"
            ids=[c["row_identity"]["contract_id"] for c in cs]
            if len(cs)==g["displayed_rows"] and len(set(ids))==len(ids) and facts.equal_units(cs):
                v=max(facts.exact_value(c) for c in cs)
                ties=[c for c in cs if facts.exact_value(c)==v]
                entry["findings"].append(finding(f"Highest modeled transit standard deviation among {len(cs)} comparable shown contract records: {format(v,'f')} days ({len(ties)} record(s) share this value).",cs))
            else:
                v=facts.exact_value(cs[0])
                entry["findings"].append(finding(f"{facts.identity(cs[0])}: modeled transit standard deviation {format(v,'f')} days. The comparable ranking is incomplete.",[cs[0]]))
            if any(facts.exact_value(c)>0 for c in cs):kind="transit"
        else:entry["state"]="Insufficient comparable modeled transit evidence"
    elif k==EVENT and p==facts.OBS:
        rel=response.selection(g,"observed_p95_median_gap")
        if rel:
            a,b=response.related(g,rel)
            entry["state"]="Observed elapsed-time finding"
            entry["findings"].append(finding(f"Median elapsed time: {format(facts.exact_value(a),'f')} minutes; P95: {format(facts.exact_value(b),'f')} minutes. The gap is {rel['exact_value']} minutes for this event family.",[a,b]))
            if facts.exact_value(b)>facts.exact_value(a):kind="observed"
        else:
            entry["state"]="Insufficient comparable elapsed-time evidence"
            # A partial evidence projection can legitimately contain the
            # approved mean anchor but not both required percentiles.
            # Describe exact available timing facts instead of manufacturing
            # a percentile gap, SLA failure, or causal mechanism.
            cs=observed_timing_facts(g)
            by_col={c["column"]:c for c in cs}
            a=by_col.get("median_elapsed_minutes");b=by_col.get("p95_elapsed_minutes")
            # If a verified pair is inverted, retain the insufficient state.
            # A present but unverified pair can never be used as a gap.
            if cs and not (a is not None and b is not None and facts.exact_value(b)<facts.exact_value(a)):
                entry["state"]="Observed elapsed-time finding"
                entry["findings"].extend(finding(f"{OBSERVED_TIMING_FIELDS[c['column']]}: {format(facts.exact_value(c),'f')} minutes.",[c]) for c in cs)
                entry["findings"].append(finding("A comparable median/P95 pair is not established in this verified evidence. No tail gap is calculated.",cs))
                kind="observed_summary"
    # Only a specific measured signal can enable the relevant diagnostic
    # questions. They are hypotheses to investigate, not inferred causes.
    if kind:
        anchors=list(dict.fromkeys(d for x in entry["findings"] for d in x["dependencies"]))
        if not anchors:return None
        entry["questions"]=[dict(question=q,missing_evidence=e,signal_dependencies=anchors[:]) for q,e in QUESTIONS[kind]]
    allowed={c["fact_id"] for c in g["facts"]}
    statements=entry["findings"]+([entry["mechanism"]] if entry["mechanism"] else [])
    if any(not x["dependencies"] or not set(x["dependencies"])<=allowed for x in statements):return None
    if any(not x["signal_dependencies"] or not set(x["signal_dependencies"])<=allowed for x in entry["questions"]):return None
    return entry

def diagnostic_plan(t):
    try:
        if t.get("status")!="Memory" or t.get("recommendations") or t.get("decision_support"):return None
        groups=memory.verified_groups(t)
        if not groups or not all(insights.population_ok(g) for g in groups):return None
        report=exceptions.exception_report(t)
        if report is None or len(report["sections"])!=len(groups):return None
        sections=[]
        for g,s in zip(groups,report["sections"]):
            if (g["component"],g["section"],g["tool_key"],g["population"],g["context"])!=(s["component"],s["section"],s["tool_key"],s["population"],s["context"]):return None
            x=section_diagnostic(g,s)
            if x is None:return None
            sections.append(x)
        # No causal score, estimated probability, causal root attribution,
        # combined ranking, or suggested operational action is generated.
        return dict(conclusion="Root cause not established",sections=sections,boundary=BOUNDARY,evidence_fingerprint=memory.fingerprint(groups))
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError,AssertionError,IndexError):return None

def overview_rows(p):
    return [{"Topic":s["title"],"Scope":panel.scope_text(s["context"]) if s["context"] else "Fixed planning snapshot","Diagnostic finding":s["state"],"Cause":"Not established"} for s in p["sections"]]

class RootCauseController(insights.InsightController):
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            mode=request(q)
            if mode is None and not cue(q):return super().ask(q)
            if not self.scope._policy(q):return super().ask(q)
            before=self.counters()
            if mode=="plan":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending():
                    t=self._message(q,"Complete or cancel the pending review first.","rca_pending")
                elif not self.scope._policy(CANONICAL):
                    t=self._message(q,"The approved diagnostic planning review cannot be authorized.","rca_unavailable")
                else:
                    t=super().ask(CANONICAL)
                    panel.require(self.turns[-1]==t,"Diagnostic proposal history mismatch")
                    last=self.turns[-1]
                    if t["status"]=="Clarification" and review_contract(self.pending_workflow) and self.pending_workflow==t.get("workflow_proposal"):
                        last["question"]=q
                        last["rca_proposed"]=True
                        last["response"]+="\n\nAfter confirming this three-topic planning review with Run workflow, ask Show root cause analysis. These separate approved summaries cannot prove causation."
                        t=copy.deepcopy(last)
                    elif t["status"] not in {"Blocked","Failed"}:
                        self._forget_workflow_context()
                        last.clear();last.update(panel.dialogue_view(q,"The exact approved diagnostic review could not be prepared.","rca_unavailable",status="Clarification"))
                        t=copy.deepcopy(last)
            elif mode=="diagnose":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending() or not self._has_anchor():
                    t=self._message(q,"Complete a verified analysis or confirmed workflow first. Try Plan root cause review for planning evidence, or Plan cross-domain insight review for a scoped logistics scenario.","rca_missing")
                elif not self.scope._policy("What caused these results?"):
                    t=self._message(q,"The current evidence cannot be reverified for diagnostics.","rca_missing")
                else:
                    t=super().ask("What caused these results?")
                    panel.require(self.turns[-1]==t,"Diagnostic replay history mismatch")
                    last=self.turns[-1]
                    if t["status"] not in {"Blocked","Failed"}:
                        last["question"]=q
                        p=diagnostic_plan(last)
                        if p is None:
                            last.clear();last.update(panel.dialogue_view(q,"No complete verified evidence is available for the diagnostic review. Run an approved analysis first.","rca_missing",status="Clarification"))
                        else:
                            last["root_cause_analysis"]=p
                            last["response"]=p["boundary"]
                        t=copy.deepcopy(last)
            else:
                t=self._message(q,"Root cause review applies to the current verified scope. First run an approved analysis for any new scope, then ask Show root cause analysis. No additional filter was silently removed.","rca_scope")
            panel.require(self.counters()==before,"Diagnostic proposal or replay unexpectedly executed data")
            return t

def start_controller(root,config):
    return RootCauseController(reporting.synthesis.progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    if not t.get("root_cause_analysis"):return insights.render_turn(st,t)
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        p=diagnostic_plan(t)
        if p is None or p!=t["root_cause_analysis"] or request(t["question"])!="diagnose":
            st.caption("Diagnostic evidence could not be reverified. Run an approved analysis again.")
            return
        st.markdown("**Root cause analysis**")
        st.markdown("**"+p["conclusion"]+"**")
        st.table(overview_rows(p))
        for s in p["sections"]:
            st.markdown(panel.safe_md("**"+s["title"]+"**"))
            for x in s["findings"]:st.write(x["text"])
            if s["mechanism"]:st.write(s["mechanism"]["text"])
            if not s["findings"]:st.caption("The available evidence does not support a reviewed diagnostic conclusion for this topic.")
            if s["questions"]:
                st.markdown("**Potential drivers to investigate — not confirmed**")
                st.table([{"Diagnostic question":x["question"],"Evidence needed to assess it":x["missing_evidence"]} for x in s["questions"]])
            st.caption(s["scope_note"])
            if s["coverage"] is not None:
                c=s["coverage"];st.caption(f"{c['evaluated']} evaluated · {c['unavailable']} unavailable · {c['not_shown']} returned but not shown.")
        st.caption(p["boundary"])
        st.caption("No additional query or operational action was executed.")
from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question, plan a root cause review, or investigate verified findings.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 22 Cell 4, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
