"""Evidence-grounded business impact assessment, with explicit conditional arithmetic."""
import copy
from decimal import Decimal, localcontext, ROUND_HALF_UP
import root_cause_assistant as rca
import relevance_panel as panel
import scope_assistant as scope
import memory_assistant as memory
import fact_assistant as facts
import response_assistant as response

reporting=rca.reporting
workflow=rca.workflow
exceptions=rca.exceptions
monitoring=rca.monitoring
PLAN={"plan business impact review","plan a business impact review"}
ASSESS={"show business impact","assess business impact","show business impact assessment",
        "what is the business impact","how does this affect the business","what is the impact of these findings"}
BOUNDARY=("Exposure is not realized business loss. These independent planning, modeled logistics and observed event populations "
          "cannot be added or causally linked. Actual service, cost, revenue and feasibility impacts are not established.")
NEEDS={
    rca.CAP:"Matched resource-period load, available capacity, alternative capacity costs and feasible operating constraints.",
    rca.WEEK:"Matched stage-week capacity and load, feasible resource allocations and approved incremental costs.",
    rca.STOCK:"Matched item/store demand, inventory, replenishment, realized sales and cost or margin per unit.",
    rca.DEMAND:"Actual comparable sales or orders, forecast error by week and matched item/store inventory and margins.",
    rca.VAR:"Matched contract and shipment observations, service obligations, volume and incremental cost by scenario.",
    rca.EVENT:"Approved service-window definitions, eligible event-level target comparisons, shipment outcomes and attributable costs.",
}

def request(q):
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    n=scope.norm(q)
    return "plan" if n in PLAN else "assess" if n in ASSESS else None

def cue(q):
    if not isinstance(q,str):return False
    n=scope.norm(q)
    return any(n.startswith(a+" ") or n.startswith(a+";") for a in PLAN|ASSESS)

def conditional_load_reduction(v):
    """A mathematical sensitivity at fixed modeled capacity, not a plan.
    For an exact utilization v > 100%, v = 100*load/capacity.
    Fraction of current modeled load above available capacity = (v-100)/v.
    No actual capacity or units are inferred from the percentage.
    """
    if not isinstance(v,Decimal) or not v.is_finite() or v<=100:return None
    with localcontext() as ctx:
        ctx.prec=max(64,len(v.as_tuple().digits)+20)
        return format(((v-100)/v*100).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP),"f")

