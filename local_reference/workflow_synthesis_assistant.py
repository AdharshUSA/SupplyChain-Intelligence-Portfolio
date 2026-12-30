"""Executive workflow synthesis from accepted public facts; no new tools, reads or model calls."""
import copy
import workflow_progress_assistant as progress
import workflow_assistant as workflow
import relevance_panel as panel
import scope_assistant as scope
import cross_assistant as cross
import memory_assistant as memory
import reasoning_assistant as reasoning
import response_assistant as response
import fact_assistant as facts
import chart_assistant as chart

SUMMARY_REQUESTS={"summarize the workflow","show workflow summary","give me a workflow executive summary","what did the workflow find","what is the workflow conclusion","summarize this workflow","give me an executive summary of the workflow","what are the workflow findings"}
def summary_request(q):
    return isinstance(q,str) and not any(c in q for c in ";\n\r") and scope.norm(q) in SUMMARY_REQUESTS

def signatures(components):
    return [dict(key=c["key"],context=copy.deepcopy(c["turn"]["context"])) for c in components]

def anchor_from(t):
    """Only a completed, explicitly confirmed workflow can become a summary anchor."""
    try:
        if t.get("status")!="Answered" or not t.get("cross_domain") or t.get("cross_mode")!="answer":return None
        execution=t["workflow_execution"];trace=t["workflow_progress"];cs=t["components"]
        if execution["completed"] is not True or trace["status"]!="Completed" or execution["id"]!=trace["id"] or not 2<=len(cs)<=3:return None
        if execution["steps_confirmed"]!=len(cs) or len(trace["steps"])!=len(cs):return None
        sig=signatures(cs)
        if any(c["turn"]["status"]!="Answered" or c["turn"].get("recommendations") for c in cs):return None
        if any(s["number"]!=i or s["key"]!=p["key"] or s["context"]!=p["context"] or s["state"]!="Verified" for i,(s,p) in enumerate(zip(trace["steps"],sig),1)):return None
        if not isinstance(t.get("cross_analysis_id"),str) or not t["cross_analysis_id"] or not isinstance(execution["id"],str):return None
        groups=memory.verified_groups(t)
        if not groups or {g["component"] for g in groups}!=set(range(1,len(cs)+1)):return None
        return dict(workflow_id=execution["id"],analysis_id=t["cross_analysis_id"],steps=sig,fingerprint=memory.fingerprint(groups))
    except (ValueError,KeyError,TypeError,AttributeError):return None

def current_anchor(a,last):
    try:
        return bool(a and last and a["analysis_id"]==last["id"] and a["steps"]==[dict(key=p["key"],context=p["context"]) for p in last["plan"]])
    except (ValueError,KeyError,TypeError,AttributeError):return False

