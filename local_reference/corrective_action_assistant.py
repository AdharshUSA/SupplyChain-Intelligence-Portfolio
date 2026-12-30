"""A requested, evidence-backed corrective-action review, not operational execution."""
import copy
from decimal import Decimal
import business_impact_assistant as impact
import relevance_panel as panel
import scope_assistant as scope
import memory_assistant as memory
import fact_assistant as facts

rca=impact.rca
exceptions=impact.exceptions
monitoring=impact.monitoring
reporting=impact.reporting
workflow=impact.workflow

PLAN={"plan corrective action review","plan a corrective action review"}
REVIEW={"show corrective action plan","build corrective action plan","create corrective action plan",
        "recommend corrective actions","what corrective actions should we consider",
        "what steps should we take to address these findings"}
BOUNDARY=("Proposed review actions only; no person has been assigned, no business change approved or executed, "
          "and no savings, service improvement or feasibility is established. Priorities compare exact breached values within one "
          "verified metric and scope only. Separate evidence populations are not assigned a combined priority.")

# These are generic suggested review roles and validation tasks, not a
# directory of actual employees or an assertion that a capability exists.
GUIDANCE={
    rca.CAP:dict(role="Capacity planning",review="Review the resource overload",
        steps=["Reconcile the same resource's modeled weekly load and effective capacity against the approved snapshot.",
               "Evaluate feasible load smoothing, alternate qualified capacity or schedule options before changing commitments.",
               "Compare constraints, costs and service effects of any feasible alternatives; seek human approval."],
        validation="Recalculate utilization for the same resource and planning horizon, and compare it with the 100% modeled capacity reference."),
    rca.WEEK:dict(role="Capacity planning",review="Review the stage-week capacity gap",
        steps=["Reconcile stage and week load with effective capacity on the same planning grain.",
               "Evaluate feasible reallocation or scheduling alternatives with the relevant resource owners.",
               "Check downstream constraints and costs before requesting approval."],
        validation="Re-evaluate the same modeled stage-week utilization and its constraints; do not infer a resource-level action from a stage total."),
    rca.STOCK:dict(role="Inventory and replenishment planning",review="Review projected shortage",
        steps=["Reconcile item/store inventory, demand, outstanding orders and expected receipts for the affected planning record.",
               "Check replenishment lead times, allocation constraints and feasible inventory or supply options.",
               "Compare the modeled shortage after candidate changes and obtain human approval before changing quantities."],
        validation="Re-evaluate projected shortage on the same store/risk grain and verify availability, lead time and cost effects; do not sum overlapping rows."),
    rca.DEMAND:dict(role="Demand planning",review="Validate the forecast pattern",
        steps=["Reconcile forecast assumptions and compare the same forecast weeks with actual comparable orders or sales when available.",
               "Check forecast error and item/store mix before proposing a planning change."],
        validation="Use the same forecast horizon, grain and compatible actuals; distinguish a forecast from realized demand."),
    rca.VAR:dict(role="Transportation planning",review="Investigate modeled transit variability",
        steps=["Check the selected scenario assumptions and matched contract-level transit measures.",
               "Compare compatible scenario results and independent shipment observations before proposing carrier or schedule changes."],
        validation="Validate variability on the same contract and scenario basis; use approved observed service definitions for actual performance."),
    rca.EVENT:dict(role="Logistics operations",review="Validate observed elapsed-time signals",
        steps=["Verify event timestamps, event-family definitions and coverage for the selected observed population.",
               "Compare eligible events against approved service-window targets if those targets become available."],
        validation="Reconcile elapsed-time metrics on the same event-family grain; do not classify an SLA breach from elapsed time alone."),
}

def request(q):
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    n=scope.norm(q)
    return "plan" if n in PLAN else "review" if n in REVIEW else None

def cue(q):
    if not isinstance(q,str):return False
    n=scope.norm(q)
    return any(n.startswith(a+" ") or n.startswith(a+";") for a in PLAN|REVIEW)

def action_for(guide,record,kind,rank,signal,dependencies):
    return dict(record=record,kind=kind,within_scope_rank=rank,
        signal=signal,review=guide["review"],suggested_role=guide["role"],
        steps=list(guide["steps"]),validation=guide["validation"],dependencies=list(dependencies),
        approval_status="Not submitted",execution_status="Not executed")

