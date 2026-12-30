"""Cell 2: reviewed entity grain and scope resolution, using approved reads only."""
import copy,re
import relevance_panel as panel
import scope_assistant as scope
import intent_assistant as intent

RESOURCE="legacy:capacity_bottlenecks"
STAGE="legacy:rccp_resource_utilization"
EVENT=scope.FAMILY
CONTRACTS={
    "resource":(RESOURCE,"resource",["Which resources have the highest capacity utilization?",panel.RANK_QUESTION]),
    "stage":(STAGE,"network_stage_by_week",[
        "For each week and network stage, report required units, available capacity and resource shortage units.",
        "Show required and available capacity by network stage",
        "Show resource utilization",
    ]),
}
AMBIGUOUS={
    "capacity":{"capacity utilization","show capacity utilization","show the capacity utilization","report capacity utilization","show me capacity utilization","show our capacity utilization"},
    "event":{"elapsed time","show elapsed time","show observed elapsed time","report observed elapsed time","show me observed elapsed time","show average elapsed time"},
}
CHOICES={
    "capacity":{"resource":"resource","resources":"resource","resource level":"resource","by resource":"resource","individual resources":"resource",
                "stage":"stage","stages":"stage","network stage":"stage","network stages":"stage","stage level":"stage","by network stage":"stage","by week and network stage":"stage"},
    "event":{"pickup":"pickup","pickups":"pickup","pickup events":"pickup","delivery":"delivery","deliveries":"delivery","delivery events":"delivery"},
}
PROMPTS={
    "capacity":"Would you like the modeled ranking of individual resources by peak utilization, or weekly utilization and capacity by network stage? Reply 'resource level' or 'network stage'.",
    "event":"Which observed event family should I analyze: pickup or delivery? Their elapsed-time measures must remain separate.",
}
FILTERS=(
    (r"(?:show |report )?capacity utilization for resource ("+scope.ATOM+r")","resource"),
    (r"(?:show |report )?stockout risk for store ("+scope.ATOM+r")","store"),
    (r"(?:show |report )?supplier risk for supplier ("+scope.ATOM+r")","supplier"),
    (r"(?:show |report )?capacity utilization for week ([0-9]{1,4})","planning_week"),
)
def selected(kind):
    if kind in CONTRACTS:
        key,grain,_=CONTRACTS[kind]
        return dict(action="resolve",grain=grain,key=key,context={},choice=kind)
    if kind in ("pickup","delivery"):
        return dict(action="resolve",grain="event_family",key=EVENT,context={"event_family":kind},choice=kind)
    raise ValueError("Unknown entity choice")

def interpret(q,pending=None):
    # No partial matching, stripping qualifiers, replacing IDs, or selecting SQL.
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    n=scope.norm(q)
    for family,phrases in AMBIGUOUS.items():
        if n in phrases:return dict(action="clarify",family=family)
    if pending in CHOICES and n in CHOICES[pending]:
        return selected(CHOICES[pending][n])
    if re.fullmatch(r"(?:show |report |show me )?capacity utilization (?:by|at) (?:individual )?resource(?: level)?",n):
        return selected("resource")
    if re.fullmatch(r"(?:show |report |show me )?(?:weekly )?capacity utilization (?:by|at) (?:week and )?network stage(?: level)?",n):
        return selected("stage")
    m=re.fullmatch(r"(?:show |report |show me )?(?:observed )?(?:average |mean )?elapsed time (?:for|by) (pickup|pickups|delivery|deliveries)(?: events)?",n)
    if m:return selected(scope.token_value("event_family",m[1]))
    # Match original case-preserving identifiers; do not cast a specific request
    # into a broader ranking or guess a filter that the fixed planning tool lacks.
    raw=q.strip().rstrip("?!").strip()
    for pat,grain in FILTERS:
        m=re.fullmatch(pat,raw,re.I)
        if m:return dict(action="unsupported_filter",grain=grain,requested=m[1])
    return None

def verified_legacy(service,choice):
    key,grain,qs=CONTRACTS[choice]
    t=service.tools.get(key)
    if not t or not (t.get("tool_key")==key and t.get("route")=="legacy" and t.get("domain")=="Capacity Planning"
                     and t.get("approved") is True and t.get("evidence_ready") is True and t.get("local_read_only") is True
                     and t.get("cloud_execution_allowed") is False and t.get("operational_execution_allowed") is False
                     and t.get("required_context_filters")==[]):return None
    # No synonym chosen by a model. An exact approved preflight must agree.
    for q in dict.fromkeys([*qs,*t.get("aliases",[])] if choice=="stage" else qs):
        if not isinstance(q,str) or not q:continue
        if not service.original.gateway.input_policy(q,False,None).get("allowed"):continue
        v=service.preview(q)
        if v.get("status")=="Ready" and v.get("tool_keys")==[key] and v.get("context")=={}:return q
    return None