def synthesis(t,a):
    """Computable summary. Every displayed numerical statement has verified fact dependencies."""
    try:
        if not a or t.get("status") not in {"Answered","Memory"} or not t.get("cross_domain") or t.get("recommendations") or t.get("decision_support"):return None
        if t["status"]=="Answered" and anchor_from(t)!=a:return None
        if t["status"]=="Memory" and t.get("cross_mode")!="summary":return None
        comps=t["components"]
        if t["cross_analysis_id"]!=a["analysis_id"] or signatures(comps)!=a["steps"]:return None
        if not 2<=len(comps)<=3 or any(c["turn"]["status"]!="Answered" or c["turn"].get("recommendations") for c in comps):return None
        gs=memory.verified_groups(t)
        if not gs or memory.fingerprint(gs)!=a["fingerprint"] or {g["component"] for g in gs}!=set(range(1,len(comps)+1)):return None
        allowed={f["fact_id"] for g in gs for f in g["facts"]}
        if not allowed or len(allowed)!=sum(len(g["facts"]) for g in gs):return None
        assessment=reasoning.assessment(t)
        if not assessment:return None
        findings=[]
        for i,x in enumerate(a["steps"],1):
            matching=[g for g in gs if g["component"]==i]
            if not matching or any(g["tool_key"]!=x["key"] or g["context"]!=x["context"] for g in matching):return None
            g=matching[0];block=response.build_group(g,"executive")
            st=block["statements"]
            if len(st)!=1 or not st[0]["dependencies"] or not set(st[0]["dependencies"])<={f["fact_id"] for f in g["facts"]}:return None
            findings.append(dict(step=i,label=cross.LABELS[x["key"]],text=st[0]["text"],dependencies=st[0]["dependencies"],scope=block["scope_note"],boundary=block["boundary"],selected_section_count=1,total_sections=len(matching)))
        keys={x["key"] for x in a["steps"]}
        title=assessment["title"]
        takeaway="Independent verified indicators are available; the workflow does not establish a shared cause or a combined network total."
        deps=[]
        cap_groups=[g for g in gs if g["tool_key"]==reasoning.CAPACITY]
        if len(cap_groups)==1:
            xs=memory.ranked(cap_groups[0])
            if xs:
                over=any(facts.exact_value(c)>100 for c in xs)
                deps=[c["fact_id"] for c in xs]
                takeaway=("Potential capacity constraints are visible among the shown planning resources." if over else
                          "No modeled overload is identified among the comparable shown resources.")
                if reasoning.DEMAND in keys:takeaway+=" Demand fulfillment feasibility remains unverified."
                elif reasoning.VAR in keys:takeaway+=" The separate modeled transit results do not establish a relationship to these constraints."
                elif reasoning.STOCK in keys:takeaway+=" Separate projected inventory exposure does not establish a causal relationship."
                else:takeaway+=" Actual service performance and network-wide readiness remain unverified."
        compare=[c for c in assessment["claims"] if c["kind"] in {"observed_statistic_difference","matched_scenario_difference"}]
        if keys=={reasoning.EVENT}:
            takeaway="Comparable elapsed-time statistics are available for distinct observed event populations." if compare else "The two observed event populations are described separately; no qualifying paired statistic is available."
            deps=compare[0]["dependencies"] if compare else []
        elif keys=={reasoning.VAR}:
            takeaway="Matched shown contract records support a modeled scenario comparison." if compare else "The shown modeled scenarios have no qualifying matched contract comparison."
            deps=compare[0]["dependencies"] if compare else []
        # Include only reviewed like-for-like comparisons, explicitly scoped;
        # never manufacture a cross-domain total or probability.
        claims=copy.deepcopy(compare[:2])
        if not deps:deps=list(dict.fromkeys(d for f in findings for d in f["dependencies"]))
        if not deps or not set(deps)<=allowed or any(not c["dependencies"] or not set(c["dependencies"])<=allowed for c in claims):return None
        return dict(workflow_id=a["workflow_id"],analysis_id=a["analysis_id"],title=title,takeaway=takeaway,takeaway_dependencies=deps,findings=findings,comparisons=claims,limits=assessment["limits"],reused=t["status"]=="Memory")
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):return None

class SynthesisWorkflowController(progress.ProgressWorkflowController):
    def __init__(self,base):
        super().__init__(base);self.synthesis_anchor=None
    def _forget_workflow_context(self):
        self.synthesis_anchor=None
        return super()._forget_workflow_context()
    def _run_workflow(self,q):
        self.synthesis_anchor=None
        t=super()._run_workflow(q)
        after=self.counters()
        a=anchor_from(t)
        p=synthesis(t,a) if current_anchor(a,self.last) else None
        if p:
            panel.require(self.turns[-1]==t,"Synthesis workflow history mismatch")
            self.synthesis_anchor=copy.deepcopy(a)
            self.turns[-1]["workflow_synthesis"]=dict(anchor=copy.deepcopy(a),brief=p)
            t=copy.deepcopy(self.turns[-1])
        panel.require(self.counters()==after,"Synthesis performed new execution")
        return t
    def ask(self,q):
        with self.lock:
            contextual=response.style_request(q)=="executive" and current_anchor(self.synthesis_anchor,self.last) and self.pending_workflow is None and self.draft is None
            if not (summary_request(q) or contextual):
                t=super().ask(q)
                if not t.get("workflow_synthesis") and (not current_anchor(self.synthesis_anchor,self.last) or t["status"] not in {"Conversation","Memory"}):
                    self.synthesis_anchor=None
                return t
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not self.scope._policy(q):
                self.synthesis_anchor=None
                return super().ask(q)
            before=self.counters();a=copy.deepcopy(self.synthesis_anchor)
            canonical="What can we conclude from these findings?"
            if self.pending_workflow is not None or self.draft is not None or self.pending is not None or not current_anchor(a,self.last) or not self.scope._policy(canonical):
                self.synthesis_anchor=None
                t=self._message(q,"Complete a confirmed workflow first. I cannot summarize an unresolved plan or unrelated earlier analysis.","workflow_synthesis_unavailable")
            else:
                t=super().ask(canonical)
                p=synthesis(t,a)
                panel.require(self.turns[-1]==t,"Synthesis replay history mismatch")
                last=self.turns[-1]
                if p is None:
                    self.synthesis_anchor=None
                    if t["status"] not in {"Blocked","Failed"}:
                        last.clear();last.update(panel.dialogue_view(q,"The previous workflow evidence could not be reverified. Please run a new workflow before requesting a summary.","workflow_synthesis_unavailable",status="Clarification"))
                else:
                    last["question"]=q
                    last["workflow_synthesis"]=dict(anchor=a,brief=p)
                    last["response"]="Executive workflow summary based on reverified prior evidence."
                t=copy.deepcopy(last)
            panel.require(self.counters()==before,"Workflow summary unexpectedly executed analysis")
            return t
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:
            self.synthesis_anchor=None
            return super().analyze_scope(tid,key,offset)
    def close(self):
        with self.lock:
            self.synthesis_anchor=None
            return super().close()