def section_plan(g,s,b):
    identity=("component","section","tool_key","title","context","population","displayed_rows","returned_rows")
    k=g["tool_key"];guide=GUIDANCE.get(k)
    out={a:copy.deepcopy(g[a]) for a in identity}
    out.update(area=b["area"],state=b["state"],scope_note=b["scope_note"],limit=b["limit"],
        missing_evidence=b["missing_evidence"],coverage=copy.deepcopy(b["coverage"]),actions=[],coverage_note=None)
    allowed={c["fact_id"]:c for c in g["facts"]}
    if len(allowed)!=len(g["facts"]):return None
    if s.get("rule_id") is not None:
        if guide is None or k not in {rca.CAP,rca.WEEK,rca.STOCK}:return None
        r=next(x for x in monitoring.RULES if x["id"]==s["rule_id"])
        if r["tool"]!=k or len(s["exceptions"])!=len(b["exposures"]):return None
        vals=[]
        for e,ex in zip(s["exceptions"],b["exposures"]):
            if len(e["dependencies"])!=1 or e["dependencies"]!=ex["dependencies"]:return None
            c=allowed.get(e["dependencies"][0])
            if c is None or c["column"]!=r["metric"] or c["row_number"]!=e["row_number"]:return None
            v=monitoring.valid_metric(c,r)
            if v is None or not v>Decimal(r["threshold"]) or format(v,"f")!=e["value"]:return None
            vals.append(v)
        if vals!=sorted(vals,reverse=True):return None
        for e,ex,v in zip(s["exceptions"],b["exposures"],vals):
            # Competition ranking preserves exact ties within this metric.
            rank=1+sum(x>v for x in vals)
            out["actions"].append(action_for(guide,e["identity"],"Modeled breach review",rank,ex["text"],ex["dependencies"]))
        c=b["coverage"]
        if c is None or c["breaches"]!=len(vals):return None
        if c["unavailable"] or c["not_shown"]:
            out["coverage_note"]="Complete the missing or unshown coverage before generalizing this review."
        if not vals:
            out["coverage_note"]=("No corrective action is justified by evaluated shown records alone. "+(out["coverage_note"] or "")).strip() if c["evaluated"] else "No evaluable threshold records; obtain compatible metrics before recommending corrective action."
    elif guide and b["exposures"] and k in {rca.DEMAND,rca.VAR,rca.EVENT}:
        # Descriptive observations do not become a severity classification.
        # One review task covers the verified section; no cross-unit ranking.
        cs=list(dict.fromkeys(d for x in b["exposures"] for d in x["dependencies"]))
        if not cs:return None
        signal=" ".join(x["text"] for x in b["exposures"])
        out["actions"].append(action_for(guide,g["title"],"Evidence validation",None,signal,cs))
        if g["displayed_rows"]<g["returned_rows"]:out["coverage_note"]="Complete the returned-record coverage before generalizing the descriptive finding."
    else:
        out["coverage_note"]="No reviewed, compatible evidence supports a corrective action for this section. Obtain the missing evidence first."
    if any(not a["dependencies"] or not set(a["dependencies"])<=set(allowed) for a in out["actions"]):return None
    return out

def action_plan(t):
    try:
        if t.get("status")!="Memory" or t.get("recommendations") or t.get("decision_support"):return None
        groups=memory.verified_groups(t);review=exceptions.exception_report(t);p=impact.impact_plan(t)
        if not groups or review is None or p is None or not len(groups)==len(review["sections"])==len(p["sections"]):return None
        if p["evidence_fingerprint"]!=memory.fingerprint(groups):return None
        sections=[]
        identity=("component","section","tool_key","population","context","displayed_rows","returned_rows")
        for g,s,b in zip(groups,review["sections"],p["sections"]):
            if any(g[k]!=s[k] or g[k]!=b[k] for k in identity):return None
            a=section_plan(g,s,b)
            if a is None:return None
            sections.append(a)
        return dict(sections=sections,boundary=BOUNDARY,evidence_fingerprint=memory.fingerprint(groups),
            human_review_required=True,approval_status="Not submitted",execution_status="Not executed")
    except (KeyError,ValueError,TypeError,ArithmeticError,AttributeError,AssertionError,StopIteration,IndexError):return None

def summary_rows(p):
    rows=[]
    for s in p["sections"]:
        for a in s["actions"]:
            rows.append({"Business area":s["area"],"Scope":panel.scope_text(s["context"]) if s["context"] else "Fixed planning snapshot",
                "Record or topic":a["record"],"Review type":a["kind"],"Within-section priority":str(a["within_scope_rank"]) if a["within_scope_rank"] is not None else "Not ranked",
                "Suggested review owner":a["suggested_role"]})
    return rows

