"""Compose bounded workflows from reviewed topics; resolve explicit scopes before execution."""
import copy,re
from uuid import uuid4
import workflow_assistant as workflow
import relevance_panel as panel
import scope_assistant as scope
import cross_assistant as cross

# Preserve original wording and case-sensitive IDs after removing only a reviewed planning prefix.
PREFIX=r"^(?:please\s+|can you\s+|could you\s+)?(?:plan\b|(?:create|build|design)\s+(?:a\s+)?(?:read-only\s+)?workflow\b)"
VERB=r"^(?:review|analy[sz]e|compare|show|assess|evaluate|plot|visuali[sz]e)\b"

def is_plan_request(q):
    return isinstance(q,str) and re.match(PREFIX,q.strip(),re.I) is not None

def compose_request(q):
    """Invalid or unsupported is never reduced to a smaller plan."""
    if not is_plan_request(q) or any(c in q for c in ";\n\r"):return None
    body=re.sub(PREFIX,"",q.strip(),count=1,flags=re.I).strip().rstrip("?!.")
    body=re.sub(r"^(?:(?:a|an)\s+)?(?:read-only\s+)?(?:workflow|review|analysis|comparison)\s+(?:to|of|for|covering)\s+","",body,count=1,flags=re.I)
    body=re.sub(r"^(?:to|for|covering)\s+","",body,count=1,flags=re.I)
    if not body:return None
    canonical=body if re.match(VERB,body,re.I) else "Review "+body
    tasks=cross.parse_workflow(canonical)
    if not tasks or not 2<=len(tasks)<=3:return None
    return dict(goal=canonical,tasks=copy.deepcopy(tasks))

def revise(tasks,reply):
    """A precise step reference, or one uniquely identifiable scope field."""
    if not isinstance(reply,str) or any(c in reply for c in ";\n\r"):return None
    text=reply.strip().rstrip("?!.")
    m=re.fullmatch(r"step\s+([1-3])\s*:\s*(.+)",text,re.I)
    if m:
        i=int(m.group(1))-1
        if i>=len(tasks):return None
        v=cross.scoped_reply(m.group(2))
        if not v or len(v)!=1 or not set(v)<=set(cross.required_for(tasks[i]["key"]) or []):return None
    else:
        v=cross.scoped_reply(text)
        if not v or len(v)!=1:return None
        field=next(iter(v))
        candidates=[j for j,t in enumerate(tasks) if field in (cross.required_for(t["key"]) or [])]
        missing=[j for j in candidates if field not in tasks[j]["explicit"]]
        possible=missing if missing else candidates
        if len(possible)!=1:return None
        i=possible[0]
    out=copy.deepcopy(tasks);out[i]["explicit"].update(v)
    return out

def draft_description(d):
    lines=["This workflow needs its approved analytical scope confirmed before it can be proposed."]
    for i,t in enumerate(d["tasks"],1):
        required=cross.required_for(t["key"]) or []
        given=panel.scope_text(t["explicit"]) if t["explicit"] else ("Scope not specified" if required else "Fixed approved population")
        lines.append(f"Step {i}: {cross.LABELS[t['key']]} — {given}")
    lines.extend([d["message"],"For an ambiguous choice, specify the step and field, for example Step 2: scenario_id=BASELINE.",
                  "You may review or cancel this draft. No analytical query has run."])
    return "\n\n".join(lines)