class EntityController(intent.IntentController):
    def __init__(self,base):
        super().__init__(base)
        self.entity_pending=None
    def _has_pending(self):return self.entity_pending is not None or super()._has_pending()
    def close(self):
        with self.lock:
            self.entity_pending=None
            super().close()
    def _mark(self,q,t,p,kind):
        t=self._annotate(q,t,dict(intent=kind,mode="entity_resolution",concept=None))
        last=self.turns[-1]
        last["entity_profile"]=copy.deepcopy(p)
        return copy.deepcopy(last)
    def _clarify_entity(self,q,msg,p,pending=None):
        before=self.counters()
        self._clear_single();self._reset();self.entity_pending=pending
        t=self.core._save(panel.dialogue_view(q,msg,"entity_clarification",status="Clarification"))
        panel.require(self.counters()==before,"Clarification performed execution")
        return self._mark(q,t,p,"entity_clarification")
    def _execute_entity(self,q,p):
        self.entity_pending=None
        self._clear_single();self._reset()
        before=self.counters();key=p["key"];ctx=p["context"]
        if key.startswith("legacy:"):
            canonical=verified_legacy(self.core.service,p["choice"])
        else:
            t=scope.approved_tool(self.core,key)
            canonical=None
            if t and t.get("required_context_filters")==["event_family"]:
                rows=scope.read_metadata(self.scope,key)
                status,exact=scope.choose_context(["event_family"],rows,ctx)
                if status=="ready" and exact==ctx:
                    canonical=self.core.scoped_question(t["tool_id"],ctx)
        if not canonical or not self.scope._policy(q,ctx or None) or not self.scope._policy(canonical,ctx or None):
            return self._clarify_entity(q,"I could not verify that exact metric and entity level in the approved catalog. No analytical query was run.",p)
        v=self.core.service.preview(canonical,ctx or None)
        if not (v.get("status")=="Ready" and v.get("tool_keys")==[key] and v.get("context")==ctx):
            return self._clarify_entity(q,"I could not verify the requested entity level and scope together. No analytical query was run.",p)
        panel.require(self.counters()==before,"Entity preflight performed execution")
        z=self.core.service.ask(canonical,submit_for_review=False,context=ctx or None)
        delta=tuple(y-x for x,y in zip(before,self.counters()))
        expected=(1,0,0,0) if key.startswith("legacy:") else (0,1,0,0)
        if delta!=expected or z.get("selected_tool_keys")!=[key] or z.get("resolved_context")!=ctx:
            self._clear_single();self._reset()
            raise ValueError("Requested entity level or execution mismatch; result withheld")
        t=self.core._append(canonical,z)
        if key==EVENT:t=self.scope._remember(t)
        return self._mark(q,t,p,"entity_analysis")
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not self.scope._policy(q):
                self.entity_pending=None
                return super().ask(q)
            p=interpret(q,self.entity_pending)
            if p:
                if p["action"]=="clarify":return self._clarify_entity(q,PROMPTS[p["family"]],p,p["family"])
                if p["action"]=="unsupported_filter":
                    family={"resource":"resource-level capacity ranking","store":"store-level stockout exposure","supplier":"supplier risk ranking","planning_week":"weekly capacity by stage"}[p["grain"]]
                    return self._clarify_entity(q,"I cannot apply that specific filter through the fixed approved "+family+" view. I can show the approved view instead, but I will not substitute it for the requested filtered result.",p)
                return self._execute_entity(q,p)
            # Preserve a pending choice for social or explicit evidence follow-ups;
            # never replay unrelated data while the new entity is unresolved.
            if self.entity_pending is not None:
                i=intent.plan(q,False,True)
                if i["mode"] not in {"social","clarify"}:
                    self.entity_pending=None
            return super().ask(q)
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:
            self.entity_pending=None
            return super().analyze_scope(tid,key,offset)

def start_controller(root,config):return EntityController(intent.chart.start_controller(root,config))

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text
from cross_assistant import render_turn

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask about planning or logistics. Choose an entity level or scope when prompted. Recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 20 Cell 2, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
