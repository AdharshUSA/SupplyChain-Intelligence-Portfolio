"""Session-only progress for explicitly confirmed workflows.

The accepted executor remains the only analytical query caller. A temporary
transparent service observer restricts and records its approved calls without
changing either database, routing, model, or evidence-validation layer.
"""
import copy
import semantic_workflow_assistant as semantic
import composed_workflow_assistant as composed
import workflow_assistant as workflow
import cross_assistant as cross
import relevance_panel as panel

def expected_read(step):
    return (1,0,0,0) if step["key"].startswith("legacy:") else (0,1,0,0)

def diff(a,b):
    return tuple(y-x for x,y in zip(a,b))

class ProgressTrace:
    def __init__(self,proposal,notify=None):
        workflow.requirements(proposal["plan"])
        self.plan=copy.deepcopy(proposal["plan"]);self.id=proposal["id"]
        self.steps=[dict(number=i+1,key=x["key"],label=cross.LABELS[x["key"]],context=copy.deepcopy(x["context"]),state="Waiting",counts=(0,0,0,0)) for i,x in enumerate(self.plan)]
        self.result="Running";self.notify=notify
    def snapshot(self):
        # Only reviewed step metadata and observed states; never raw model or SQL text.
        return dict(id=self.id,status=self.result,steps=[{k:copy.deepcopy(v) for k,v in s.items() if k!="counts"} for s in self.steps])
    def publish(self):
        if self.notify is not None:
            # A presentation error must not change the analytical execution.
            try:self.notify(self.snapshot())
            except Exception:pass
    def start(self,question,submit,context):
        i=next((i for i,s in enumerate(self.steps) if s["state"]=="Waiting"),None)
        panel.require(i is not None and all(s["state"]=="Returned" for s in self.steps[:i]),"Unexpected additional workflow call")
        x=self.plan[i]
        panel.require(submit is False and question==x["question"] and (context if context is not None else {})==x["context"],"Analytical call did not match the confirmed workflow")
        self.steps[i]["state"]="Running";self.publish()
        return i
    def end(self,i,delta,returned):
        s=self.steps[i]
        panel.require(s["state"]=="Running","Unexpected step completion")
        s["counts"]=delta
        s["state"]="Returned" if returned and delta==expected_read(self.plan[i]) else "Failed"
        self.publish()
    def finalize(self,t,delta):
        # Counts come from the real runtime, not the model or user-facing text.
        panel.require(all(sum(s["counts"][i] for s in self.steps)==delta[i] for i in range(4)),"Untracked workflow execution")
        observed=[s["state"] for s in self.steps]
        if t.get("status")=="Answered":
            panel.require(t.get("workflow_execution",{}).get("id")==self.id and workflow.matches(t,self.plan)
                and all(s=="Returned" for s in observed) and delta==workflow.requirements(self.plan),"Verified workflow progress mismatch")
        if t.get("status") in {"Answered","Partial Evidence"} and t.get("components"):
            components=t["components"]
            panel.require(t.get("workflow_execution",{}).get("id")==self.id and len(components)==len(self.plan) and all(s=="Returned" for s in observed),"Incomplete component trace")
            for i,(c,p) in enumerate(zip(components,self.plan)):
                status=c["turn"]["status"]
                panel.require(c["key"]==p["key"] and c["turn"]["context"]==p["context"] and status in {"Answered","Partial Evidence","No Evidence"},"Step evidence does not match confirmed scope")
                self.steps[i]["state"]={"Answered":"Verified","Partial Evidence":"Partial evidence","No Evidence":"No evidence"}[status]
        else:
            # A returned response is not itself verified evidence. If the parent
            # withholds the report, do not mark earlier returned steps verified.
            for s in self.steps:
                if s["state"]=="Returned":s["state"]="Withheld"
                elif s["state"]=="Waiting":s["state"]="Not run"
                elif s["state"]=="Running":s["state"]="Failed"
        self.result="Completed" if t.get("status")=="Answered" else ("Not started" if not any(delta) and all(s=="Waiting" for s in observed) else "Incomplete")
        if self.result!="Completed":
            panel.require(t.get("status")!="Answered","Unverified workflow marked complete")
        self.publish()
        return self.snapshot()

class ObservedService:
    """Observe only service.ask; delegate all other accepted runtime behavior."""
    def __init__(self,service,trace,counters):
        self.service=service;self.trace=trace;self.counters=counters
    def __getattr__(self,name):return getattr(self.service,name)
    def ask(self,question,submit_for_review=False,context=None):
        i=self.trace.start(question,submit_for_review,context)
        before=self.counters()
        try:
            result=self.service.ask(question,submit_for_review=submit_for_review,context=context)
        except Exception:
            self.trace.end(i,diff(before,self.counters()),False)
            raise
        delta=diff(before,self.counters())
        self.trace.end(i,delta,True)
        panel.require(delta==expected_read(self.trace.plan[i]),"Unexpected analytical execution during workflow step")
        return result

class ProgressWorkflowController(semantic.SemanticWorkflowController):
    def __init__(self,base):
        super().__init__(base)
        self.progress_notify=None
    def _run_workflow(self,q):
        proposal=copy.deepcopy(self.pending_workflow)
        if proposal is None:return super()._run_workflow(q)
        trace=ProgressTrace(proposal,self.progress_notify)
        before=self.counters();real=self.core.service
        trace.publish()
        # Controller's existing reentrant lock is held by ask(). The observer
        # cannot survive this turn, including when verification raises.
        self.core.service=ObservedService(real,trace,self.counters)
        try:
            t=super()._run_workflow(q)
        finally:
            self.core.service=real
        summary=trace.finalize(t,diff(before,self.counters()))
        panel.require(self.turns[-1]==t,"Workflow progress history mismatch")
        self.turns[-1]["workflow_progress"]=summary
        return copy.deepcopy(self.turns[-1])
    def close(self):
        self.progress_notify=None
        return super().close()

def start_controller(root,config):
    return ProgressWorkflowController(composed.workflow.decision.intent.chart.start_controller(root,config))

def progress_heading(summary):
    steps=summary["steps"];n=sum(s["state"]=="Verified" for s in steps)
    return f"Workflow {summary['status'].lower()} — {n} of {len(steps)} steps verified"

def render_turn(st,t):
    semantic.render_turn(st,t)
    s=t.get("workflow_progress")
    if s:
        with st.container(border=True):
            st.markdown("**"+progress_heading(s)+"**")
            for step in s["steps"]:
                st.markdown(f"**Step {step['number']}: {panel.safe_md(step['label'])} — {step['state']}**")
                st.caption(panel.scope_text(step["context"]))
            if s["status"]!="Completed":
                st.caption("The workflow did not complete. Only evidence independently verified by the original analysis is displayed.")

def render_live(st,slot,s):
    with slot.container():
        steps=s["steps"];n=sum(x["state"] in {"Returned","Verified","Partial evidence","No evidence","Failed","Withheld"} for x in steps)
        current=next((x for x in steps if x["state"]=="Running"),None)
        st.progress(n/len(steps))
        if current:st.caption(f"Running step {current['number']} of {len(steps)}: {current['label']}")
        elif s["status"]=="Running":st.caption("Checking approved workflow and returned evidence…")
        else:st.caption(progress_heading(s))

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
                st.error("The assistant could not start. Verify Module 21 Cell 4, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
