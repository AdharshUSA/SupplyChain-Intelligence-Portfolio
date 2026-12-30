"""Prioritized evidence-backed review plan, using only existing approved recommendations.
No new recommendations are invented by a model, and no operational action is executed.
"""
import copy
import relevance_panel as panel
import reasoning_assistant as reasoning
import scope_assistant as scope
import chart_assistant as chart
import fact_assistant as facts
import intent_assistant as intent

# Explicit decision-support follow-ups only. Preserve original free-form input
# policy before aliasing; never remove requested entities, scope, or action clauses.
REQUESTS={
    "priority":{"prioritize the recommendations","prioritize recommendations","which recommendations should we prioritize",
                "which should we address first","what should we prioritize","which issue should we address first",
                "what should we prioritize based on these findings","give me prioritized recommendations"},
    "plan":{"give me a decision support plan","give me a decision support plan for these findings","give me an action plan based on these findings",
            "what is the recommended review plan","what are the recommended next steps"},
    "checks":{"what should we check before making a decision","what should we validate before deciding",
              "what do we need to validate before acting","what are the predecision checks"},
    "why":{"why are these the priorities","why is this a priority","why should we prioritize those issues"},
}
CANONICAL="What actions should we take based on those findings?"
RULES={
    "DEMAND_WEEK_REVIEW":{"legacy:weekly_demand_plan"},
    "DEMAND_MIX_REVIEW":{"legacy:demand_by_category","legacy:demand_by_store","legacy:highest_demand_products"},
    "STOCKOUT_POSITIVE_REVIEW":{"legacy:stockout_risk_by_store"},
    "STOCKOUT_COVERAGE_REVIEW":{"legacy:stockout_risk_by_store"},
    "CAPACITY_OVERLOAD_REVIEW":{"legacy:capacity_bottlenecks"},
    "CAPACITY_COVERAGE_REVIEW":{"legacy:capacity_bottlenecks"},
    "SUPPLIER_RISK_REVIEW":{"legacy:highest_risk_suppliers","legacy:supplier_lead_time_analysis"},
    "SCENARIO_TRADEOFF_REVIEW":{"legacy:simulation_cost_analysis"},
    "OBSERVED_PROCESS_REVIEW":{scope.FAMILY},
    "MODELED_TRANSIT_REVIEW":{scope.VARIABILITY},
    "TRANSIT_INVENTORY_FEEDBACK_REVIEW":{scope.EXPOSURE},
    "TRANSPORT_CASE_REVIEW":{scope.CASE},
}
FIRST="Review first";VALIDATE="Validate and review"

def request(q):
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    n=scope.norm(q)
    return next((k for k,vals in REQUESTS.items() if n in vals),None)

def advice_turns(t):
    # Fresh analysis, generic clarification and partial results cannot acquire advice.
    if t.get("status")!="Memory":return []
    if t.get("cross_domain"):
        if t.get("cross_mode")!="advice" or not 2<=len(t.get("components",[]))<=3:return []
        comps=t["components"]
        if any(c["turn"]["status"]!="Answered" or c["turn"]["selected_tool_keys"]!=[c["key"]] for c in comps):return []
        return [(i,c["turn"]) for i,c in enumerate(comps,1)]
    return [(1,t)] if t.get("turn_kind")=="replay_advice" else []

def nonempty(s):
    return type(s) is str and bool(s.strip()) and len(s)<=6000

# The upstream session intentionally omits section metadata from a single
# recommendation replay while returning only the cited facts. Reconstruct
# metadata ONLY from its reverified original anchor, never from citation labels
# or a fabricated row count. Cross-domain components already have sections.
SECTION_FIELDS=("title","scope","context","evidence_population","displayed_rows","returned_rows","tool_key")
CITATION_FIELDS=("reference","row_identity","column","value","unit","source_datasets","context","evidence_population","source_fact_id")
ADVICE_FIELDS=("rule_id","title","action","why","proposed_review_owner","predecision_checks","interpretation_boundary","evidence_references","tool_key","context","evidence_population")