def impact_section(g,s,d):
    fields=("component","section","tool_key","title","context","population","displayed_rows","returned_rows")
    entry={k:copy.deepcopy(g[k]) for k in fields}
    k=g["tool_key"]
    entry.update(scope_note=response.scope_note(g),state="Impact not quantified",area="Other business topic",
        exposures=[],conditional_sensitivity=[],coverage=None,
        missing_evidence=NEEDS.get(k,"A reviewed, matched impact measure and verified business outcomes for this source."),
        limit="No reviewed impact calculation is available for this source.")
    rule=s.get("rule_id")
    if rule is not None:
        entry["coverage"]={x:s[x] for x in ("evaluated","unavailable","not_shown")}
        entry["coverage"]["breaches"]=len(s["exceptions"])
        valid_rule=next(r for r in monitoring.RULES if r["id"]==rule)
        if k!=valid_rule["tool"]:return None
        entry["area"]="Capacity exposure" if k in {rca.CAP,rca.WEEK} else "Inventory exposure"
        entry["limit"]=("Modeled utilization is not realized throughput loss; no overtime, rerouting, or capacity change is evaluated."
                        if k in {rca.CAP,rca.WEEK} else
                        "Projected shortage is not realized stockout, lost sales, or lost revenue. Store/risk records may overlap; no sum is calculated.")
        entry["state"]=("Modeled exposure identified" if s["exceptions"] else
                        "No breach in evaluated shown records" if s["evaluated"] else "No evaluable records")
        allowed={c["fact_id"]:c for c in g["facts"]}
        # Keep each breached row independent. The approved exception layer
        # already compares exact, unrounded values and orders within source.
        for e in s["exceptions"]:
            if len(e["dependencies"])!=1:return None
            c=allowed.get(e["dependencies"][0])
            if c is None or c["column"]!=valid_rule["metric"] or c["row_number"]!=e["row_number"]:return None
            v=monitoring.valid_metric(c,valid_rule)
            if v is None or format(v,"f")!=e["value"]:return None
            expected=Decimal(valid_rule["threshold"])
            if not v>expected:return None
            label=e["identity"]
            if k in {rca.CAP,rca.WEEK}:
                msg=f"{label}: modeled utilization {e['value']}%; {e['excess']} percentage points above the 100% review benchmark."
                r=conditional_load_reduction(v)
                if r is None:return None
                entry["conditional_sensitivity"].append(dict(record=label,source_value=e["value"],source_unit="%",
                    reduction_pct_of_current_modeled_load=r,dependencies=[c["fact_id"]]))
            else:
                msg=f"{label}: {e['value']} units of projected shortage in this shown record."
            entry["exposures"].append(response.line(msg,[c]))
    elif k==rca.DEMAND:
        entry.update(area="Demand planning",limit="Forecast pattern is not actual realized demand, missed sales, or a shortage.")
        if d["state"]=="Verified forecast pattern":
            entry.update(state="Forecast pattern described",exposures=copy.deepcopy(d["findings"]))
        else:entry["state"]="Insufficient comparable forecast evidence"
    elif k==rca.VAR:
        entry.update(area="Modeled transportation variability",
            limit="Modeled transit standard deviation is not delay duration, probability of service failure, or transportation cost.")
        if d["state"]=="Modeled variability finding":
            entry.update(state="Modeled variability described",exposures=copy.deepcopy(d["findings"]))
        else:entry["state"]="Insufficient comparable modeled transit evidence"
    elif k==rca.EVENT:
        entry.update(area="Observed event timing",
            limit="Elapsed time alone does not establish missed pickup/delivery commitments, OTIF, or an SLA breach.")
        if d["state"]=="Observed elapsed-time finding":
            entry.update(state="Observed timing described",exposures=copy.deepcopy(d["findings"]))
        else:entry["state"]="Insufficient comparable elapsed-time evidence"
    allowed={c["fact_id"] for c in g["facts"]}
    if any(not f["dependencies"] or not set(f["dependencies"])<=allowed for f in entry["exposures"]+entry["conditional_sensitivity"]):return None
    return entry

def impact_plan(t):
    try:
        if t.get("status")!="Memory" or t.get("recommendations") or t.get("decision_support"):return None
        groups=memory.verified_groups(t)
        if not groups or not all(rca.insights.population_ok(g) for g in groups):return None
        review=exceptions.exception_report(t);diagnostic=rca.diagnostic_plan(t)
        if review is None or diagnostic is None or len(groups)!=len(review["sections"]) or len(groups)!=len(diagnostic["sections"]):return None
        if diagnostic["evidence_fingerprint"]!=memory.fingerprint(groups):return None
        sections=[]
        identity=("component","section","tool_key","population","context","displayed_rows","returned_rows")
        for g,s,d in zip(groups,review["sections"],diagnostic["sections"]):
            if any(g[x]!=s[x] or g[x]!=d[x] for x in identity):return None
            section=impact_section(g,s,d)
            if section is None:return None
            sections.append(section)
        return dict(sections=sections,boundary=BOUNDARY,evidence_fingerprint=memory.fingerprint(groups),
            realized_financial_impact="Not established",realized_service_impact="Not established")
    except (KeyError,ValueError,TypeError,ArithmeticError,AttributeError,AssertionError,StopIteration,IndexError):return None

def summary_rows(p):
    rows=[]
    for s in p["sections"]:
        c=s["coverage"]
        rows.append({"Business area":s["area"],"Scope":panel.scope_text(s["context"]) if s["context"] else "Fixed planning snapshot",
            "Assessment":s["state"],"Threshold breaches / evaluated":f"{c['breaches']} / {c['evaluated']}" if c is not None else "Not configured",
            "Shown / returned":f"{s['displayed_rows']} / {s['returned_rows']}"})
    return rows

