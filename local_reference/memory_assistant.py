"""Session-only contextual follow-ups, derived from revalidated evidence."""
import copy, hashlib, json
from decimal import Decimal, localcontext
import relevance_panel as panel
import response_assistant as response
import fact_assistant as facts
import scope_assistant as scope
import intent_assistant as intent

ORDINALS={"first":1,"top":1,"second":2,"third":3,"fourth":4,"fifth":5}
ENTITY={"legacy:capacity_bottlenecks":"resource_id","legacy:highest_risk_suppliers":"supplier_id",
        "logistics:modeled_high_contract_variability":"contract_id"}
METRIC={"resource_id":"modeled peak utilization","supplier_id":"supplier risk score","contract_id":"modeled transit variability"}

def request(q):
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    n=scope.norm(q)
    import re
    m=re.fullmatch(r"(?:what about|tell me about|show me|show) the (first|top|second|third|fourth|fifth) (resource|supplier|contract)",n)
    if m:return ("select",dict(resource="resource_id",supplier="supplier_id",contract="contract_id")[m[2]],ORDINALS[m[1]])
    if n in {"what is its utilization","what is its peak utilization","how much capacity is it using"}:return ("focused","resource_id","peak_utilization_pct")
    if n in {"how many weeks was it overloaded","how many overloaded weeks does it have","how many weeks is it overloaded"}:return ("focused","resource_id","overloaded_weeks")
    if n in {"how much above capacity is it","how far above capacity is it","how much higher is it than capacity"}:return ("benchmark","resource_id",None)
    if n in {"how much higher is it","how much higher is that"}:return ("ambiguous",None,None)
    if n in {"how much higher is the first resource than the second","compare the first and second resources","what is the gap between the top two resources"}:return ("compare","resource_id",None)
    if n in {"how many of those resources are overloaded","how many of these resources exceed capacity","how many of them exceed capacity"}:return ("count","resource_id",None)
    if n in {"what is its risk score","how risky is that supplier"}:return ("focused","supplier_id","supplier_risk_score")
    if n in {"what is its variability","what is its transit variability"}:return ("focused","contract_id","scenario_std_transit_days")
    if n in {"what scope are we using","which scope are we using","what are we analyzing","what analysis are we discussing"}:return ("scope",None,None)
    return None

def fingerprint(groups):
    # Stable identity of the exact approved evidence, including scope, source,
    # original row identities and values, not text from the dialogue model.
    return hashlib.sha256(json.dumps(groups,sort_keys=True,ensure_ascii=False,allow_nan=False,default=str).encode()).hexdigest()

def verified_groups(t):
    g=facts.project(t)
    if not g or t.get("business_facts")!=g:return []
    if t.get("cross_domain"):
        if len(g)!=sum(len(c["turn"]["sections"]) for c in t["components"]):return []
    elif len(g)!=len(t["sections"]):return []
    return g

def ranked(g):
    key=g["tool_key"];field=ENTITY.get(key)
    if not field:return []
    relation=response.selection(g,"highest_shown_metric")
    if relation is None:return []
    cs=response.related(g,relation)
    if key=="legacy:capacity_bottlenecks" and not all(facts.pct(c) for c in cs):return []
    return sorted(cs,key=facts.exact_value,reverse=True)

def distinct_at(xs,i):
    d=facts.exact_value(xs[i])
    return sum(facts.exact_value(x)==d for x in xs)==1