def select_fields(rows,fields):
    return [{k:copy.deepcopy(r[k]) for k in fields} for r in rows]

def restore_advice_sections(t,anchor):
    """Bind a filtered replay to the exact original reverified answer."""
    panel.require(t.get("status")=="Memory" and t.get("turn_kind")=="replay_advice" and not t.get("cross_domain"),"Not a single verified recommendation replay")
    panel.require(t.get("reused_evidence_from_turn") is not None and t["reused_evidence_from_turn"]==anchor["turn"],"Recommendation anchor turn mismatch")
    a=anchor["answer"];ad=anchor["advice"];plan=anchor["plan"]
    panel.require(a["status"]=="Answered" and t["selected_tool_keys"]==plan["tool_keys"] and t["context"]==plan["context"],"Recommendation anchor scope or tools differ")
    panel.require(t["source_datasets"]==a["source_datasets"],"Recommendation anchor sources differ")
    expected_recs=select_fields(ad["recommendations"],ADVICE_FIELDS)
    panel.require(t["recommendations"]==expected_recs,"Replayed recommendations differ from reverified originals")
    refs={ref for r in expected_recs for ref in r["evidence_references"]}
    expected_cs=select_fields([c for c in a["citations"] if c["reference"] in refs],CITATION_FIELDS)
    panel.require(t["citations"]==expected_cs and {c["reference"] for c in expected_cs}==refs,"Replayed recommendation facts differ from reverified originals")
    original_sections=select_fields(a["sections"],SECTION_FIELDS)
    panel.require(original_sections and (not t["sections"] or t["sections"]==original_sections),"Recommendation section metadata differs")
    return original_sections

def evidence_for(v,r):
    """Locate the complete original recommendation evidence within one exact section."""
    key=r["tool_key"];rule=r["rule_id"]
    panel.require(key in RULES.get(rule,set()) and key in v["selected_tool_keys"],"Unreviewed recommendation rule")
    panel.require(r["context"]==v["context"],"Recommendation scope differs")
    refs=r["evidence_references"]
    panel.require(type(refs) is list and refs and len(refs)==len(set(refs)) and len(refs)<=20,"Invalid evidence references")
    sections=v.get("decision_sections",v["sections"])
    for i,s in enumerate(sections,1):
        if s["tool_key"]!=key or s["context"]!=r["context"] or s["evidence_population"]!=r["evidence_population"]:continue
        checked=chart.section_citations(v,i,s)
        panel.require(checked is not None,"Recommendation section invalid")
        used=[(row,c) for row,c in checked if c["reference"] in refs]
        if {c["reference"] for _,c in used}!=set(refs):continue
        panel.require(len(used)==len(refs) and len({row for row,_ in used})==1,"Recommendation mixes records")
        cs=[copy.deepcopy(c) for _,c in used]
        panel.require(all(c["row_identity"]==cs[0]["row_identity"] and c["context"]==r["context"] and c["evidence_population"]==r["evidence_population"] for c in cs),"Recommendation population or identity mismatch")
        panel.require(len({c["column"] for c in cs})==len(cs),"Duplicate recommendation metric")
        return i,s,cs
    raise ValueError("Recommendation evidence not in one approved section")