def start_controller(root,config):
    return SynthesisWorkflowController(progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    bundle=t.get("workflow_synthesis")
    if not bundle or synthesis(t,bundle["anchor"])!=bundle["brief"]:return progress.render_turn(st,t)
    p=bundle["brief"]
    import pandas as pd
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        st.markdown("**Executive workflow summary**")
        st.markdown("**"+panel.safe_md(p["title"])+"**")
        st.markdown(panel.safe_md(p["takeaway"]),unsafe_allow_html=False)
        if p["reused"]:st.caption("Based on the previous verified workflow. No new analytical query was run.")
        for item in p["findings"]:
            st.markdown(f"**Step {item['step']}: {panel.safe_md(item['label'])}**")
            st.markdown(panel.safe_md(item["text"]),unsafe_allow_html=False)
            st.caption(item["scope"]+" "+item["boundary"])
            if item["total_sections"]>1:st.caption("Selected finding from one verified section; additional sections remain in the original workflow result.")
        if p["comparisons"]:
            st.markdown("**Comparable findings**")
            for c in p["comparisons"]:st.markdown("- "+panel.safe_md(c["text"]),unsafe_allow_html=False)
        st.markdown("**Business interpretation**")
        st.markdown(panel.safe_md(p["limits"]),unsafe_allow_html=False)
        if not p["reused"]:
            for c in t["components"]:
                v=c["turn"];display=panel.business_presentation(v)
                if display:
                    for b in display["blocks"]:
                        st.markdown("**"+panel.safe_md(b["title"])+"**",unsafe_allow_html=False)
                        st.dataframe(pd.DataFrame(b["rows"]).fillna("Not in evidence"),hide_index=True,width="stretch")
                        if b.get("note"):st.caption(b["note"])
                else:st.markdown(panel.safe_md(panel.hide_refs(v["response"],v["citations"])),unsafe_allow_html=False)
                chart.draw(st,v)
    s=t.get("workflow_progress")
    if s:
        with st.container(border=True):
            st.markdown("**"+progress.progress_heading(s)+"**")
            for step in s["steps"]:
                st.markdown(f"**Step {step['number']}: {panel.safe_md(step['label'])} — {step['state']}**")
                st.caption(panel.scope_text(step["context"]))

render_live=progress.render_live

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question, plan a review of explicit topics, or try: Plan a goal-based review of whether our network can meet projected demand.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 21 Cell 5, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
                if workflow.intent(q)==("run",None) and c.pending_workflow is not None:
                    slot=st.empty()
                    c.progress_notify=lambda s:render_live(st,slot,s)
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
    except Exception:
        try:c.close()
        finally:
            if SESSION_KEY in st.session_state:del st.session_state[SESSION_KEY]
        st.error("The response could not be verified. Start a new local session. No operational action was executed.")