def solve(groups,req,focus=None):
    """Pure contextual answer plan. Every numerical claim depends on exact facts."""
    kind,field,arg=req
    def clarify(msg):return dict(status="Clarification",text=msg,dependencies=[],focus=None)
    def ok(text,cs,focus=None):return dict(status="Memory",text=text,dependencies=list(dict.fromkeys(c["fact_id"] for c in cs)),focus=focus)
    if not groups:return clarify("I need a complete verified analysis before answering that follow-up. Please run the relevant analysis first.")
    if kind=="scope":
        return ok("We are discussing the following verified analysis:\n\n"+"\n\n".join("**"+g["title"]+"** — "+response.scope_note(g) for g in groups),[c for g in groups for c in g["facts"]])
    if kind=="ambiguous":return clarify("Higher than which reference? For a resource, you can ask how much above capacity it is, or compare the first and second resources.")
    # Explicitly distinguish independent sections, never mix records or scopes.
    candidates=[g for g in groups if ENTITY.get(g["tool_key"])==field]
    if len(candidates)!=1 or len(groups)!=1:return clarify("Please run a single matching analysis first so I can identify the intended records and scope without combining unrelated evidence.")
    g=candidates[0];xs=ranked(g)
    if not xs:return clarify("There is no verified comparable ranking in the shown records.")
    sig=fingerprint(groups)
    note="\n\n"+response.scope_note(g)+" No new analytical query was run."
    if kind=="select":
        i=arg-1
        if not 0<=i<len(xs):return clarify("That position is not available in the verified shown records.")
        if not distinct_at(xs,i):return clarify("There is a tie at that position in the verified ranking. I cannot identify one unique record.")
        c=xs[i];ident=str(c["row_identity"][field]);f=dict(signature=sig,fact_id=c["fact_id"],field=field)
        text=ident+" is the "+str(arg)+("st" if arg==1 else "nd" if arg==2 else "rd" if arg==3 else "th")+" ranked shown record by "+METRIC[field]+", at "+response.value(c)+"."
        return ok(text+note,xs,f)
    if kind in {"focused","benchmark"}:
        if not isinstance(focus,dict) or focus.get("signature")!=sig or focus.get("field")!=field:return clarify("Which record do you mean? For example, ask about the first or second "+field.replace("_id","")+".")
        c=next((x for x in xs if x["fact_id"]==focus.get("fact_id")),None)
        if c is None:return clarify("The earlier selected record is no longer available in this evidence.")
        ident=str(c["row_identity"][field])
        if kind=="focused":
            matches=[x for x in response.same_row(g,c) if x["column"]==arg and facts.exact_value(x) is not None]
            if len(matches)!=1:return clarify("That metric is not available for the selected record in the verified evidence.")
            return ok(ident+" — "+panel.metric_label(arg)+": "+response.value(matches[0])+"."+note,[c,matches[0]],focus)
        r=next((r for r in g["relationships"] if r["kind"]=="capacity_benchmark_gap" and r["dependencies"]==[c["fact_id"]]),None)
        if r is None:return clarify("A compatible capacity benchmark is not available for this resource.")
        return ok(r["interpretation"]+note,[c],focus)
    if kind=="count":
        n=sum(facts.exact_value(c)>Decimal(100) for c in xs)
        return ok(f"{n} of the {len(xs)} verified shown resources exceed 100% modeled peak utilization. This is not an observed or network-wide overload count."+note,xs)
    if kind=="compare":
        if len(xs)<2 or not all(distinct_at(xs,i) for i in (0,1)):return clarify("The first two positions cannot be uniquely identified in the shown ranking.")
        a,b=xs[:2]
        with localcontext() as ctx:
            ctx.prec=64
            gap=facts.exact_value(a)-facts.exact_value(b)
        return ok(f"{a['row_identity'][field]} ({response.value(a)}) exceeds {b['row_identity'][field]} ({response.value(b)}) by {response.number(gap)} percentage points in modeled peak utilization."+note,xs)
    return clarify("I cannot verify that contextual request.")

class MemoryController(response.ResponseController):
    def __init__(self,base):
        super().__init__(base)
        self.focus=None
    def close(self):
        with self.lock:
            self.focus=None
            super().close()
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:
            self.focus=None
            return super().analyze_scope(tid,key,offset)
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not self.scope._policy(q):
                self.focus=None
                return super().ask(q)
            req=request(q)
            if req is None:
                p=intent.plan(q,self._has_anchor(),self._has_pending())
                t=super().ask(q)
                # Only an explicitly social or verified replay turn can
                # preserve a focus. The evidence fingerprint is checked again.
                if not (p["mode"]=="social" and t["status"]=="Conversation" or t["status"]=="Memory"):
                    self.focus=None
                return t
            before=self.counters()
            if self._has_pending() or not self._has_anchor():
                self.focus=None
                v=self.core._save(panel.dialogue_view(q,"Please complete a verified analysis and its scope first. I will not use unrelated earlier results.","context_missing",status="Clarification"))
                panel.require(before==self.counters(),"Unexpected contextual execution")
                return v
            # Cell 3 revalidates the raw accepted evidence via the original
            # memory gate. No SQL/model invocation or new tool registration.
            t=super().ask("What do these numbers mean?")
            panel.require(before==self.counters(),"Unexpected contextual execution")
            if t["status"] in {"Blocked","Failed"}:
                self.focus=None
                return t
            last=self.turns[-1];panel.require(last==t,"Contextual replay history mismatch")
            groups=verified_groups(t) if t["status"]=="Memory" else []
            prior_focus=copy.deepcopy(self.focus)
            plan=solve(groups,req,prior_focus)
            if plan["status"]=="Clarification":
                # Retain a valid selected record when asking for clarification
                # of a comparison; do not display stale evidence as a result.
                if not groups or (self.focus and self.focus["signature"]!=fingerprint(groups)):self.focus=None
                last.clear()
                last.update(panel.dialogue_view(q,plan["text"],"context_clarification",status="Clarification"))
            else:
                if plan["focus"] is not None:self.focus=copy.deepcopy(plan["focus"])
                elif req[0] in {"compare","count"}:self.focus=None
                # Keep the accepted underlying citations, not model prose.
                last.update(question=q,response=plan["text"],contextual_followup={"request":req,"prior_focus":prior_focus,"plan":plan})
                last.pop("business_response",None)
            return copy.deepcopy(last)

def start_controller(root,config):return MemoryController(intent.chart.start_controller(root,config))

def render_turn(st,t):
    meta=t.get("contextual_followup")
    if not meta:return response.render_turn(st,t)
    # Recompute the displayed plan from the verified underlying evidence.
    p=solve(verified_groups(t),meta["request"],meta["prior_focus"])
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        st.markdown(panel.safe_md(p["text"] if p==meta["plan"] and p["status"]=="Memory" else "The contextual answer could not be verified. Please run the analysis again."),unsafe_allow_html=False)
from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question, then continue with follow-ups about the shown records. Recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 20 Cell 5, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