def priority(r,cs):
    # These are review categories, not economic priorities, severity scores,
    # probabilities, dates, or decisions. No comparison of unlike KPIs.
    x={c["column"]:c for c in cs};rule=r["rule_id"];key=r["tool_key"]
    def positive(col):
        d=facts.exact_value(x[col]) if col in x else None
        return d is not None and d>0
    if r["evidence_population"]==facts.LEGACY and key=="legacy:capacity_bottlenecks" and rule=="CAPACITY_OVERLOAD_REVIEW":
        peak=x.get("peak_utilization_pct");weeks=x.get("overloaded_weeks")
        d=facts.exact_value(peak) if peak else None
        w=facts.exact_value(weeks) if weeks else None
        if d is not None and d>100 and facts.pct(peak) and w is not None and w>0 and w==w.to_integral_value() and weeks["unit"] in (None,"weeks","week"):
            return FIRST,"The cited resource has modeled peak load above 100% and reported overloaded weeks.",[peak,weeks]
    if r["evidence_population"]==facts.LEGACY and key=="legacy:stockout_risk_by_store" and rule=="STOCKOUT_POSITIVE_REVIEW" and positive("projected_shortage_units") and x["projected_shortage_units"]["unit"] in (None,"units","unit"):
        c=x["projected_shortage_units"]
        return FIRST,"The cited store-category record shows a positive projected shortage, not an observed stockout.",[c]
    if r["evidence_population"]==facts.MODEL and key==scope.CASE and rule=="TRANSPORT_CASE_REVIEW" and positive("modeled_unserved_allocated_units") and x["modeled_unserved_allocated_units"]["unit"]=="units":
        c=x["modeled_unserved_allocated_units"]
        return FIRST,"The exact modeled case contains positive unserved allocated units; this is not actual unfulfilled demand.",[c]
    # Without reviewed threshold evidence, do not invent risk grades.
    return VALIDATE,"The approved rule identifies an area for review; the shown evidence does not establish a calibrated urgency threshold.",cs

def decision_plan(t,mode="plan"):
    if mode not in {"plan","priority","checks","why"}:return None
    try:
        inputs=advice_turns(t)
        if not inputs:return None
        items=[];seen=set();without=[]
        for component,v in inputs:
            recs=v["recommendations"]
            panel.require(type(recs) is list and len(recs)<=20,"Invalid advice set")
            if not recs:
                without.append(dict(component=component,tools=copy.deepcopy(v["selected_tool_keys"]),context=copy.deepcopy(v["context"])))
            for r in recs:
                panel.require(all(nonempty(r[k]) for k in ("title","action","proposed_review_owner","why","interpretation_boundary")),"Incomplete approved review")
                checks=r["predecision_checks"]
                panel.require(type(checks) is list and 1<=len(checks)<=12 and all(nonempty(c) for c in checks),"Invalid decision checks")
                i,sec,cs=evidence_for(v,r)
                sign=(component,i,r["rule_id"],tuple(sorted(r["evidence_references"])))
                panel.require(sign not in seen,"Duplicate approved recommendation")
                seen.add(sign)
                tier,reason,used=priority(r,cs)
                items.append(dict(component=component,section=i,rule_id=r["rule_id"],tool_key=r["tool_key"],
                    title=r["title"],action=r["action"],owner=r["proposed_review_owner"],checks=copy.deepcopy(checks),
                    scope=copy.deepcopy(r["context"]),population=r["evidence_population"],coverage=f"{sec['displayed_rows']} of {sec['returned_rows']} returned rows shown.",
                    boundary=r["interpretation_boundary"],evidence=cs,priority=tier,priority_reason=reason,
                    priority_dependencies=[f"C{component}/"+c["reference"] for c in used]))
        if not items:return None
        # Stable source order within each review category; independent scopes
        # are never combined into a synthetic rank or common economic priority.
        items.sort(key=lambda i:0 if i["priority"]==FIRST else 1)
        return dict(mode=mode,items=items,without_review_rule=without,
                    boundary="Review first means a verified modeled constraint indicator is present in a cited record. It is not a calibrated severity score, financial impact ranking or operational approval. Items in a review category are not ranked against one another. Validate the underlying evidence and tradeoffs before any decision.",
                    human_review_required=True,operational_execution_allowed=False)
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):return None

def decision_text(p):
    title={"plan":"Decision support plan","priority":"Recommended review priorities","checks":"Predecision validation checklist","why":"Why these items are flagged for review"}[p["mode"]]
    lines=["**"+title+"**","Based on the previous verified analysis. No new analytical query was run.",p["boundary"]]
    return "\n\n".join(lines)

