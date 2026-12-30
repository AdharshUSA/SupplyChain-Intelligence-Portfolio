"""Reviewed, session-only, explicitly confirmed read-only analysis workflows."""
import copy
from uuid import uuid4
import relevance_panel as panel
import scope_assistant as scope
import cross_assistant as cross
import reasoning_assistant as reasoning
import decision_assistant as decision

GOALS={
    "plan supply chain readiness review":"Assess supply chain planning readiness",
    "create a workflow to assess supply chain planning readiness":"Assess supply chain planning readiness",
    "plan demand and capacity review":"Can we meet projected demand?",
    "plan pickup and delivery comparison":"Compare pickup and delivery elapsed time",
    "plan baseline and severe stress transit comparison":"Compare baseline and severe stress transit variability",
}
COMMANDS={"run workflow":"run","cancel workflow":"cancel","show workflow plan":"show"}

def intent(q):
    if not isinstance(q,str) or any(c in q for c in ";\n\r"):return None
    n=scope.norm(q)
    if n in GOALS:return ("propose",GOALS[n])
    if n in COMMANDS:return (COMMANDS[n],None)
    return None

def tasks_for(goal):
    panel.require(goal in GOALS.values(),"Unreviewed workflow")
    req=reasoning.request(goal)
    tasks=cross.parse_workflow(req[1] if req and req[0]=="fresh" else goal)
    panel.require(tasks and 2<=len(tasks)<=3,"Invalid workflow")
    return tasks

def requirements(plan):
    panel.require(2<=len(plan)<=3,"Invalid workflow length")
    sig=[(x["key"],panel.context_key(x["context"])) for x in plan]
    panel.require(len(sig)==len(set(sig)) and all(x["key"] in cross.LABELS for x in plan),"Duplicate or unapproved task")
    l=sum(x["key"].startswith("legacy:") for x in plan)
    g=sum(x["key"].startswith("logistics:") for x in plan)
    panel.require(l+g==len(plan),"Unexpected domain")
    return (l,g,0,0)

def proposal_text(p):
    out=["Review the proposed analysis: "+p["goal"].rstrip("?."),""]
    for i,x in enumerate(p["plan"],1):
        out.append(f"{i}. {cross.LABELS[x['key']]} — {panel.scope_text(x['context'])}")
    out.extend(["","Each step uses its own approved scope and units. This is a read-only plan; no analytical query has run.",
                "Type Run workflow to begin, Show workflow plan to review it again, or Cancel workflow to discard it."])
    return "\n".join(out)

def matches(t,plan):
    cs=t.get("components",[])
    return t.get("status")=="Answered" and t.get("cross_domain") is True and len(cs)==len(plan) and all(
        c["key"]==x["key"] and c["turn"]["context"]==x["context"] and c["turn"]["status"]=="Answered" for c,x in zip(cs,plan))