class CorrectiveActionController(impact.ImpactController):
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            mode=request(q)
            if mode is None and not cue(q):return super().ask(q)
            if not self.scope._policy(q):return super().ask(q)
            before=self.counters()
            if mode=="plan":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending():
                    t=self._message(q,"Complete or cancel the pending review first.","action_pending")
                elif not self.scope._policy("Plan business impact review"):
                    t=self._message(q,"The approved planning review cannot be authorized.","action_unavailable")
                else:
                    t=super().ask("Plan business impact review")
                    panel.require(self.turns[-1]==t,"Corrective-action proposal history mismatch")
                    last=self.turns[-1]
                    if t["status"]=="Clarification" and t.get("impact_proposed") is True and rca.review_contract(self.pending_workflow) and t.get("workflow_proposal")==self.pending_workflow:
                        last["question"]=q
                        last["action_review_proposed"]=True
                        last["response"]+="\n\nAfter Run workflow, ask Show corrective action plan for the human-review steps."
                        t=copy.deepcopy(last)
                    elif t["status"] not in {"Blocked","Failed"}:
                        self._forget_workflow_context()
                        last.clear();last.update(panel.dialogue_view(q,"The approved planning review could not be prepared.","action_unavailable",status="Clarification"))
                        t=copy.deepcopy(last)
            elif mode=="review":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending() or not self._has_anchor():
                    t=self._message(q,"Complete a verified analysis or confirmed workflow first. Try Plan corrective action review, then Run workflow. I will not use unrelated older results.","action_missing")
                elif not self.scope._policy("Show business impact"):
                    t=self._message(q,"The current evidence cannot be reverified.","action_missing")
                else:
                    t=super().ask("Show business impact")
                    panel.require(self.turns[-1]==t,"Corrective-action replay history mismatch")
                    last=self.turns[-1]
                    if t["status"] not in {"Blocked","Failed"}:
                        p=impact.impact_plan(last)
                        a=action_plan(last) if p is not None and p==t.get("business_impact") else None
                        if a is None:
                            last.clear();last.update(panel.dialogue_view(q,"No complete verified evidence is available for this action review.","action_missing",status="Clarification"))
                        else:
                            last["question"]=q
                            last.pop("business_impact",None)
                            last["corrective_action_plan"]=a
                            last["response"]="Here are the evidence-backed review steps for the current analysis. Nothing has been approved or executed."
                        t=copy.deepcopy(last)
            else:
                t=self._message(q,"Ask Show corrective action plan for the current verified scope. Run an approved analysis first for another scope; no extra filter was silently removed.","action_scope")
            panel.require(self.counters()==before,"Action proposal or replay unexpectedly executed data")
            return t

def start_controller(root,config):
    return CorrectiveActionController(reporting.synthesis.progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    if not t.get("corrective_action_plan"):return impact.render_turn(st,t)
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        p=action_plan(t)
        if p is None or p!=t["corrective_action_plan"] or request(t["question"])!="review":
            st.caption("Action evidence could not be reverified. Run an approved analysis again.")
            return
        st.markdown("**Proposed corrective action plan**")
        rows=summary_rows(p)
        if rows:st.table(rows)
        else:st.write("No evidence-backed corrective action can be proposed from the evaluated records.")
        for s in p["sections"]:
            st.markdown(panel.safe_md("**"+s["title"]+"**"))
            for a in s["actions"]:
                label=("Within-section priority "+str(a["within_scope_rank"])+" · " if a["within_scope_rank"] is not None else "")+a["review"]
                with st.container(border=True):
                    st.markdown(panel.safe_md("**"+label+"**"))
                    st.write(a["signal"])
                    st.caption("Suggested review owner: "+a["suggested_role"])
                    for i,step in enumerate(a["steps"],1):st.write(str(i)+". "+step)
                    st.caption("Validation before a decision: "+a["validation"])
            if s["coverage_note"]:st.caption(s["coverage_note"])
            if s["actions"]:st.caption("Evidence still needed: "+s["missing_evidence"])
            st.caption(s["limit"])
            st.caption(s["scope_note"])
        st.caption(p["boundary"])

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question or request a corrective action plan after a verified analysis.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 22 Cell 6, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