class ImpactController(rca.RootCauseController):
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            mode=request(q)
            if mode is None and not cue(q):return super().ask(q)
            if not self.scope._policy(q):return super().ask(q)
            before=self.counters()
            if mode=="plan":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending():
                    t=self._message(q,"Complete or cancel the pending review first.","impact_pending")
                elif not self.scope._policy("Plan root cause review"):
                    t=self._message(q,"The approved planning review cannot be authorized.","impact_unavailable")
                else:
                    t=super().ask("Plan root cause review")
                    panel.require(self.turns[-1]==t,"Impact proposal history mismatch")
                    last=self.turns[-1]
                    if t["status"]=="Clarification" and t.get("rca_proposed") is True and rca.review_contract(self.pending_workflow) and t.get("workflow_proposal")==self.pending_workflow:
                        last["question"]=q
                        last["impact_proposed"]=True
                        last["response"]+="\n\nAfter Run workflow, ask Show business impact to assess the separate planning exposures."
                        t=copy.deepcopy(last)
                    elif t["status"] not in {"Blocked","Failed"}:
                        self._forget_workflow_context()
                        last.clear();last.update(panel.dialogue_view(q,"The exact approved planning review could not be prepared.","impact_unavailable",status="Clarification"))
                        t=copy.deepcopy(last)
            elif mode=="assess":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending() or not self._has_anchor():
                    t=self._message(q,"First complete a verified analysis or confirmed workflow. Try Plan business impact review, then Run workflow. I will not use unrelated older results.","impact_missing")
                elif not self.scope._policy("Show root cause analysis"):
                    t=self._message(q,"The current evidence cannot be reverified.","impact_missing")
                else:
                    t=super().ask("Show root cause analysis")
                    panel.require(self.turns[-1]==t,"Impact replay history mismatch")
                    last=self.turns[-1]
                    if t["status"] not in {"Blocked","Failed"}:
                        d=rca.diagnostic_plan(last)
                        p=impact_plan(last) if d is not None and d==t.get("root_cause_analysis") else None
                        if p is None:
                            last.clear();last.update(panel.dialogue_view(q,"No complete verified evidence is available for this impact review.","impact_missing",status="Clarification"))
                        else:
                            last["question"]=q
                            last.pop("root_cause_analysis",None)
                            last["business_impact"]=p
                            last["response"]="Here is the business impact assessment for the verified analysis. Modeled exposure does not establish realized loss."
                        t=copy.deepcopy(last)
            else:
                t=self._message(q,"Assess the current verified scope with Show business impact. For another scope, run its approved analysis first. No extra filter was silently removed.","impact_scope")
            panel.require(self.counters()==before,"Impact proposal or replay unexpectedly executed data")
            return t

def start_controller(root,config):
    return ImpactController(reporting.synthesis.progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    if not t.get("business_impact"):return rca.render_turn(st,t)
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        p=impact_plan(t)
        if p is None or p!=t["business_impact"] or request(t["question"])!="assess":
            st.caption("Impact evidence could not be reverified. Run an approved analysis again.")
            return
        st.markdown("**Business impact assessment**")
        st.table(summary_rows(p))
        for s in p["sections"]:
            st.markdown(panel.safe_md("**"+s["title"]+"**"))
            for f in s["exposures"]:st.write(f["text"])
            if not s["exposures"]:st.caption(s["state"]+".")
            if s["conditional_sensitivity"]:
                st.markdown("**Fixed-capacity sensitivity — mathematical illustration**")
                st.table([{"Record":x["record"],"Modeled utilization":x["source_value"]+"%","Load reduction to reach 100%":x["reduction_pct_of_current_modeled_load"]+"%"} for x in s["conditional_sensitivity"]])
                st.caption("Percent of current modeled load, rounded to two decimals, assuming unchanged capacity. Not an approved reduction, feasible operating plan, or recommendation.")
            st.caption(s["limit"])
            if s["coverage"] is not None:
                c=s["coverage"];st.caption(f"{c['evaluated']} evaluated · {c['unavailable']} unavailable · {c['not_shown']} returned but not shown.")
            st.caption("Evidence needed to quantify realized impact: "+s["missing_evidence"])
            st.caption(s["scope_note"])
        st.caption(p["boundary"])

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question or assess the impact of verified findings.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 22 Cell 5, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