class ComposedWorkflowController(workflow.WorkflowController):
    def __init__(self,base):
        super().__init__(base)
        self.draft=None
        self.completed_composed=None
    def _forget_workflow_context(self):
        super()._forget_workflow_context()
        self.draft=None
        self.completed_composed=None
    def _resolve_draft(self,q,goal,tasks):
        before=self.counters()
        try:
            if not self.scope._policy(goal):plan,message=None,"The requested workflow cannot be authorized."
            else:plan,message=cross.preflight(self.scope,tasks)
        except Exception:plan,message=None,"The approved scope or tool metadata could not be verified."
        panel.require(self.counters()==before,"Draft performed an analytical query")
        self.pending_workflow=None
        if plan is None:
            # Only retain an unresolved draft, never an executable plan.
            self.draft=dict(goal=goal,tasks=copy.deepcopy(tasks),message=message or "No approved workflow is available.")
            return self._message(q,draft_description(self.draft),"workflow_scope_required")
        workflow.requirements(plan)
        self.draft=None
        p=dict(id=uuid4().hex,goal=goal,plan=copy.deepcopy(plan),tasks=copy.deepcopy(tasks),source="composed")
        self.pending_workflow=copy.deepcopy(p)
        return self._message(q,workflow.proposal_text(p),"workflow_proposed",proposal=p)
    def _run_workflow(self,q):
        p=copy.deepcopy(self.pending_workflow)
        if not p or p.get("source")!="composed":return super()._run_workflow(q)
        self.pending_workflow=None
        before=self.counters()
        try:plan,_=cross.preflight(self.scope,p["tasks"]) if self.scope._policy(p["goal"]) else (None,None)
        except Exception:plan=None
        panel.require(self.counters()==before,"Pre-execution review performed an analytical query")
        if plan!=p["plan"]:
            self._forget_workflow_context()
            return self._message(q,"The approved scope or tool has changed. Please propose the workflow again. No analytical query was run.","workflow_changed")
        expected=workflow.requirements(plan)
        # Use the existing cross-domain executor, not a new SQL executor or
        # translated free-form query. Exact original tool and scope are rechecked there.
        t=self._run(q,copy.deepcopy(p["tasks"]))
        delta=tuple(a-b for a,b in zip(self.counters(),before))
        panel.require(self.turns[-1]==t,"Workflow result history mismatch")
        if t["status"]=="Answered":
            panel.require(delta==expected and workflow.matches(t,plan),"Confirmed workflow result mismatch")
            t=self._attach_assessment(self._present(self._attach(t)))
            self.completed_composed=dict(analysis_id=self.last["id"],goal=p["goal"])
        else:
            panel.require(all(0<=a<=b for a,b in zip(delta,expected)),"Unexpected incomplete execution accounting")
            self._forget_workflow_context()
        panel.require(self.counters()==tuple(a+b for a,b in zip(before,delta)),"Presentation unexpectedly queried data")
        last=self.turns[-1];panel.require(last==t,"Workflow presentation history mismatch")
        last["workflow_execution"]=dict(id=p["id"],goal=p["goal"],completed=t["status"]=="Answered",
            steps_confirmed=len(plan),legacy_attempts=delta[0],logistics_attempts=delta[1],model_attempts=delta[2])
        return copy.deepcopy(last)
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not self.scope._policy(q):
                # Do not auto-rewrite and reauthorize a rejected request.
                # Preserve the original policy decision and provide a static
                # read-only usage hint; the user must submit a new request.
                before=self.counters()
                self._forget_workflow_context()
                t=super().ask(q)
                if is_plan_request(q) and t["status"]=="Blocked":
                    panel.require(self.counters()==before and self.turns[-1]==t,"Blocked proposal unexpectedly executed")
                    last=self.turns[-1]
                    last["response"]+=" For a read-only analysis, start a new request with Plan a review of followed by two or three approved topics. No workflow was created or run."
                    last["workflow_policy_hint"]=True
                    return copy.deepcopy(last)
                return t
            known=workflow.intent(q)
            if known and known[0]=="propose":
                return super().ask(q)
            if is_plan_request(q):
                self._forget_workflow_context()
                p=compose_request(q)
                if not p:return self._message(q,"Choose two or three distinct approved topics, for example Plan a review of demand, inventory risk, and capacity bottlenecks. I cannot omit an unknown topic or use an arbitrary filter.","workflow_unsupported")
                return self._resolve_draft(q,p["goal"],p["tasks"])
            if self.draft is not None:
                if known and known[0]=="cancel":
                    self._forget_workflow_context()
                    return self._message(q,"The unfinished workflow has been cancelled. No analytical query was run.","workflow_cancelled","Conversation")
                if known and known[0] in {"show","run"}:
                    return self._message(q,draft_description(self.draft),"workflow_scope_required")
                draft=copy.deepcopy(self.draft)
                tasks=revise(draft["tasks"],q)
                if tasks is not None:return self._resolve_draft(q,draft["goal"],tasks)
                return self._message(q,"The draft still needs an exact scope. Enter a reviewed scope value or Step N: field=value, or Cancel workflow. No analytical query has run.","workflow_scope_required")
            # Scope changes after a confirmed composed workflow are new plans,
            # not implicitly executed analytical reruns.
            if (self.completed_composed is not None and self.last is not None
                and self.last["id"]==self.completed_composed["analysis_id"]
                and (cross.scoped_reply(q) is not None or re.match(r"^step\s+\d+\s*:",q.strip(),re.I))):
                tasks=revise(self.last["tasks"],q)
                if tasks is None:return self._message(q,"Specify the intended step and exact scope, or propose a new workflow. No analytical query has run.","workflow_scope_required")
                goal=self.completed_composed["goal"]
                self._forget_workflow_context()
                return self._resolve_draft(q,goal,tasks)
            return super().ask(q)
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:
            if self.draft is not None:return self._message("Analyze selected scope","Complete or cancel the unfinished workflow first; no analytical query has run.","workflow_scope_required")
            return super().analyze_scope(tid,key,offset)
    def close(self):
        with self.lock:
            self.draft=None;self.completed_composed=None
            return super().close()

def start_controller(root,config):return ComposedWorkflowController(workflow.decision.intent.chart.start_controller(root,config))
def render_turn(st,t):return workflow.render_turn(st,t)

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question or plan a review of two or three approved topics. For example: Plan a review of demand and capacity bottlenecks.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 21 Cell 2, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