class WorkflowController(decision.DecisionController):
    def __init__(self,base):
        super().__init__(base)
        self.pending_workflow=None
    def _forget_workflow_context(self):
        self.pending_workflow=None
        self._clear_single();self._reset()
        self.entity_pending=None;self.focus=None
    def _message(self,q,message,kind,status="Clarification",proposal=None):
        v=panel.dialogue_view(q,message,kind,status=status)
        if proposal is not None:v["workflow_proposal"]=copy.deepcopy(proposal)
        return self.core._save(v)
    def _propose(self,q,goal):
        self._forget_workflow_context()
        before=self.counters()
        tasks=tasks_for(goal)
        try:plan,message=cross.preflight(self.scope,tasks) if self.scope._policy(goal) else (None,"The workflow could not be authorized.")
        except Exception:plan,message=None,"The workflow scope could not be verified."
        panel.require(self.counters()==before,"Proposal unexpectedly executed analysis")
        if plan is None:return self._message(q,message or "No approved workflow is available.","workflow_unavailable")
        requirements(plan)
        p=dict(id=uuid4().hex,goal=goal,plan=copy.deepcopy(plan))
        self.pending_workflow=copy.deepcopy(p)
        return self._message(q,proposal_text(p),"workflow_proposed",proposal=p)
    def _run_workflow(self,q):
        p=copy.deepcopy(self.pending_workflow)
        if p is None:return self._message(q,"No workflow is awaiting confirmation. Ask me to plan a supply chain readiness review first.","workflow_missing")
        self.pending_workflow=None
        before=self.counters()
        try:plan,_=cross.preflight(self.scope,tasks_for(p["goal"])) if self.scope._policy(p["goal"]) else (None,None)
        except Exception:plan=None
        panel.require(self.counters()==before,"Revalidation unexpectedly executed analysis")
        if plan!=p["plan"]:
            self._forget_workflow_context()
            return self._message(q,"The approved scope has changed or could not be verified. Please propose the workflow again. No analytical query was run.","workflow_changed")
        expected=requirements(plan)
        t=super().ask(p["goal"])
        delta=tuple(a-b for a,b in zip(self.counters(),before))
        panel.require(self.turns[-1]==t,"Workflow history mismatch")
        if t["status"]=="Answered":
            panel.require(delta==expected and matches(t,plan),"Workflow result does not match confirmed plan")
        else:
            panel.require(all(0<=a<=b for a,b in zip(delta,expected)),"Unexpected incomplete execution accounting")
            self._forget_workflow_context()
        last=self.turns[-1]
        last["question"]=q
        last["workflow_execution"]=dict(id=p["id"],goal=p["goal"],completed=t["status"]=="Answered",
            steps_confirmed=len(plan),legacy_attempts=delta[0],logistics_attempts=delta[1],model_attempts=delta[2])
        return copy.deepcopy(last)
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not self.scope._policy(q):
                self._forget_workflow_context()
                return super().ask(q)
            f=intent(q)
            if f:
                mode,goal=f
                if mode=="propose":return self._propose(q,goal)
                if mode=="run":return self._run_workflow(q)
                if mode=="cancel":
                    self.pending_workflow=None
                    return self._message(q,"The pending workflow has been cancelled. No new analytical query was run.","workflow_cancelled","Conversation")
                if mode=="show":
                    p=self.pending_workflow
                    return self._message(q,proposal_text(p) if p else "No workflow is awaiting confirmation.","workflow_review",proposal=p)
            if self.pending_workflow is not None:
                return self._message(q,"A workflow is awaiting confirmation. Type Run workflow or Cancel workflow before starting another analysis.","workflow_pending")
            # Unknown explicit planning requests do not silently run a workflow.
            n=scope.norm(q)
            if n.startswith(("plan ","create a workflow","run workflow","cancel workflow","show workflow plan")):
                return self._message(q,"I can plan a supply chain readiness review, demand and capacity review, pickup and delivery comparison, or baseline and severe stress transit comparison. Please choose a supported workflow.","workflow_unsupported")
            return super().ask(q)
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:
            if self.pending_workflow is not None:
                return self._message("Analyze selected scope","Please run or cancel the pending workflow before starting a scoped analysis.","workflow_pending")
            return super().analyze_scope(tid,key,offset)
    def close(self):
        with self.lock:
            self.pending_workflow=None
            return super().close()

def start_controller(root,config):return WorkflowController(decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    if "workflow_proposal" in t:
        with st.chat_message("user"):st.text(t["question"])
        with st.chat_message("assistant"):
            p=t["workflow_proposal"]
            st.markdown("**Proposed read-only workflow**")
            st.text(p["goal"])
            for i,x in enumerate(p["plan"],1):
                st.markdown(f"**{i}. {panel.safe_md(cross.LABELS[x['key']])}**")
                st.caption(panel.scope_text(x["context"]))
            st.caption("No analytical queries have run. Each step uses its own scope and units.")
            st.markdown("Type **Run workflow** or **Cancel workflow**.")
    else:
        decision.render_turn(st,t)

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question or plan a read-only workflow. Recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 21 Cell 1, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