class DecisionController(reasoning.ReasoningController):
    def _attach_decision(self,t,mode):
        if not advice_turns(t):return t
        last=self.turns[-1];panel.require(last==t,"Decision plan history mismatch")
        # A single-turn advice replay has filtered citations and empty sections
        # by design. The original accepted session verifies the exact anchor
        # again without another SQL/model request. Keep its metadata separate
        # from the unmodified public replay response.
        before=self.counters()
        if not t.get("cross_domain") and t.get("recommendations"):
            try:
                anchor=self.core.service.session._verified_last()
                last["decision_sections"]=restore_advice_sections(t,anchor)
            except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError,AssertionError):
                last["decision_support"]=None
                last["decision_mode"]=mode
                last["decision_validation_error"]="Could not bind replay to the exact reverified session anchor."
                panel.require(self.counters()==before,"Recommendation verification unexpectedly executed")
                return copy.deepcopy(last)
        panel.require(self.counters()==before,"Recommendation verification unexpectedly executed")
        p=decision_plan(last,mode)
        # A malformed or unavailable plan cannot be rendered as verified advice.
        last["decision_support"]=p
        last["decision_mode"]=mode
        if p is None:last["decision_validation_error"]="No complete authorized rule and cited evidence section pair."
        return copy.deepcopy(last)
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not self.scope._policy(q):return super().ask(q)
            mode=request(q)
            if mode is None:return self._attach_decision(super().ask(q),"plan")
            before=self.counters()
            if self._has_pending() or not self._has_anchor():
                t=self.core._save(panel.dialogue_view(q,"Please complete a verified analysis and resolve its scope first. I will not recommend actions using earlier unrelated results.","decision_missing",status="Clarification"))
                panel.require(self.counters()==before,"Decision clarification executed a query")
                return t
            if not self.scope._policy(CANONICAL):return super().ask(q)
            t=super().ask(CANONICAL)
            panel.require(self.counters()==before,"Decision replay unexpectedly performed execution")
            if t["status"] in {"Blocked","Failed"}:return t
            last=self.turns[-1];panel.require(last==t,"Decision replay history mismatch")
            last["question"]=q
            return self._attach_decision(copy.deepcopy(last),mode)

def start_controller(root,config):return DecisionController(intent.chart.start_controller(root,config))

def render_turn(st,t):
    if "decision_mode" not in t:return reasoning.render_turn(st,t)
    p=t.get("decision_support")
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        if p is None or decision_plan(t,t["decision_mode"])!=p:
            st.markdown("No validated decision-support suggestion is available for these results. Review the underlying approved analysis first.")
            return
        import pandas as pd
        st.markdown(panel.safe_md(decision_text(p)),unsafe_allow_html=False)
        for tier in (FIRST,VALIDATE):
            selected=[x for x in p["items"] if x["priority"]==tier]
            if not selected:continue
            st.subheader(tier)
            for item in selected:
                with st.container(border=True):
                    st.markdown("**"+panel.safe_md(item["title"])+"**",unsafe_allow_html=False)
                    st.markdown(panel.safe_md(item["priority_reason"]),unsafe_allow_html=False)
                    if p["mode"]!="checks":st.markdown(panel.safe_md(item["action"]),unsafe_allow_html=False)
                    st.caption("Proposed review owner: "+item["owner"]+" · "+panel.scope_text(item["scope"]))
                    rows=panel.make_table(item["evidence"])
                    if rows:st.dataframe(pd.DataFrame(rows).fillna("Not in evidence"),hide_index=True,width="stretch")
                    st.caption(item["coverage"]+" "+item["boundary"])
                    st.markdown("**Before deciding**")
                    for check in item["checks"]:st.markdown("- "+panel.safe_md(check),unsafe_allow_html=False)
        for x in p["without_review_rule"]:
            st.caption("No approved review suggestion for "+", ".join(panel.readable(k.split(":",1)[-1]) for k in x["tools"])+" · "+panel.scope_text(x["context"]))
        st.caption("For human review only. No approval, plan update, dispatch or operational change was executed.")
from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question, request a coordinated assessment, or ask for a prioritized review plan. Recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 20 Cell 7, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
