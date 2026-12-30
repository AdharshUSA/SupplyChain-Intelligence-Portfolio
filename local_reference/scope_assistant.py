"""Metadata-only scope resolution for the accepted Module 18 assistant.
No new SQL, model, approval, or operational execution path.
"""
import copy,re,threading,unicodedata
import relevance_panel as panel

MAX_OPTIONS=500
FAMILY="logistics:observed_task_performance"
VARIABILITY="logistics:modeled_high_contract_variability"
CASE="logistics:optimization_case_summary"
EXPOSURE="logistics:inventory_item_transport_exposure"
# Reviewed exact-meaning phrases; never reinterpret a different KPI or a compound request.
PROFILES={
 FAMILY:(["event_family"],(r"(?:show |what is |give me )?(?:the )?(?:average |mean )?(pickup|delivery) elapsed time",
                            r"(?:show |what is |give me )?(?:the )?(?:average |mean )?elapsed time for (pickup|delivery)(?: events)?",
                            r"how long do (pickups|deliveries) take")),
 VARIABILITY:(["scenario_id"],(r"(?:show |give me |what is |which contracts have )?(?:the )?highest modeled transit variability",)),
 CASE:(["case_uid"],(r"(?:show |give me |review )?(?:the )?(?:transportation )?optimization case summary",)),
 EXPOSURE:(["scenario_id"],(r"how does transit variability affect safety stock",r"(?:show |review )?inventory item transport exposure")),
}
FIELD_LABELS={"event_family":"pickup or delivery","scenario_id":"modeled scenario","case_uid":"full optimization case ID (model variant::planning case ID)","capacity_regime":"capacity regime","objective_profile":"objective profile"}
# A suffix is anchored and includes only one value. Multi-field requests use comma-separated field=value.
ASSIGN=re.compile(r"([a-z][a-z0-9_]*)\s*=\s*([a-zA-Z0-9_.:-]{1,180})",re.I)
ATOM=r"[A-Za-z0-9_.:-]{1,180}"
SCENARIO_NAMES=("BASELINE","MEAN_DELAY_20","VARIABILITY_50","COMBINED_STRESS","SEVERE_STRESS")
def norm(q):
    return " ".join(unicodedata.normalize("NFKC",q).strip().casefold().rstrip("?!.").split())
def display(k):
    return FIELD_LABELS.get(k,k.replace("_"," "))
def parse_assignments(s):
    parts=[x.strip() for x in s.split(",")]
    if not parts or any(ASSIGN.fullmatch(x) is None for x in parts):return None
    out={}
    for x in parts:
        k,v=ASSIGN.fullmatch(x).groups();k=k.casefold()
        if k in out:return None
        out[k]=v
    return out
def token_value(k,v):
    # Do not normalize arbitrary IDs to other IDs. Only approved named labels
    # permit case-insensitive / space-separated spelling.
    if k=="event_family":
        return {"pickups":"pickup","deliveries":"delivery"}.get(norm(str(v)),norm(str(v)))
    if k=="scenario_id":
        label=re.sub(r"^(?:the )|(?: scenario)$","",str(v).strip(),flags=re.I)
        return re.sub(r"[ -]+","_",label).upper()
    return str(v).strip()
def approved_match(k,entered,actual):
    if type(actual) not in (str,int) or type(entered) not in (str,int):return False
    if k in ("event_family","scenario_id"):
        return token_value(k,entered)==token_value(k,actual)
    return str(entered).strip()==str(actual)
def choose_context(required,rows,explicit):
    if set(explicit)-set(required):return "invalid",None
    if any(set(row)!=set(required) for row in rows):raise ValueError("Invalid scope metadata")
    matches=[row for row in rows if all(approved_match(k,v,row[k]) for k,v in explicit.items())]
    if not matches:return "invalid",None
    # A singleton option is not permission to invent a missing field.
    if set(explicit)!=set(required):return "missing",None
    if len(matches)!=1:return "ambiguous",None
    return "ready",copy.deepcopy(matches[0])
def parse_reviewed(q):
    n=norm(q)
    for key,(required,patterns) in PROFILES.items():
        for pat in patterns:
            if key==FAMILY:
                m=re.fullmatch(pat,n)
                if m:return key,{"event_family":m.group(1)},False
            else:
                # Preserve case-sensitive qualified IDs from original text.
                m=re.fullmatch(pat+r"(?:\s+(?:for|under|in|using)\s+(?:(?:scenario|case(?: id| uid)?)\s+)?(.+))?",q.strip().rstrip("?!.").strip(),re.I)
                if m:
                    raw=m.group(1)
                    if raw is None:return key,{},False
                    if norm(raw) in ("same scope","the same scope","same scenario","the same scenario","same case","the same case"):
                        return key,{},True
                    return key,{required[0]:raw},False
    return None
def read_metadata(controller,key):
    tid=key.split(":",1)[1]
    result=[];seen=set();total=None;offset=0
    while True:
        opts,n=controller.context_page(tid,offset)
        if total is None:
            total=n
            if total>MAX_OPTIONS:raise ValueError("Too many options for automatic resolution")
        if total!=n or len(opts)>100 or offset+len(opts)>total:raise ValueError("Scope metadata page mismatch")
        for encoded,row in opts.items():
            if encoded in seen:raise ValueError("Duplicate context")
            seen.add(encoded);result.append(copy.deepcopy(row))
        offset+=len(opts)
        if offset==total:return result
        if not opts:raise ValueError("Incomplete scope metadata")
def choices_text(required,rows,explicit):
    if len(required)==1:
        k=required[0]; vals=list(dict.fromkeys(str(r[k]) for r in rows))
        # Case UIDs can be long; show only a few exact examples.
        examples=", ".join(vals[:5])
        return f"Please choose {display(k)}."+(f" Available examples: {examples}." if examples else "")+(" More options are available in Scoped logistics analysis." if len(vals)>5 else "")
    missing=[k for k in required if k not in explicit]
    return "Please provide "+", ".join(display(k) for k in (missing or required))+" using field=value, or choose an exact tuple in Scoped logistics analysis."
def approved_tool(controller,key):
    t=controller.service.tools.get(key)
    if not t or t.get("route")!="logistics" or t.get("approved") is not True or t.get("evidence_ready") is not True or t.get("local_read_only") is not True or t.get("cloud_execution_allowed") is not False or t.get("operational_execution_allowed") is not False:return None
    return t if key.split(":",1)[1] in controller.tools else None

class ScopeController:
    """Composition wrapper; original integrated runtime remains the only query executor."""
    def __init__(self,base):
        self.base=base;self.pending=None;self.anchor=None;self.lock=threading.RLock()
    def __getattr__(self,name):return getattr(self.base,name)
    def close(self):
        with self.lock:
            self.pending=self.anchor=None;self.base.close()
    def _policy(self,q,ctx=None):
        try:return self.base.service.original.gateway.input_policy(q,False,ctx).get("allowed") is True
        except Exception:return False
    def _remember(self,t):
        keys=t.get("selected_tool_keys",[])
        if t["status"]=="Answered" and len(keys)==1 and approved_tool(self.base,keys[0]) and t.get("citations"):
            ctx=t.get("context",{}); req=self.base.service.tools[keys[0]]["required_context_filters"]
            self.anchor={"key":keys[0],"context":copy.deepcopy(ctx)} if set(ctx)==set(req) else None
        elif t["status"]=="Memory" and self.anchor is not None and keys==[self.anchor["key"]] and t.get("context")==self.anchor["context"]:
            pass
        else:self.anchor=None
        return t
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:
            self.pending=None
            return self._remember(self.base.analyze_scope(tid,key,offset))
    def _clarify(self,q,key,explicit,message,keep=True):
        # A new unresolved request must not leave earlier evidence usable for advice.
        self.base.service.clear();self.anchor=None
        self.pending={"key":key,"explicit":copy.deepcopy(explicit)} if keep and key else None
        return self.base._save(panel.dialogue_view(q,message,"scope_clarification",status="Clarification"))
    def _original(self,q):
        self.pending=None
        return self._remember(self.base.ask(q))
    def _route(self,q):
        # A full reviewed phrase may include a scenario word that makes the old
        # router's domain preview ambiguous; original policy and Unsupported still win.
        reviewed=parse_reviewed(q)
        if reviewed:return reviewed
        # All other approved logistics tools can use an exact registered alias
        # with a fully explicit field=value suffix, no fuzzy tool guessing.
        m=re.fullmatch(r"(.+?)\s+with\s+(.+)",q.strip().rstrip("?!.").strip(),re.I)
        if m:
            explicit=parse_assignments(m.group(2))
            if explicit is not None:
                alias=norm(m.group(1));keys=[]
                for k,t in self.base.service.tools.items():
                    if approved_tool(self.base,k) and alias in {norm(a) for a in t["aliases"]}:
                        keys.append(k)
                if len(keys)==1:return keys[0],explicit,False
        # Leverage a unique scope-required deterministic preview, not a shortlist.
        v=self.base.service.preview(q)
        keys=v.get("candidate_tool_keys",[])
        if v.get("status")=="Clarification" and v.get("method") in ("Explicit context required","Invalid or ambiguous context") and len(keys)==1 and approved_tool(self.base,keys[0]) and norm(q) in {norm(a) for a in self.base.service.tools[keys[0]]["aliases"]}:
            return keys[0],copy.deepcopy(v.get("context",{})),False
        return None
    def _continue(self,q):
        pending=self.pending;anchor=self.anchor
        prior=pending or anchor
        if not prior:return None
        key=prior["key"];t=approved_tool(self.base,key)
        if not t:return None
        req=t["required_context_filters"]
        raw=q.strip().rstrip("?!.").strip()
        values=parse_assignments(raw)
        if values is None:
            # Terse replies only; unrelated questions are never inherited.
            v=re.fullmatch(r"(?:what about |and |use |switch to |under |for )?(pickup|delivery|pickups|deliveries)(?: elapsed time)?",raw,re.I)
            if v and "event_family" in req:values={"event_family":v.group(1)}
            elif req==["scenario_id"]:
                v=re.fullmatch(r"(?:what about |and |use |switch to |under |for )?(?:scenario )?([A-Za-z0-9_ -]{1,70})",raw,re.I)
                if v and (token_value("scenario_id",v.group(1)) in SCENARIO_NAMES or re.match(r"(?:scenario |use scenario |switch to scenario )",raw,re.I)):
                    values={"scenario_id":v.group(1)}
            elif req==["case_uid"]:
                v=re.fullmatch(r"(?:what about |and |use |switch to |for )?(?:case(?: id| uid)? )?("+ATOM+r")",raw,re.I)
                if v and ("::" in v.group(1) or re.match(r"(?:case |use case |switch to case )",raw,re.I)):values={"case_uid":v.group(1)}
        if values is None:return None
        prior_values=pending["explicit"] if pending else anchor["context"]
        return key,{**prior_values,**values},False
    def ask(self,q):
        with self.lock:
            panel.require(not self.base.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not self._policy(q):self.pending=self.anchor=None;return self.base.ask(q)
            preview=self.base.service.preview(q)
            if preview.get("status") in ("Blocked","Unsupported"):
                return self._original(q)
            # Existing conceptual, recommendation and recap handling remains intact.
            if panel.concept_cue(q) or panel.advice_cue(q):
                return self._original(q)
            plan=self._continue(q) or self._route(q)
            if not plan:return self._original(q)
            key,explicit,same=plan
            t=approved_tool(self.base,key)
            if t is None:return self._clarify(q,None,{},"This logistics analysis is not in the approved catalog.",False)
            req=t["required_context_filters"]
            if not req:return self._original(q)
            if key in PROFILES and req!=PROFILES[key][0]:return self._clarify(q,None,{},"The approved scope contract has changed.",False)
            if same:
                if self.anchor is None or self.anchor["key"]!=key:
                    return self._clarify(q,key,{},"I need an explicit scope for this analysis; there is no compatible verified prior scope.")
                explicit=copy.deepcopy(self.anchor["context"])
            try:rows=read_metadata(self.base,key)
            except Exception:
                return self._clarify(q,key,{},"I could not enumerate the approved scopes safely. Please choose an exact tuple in Scoped logistics analysis.")
            status,ctx=choose_context(req,rows,explicit)
            if status!="ready":
                keep={k:v for k,v in explicit.items() if k in req and any(approved_match(k,v,r[k]) for r in rows)}
                prefix="That scope is not an exact approved selection. " if status in ("invalid","ambiguous") else ""
                return self._clarify(q,key,keep,prefix+choices_text(req,rows,keep))
            canonical=self.base.scoped_question(t["tool_id"],ctx)
            if canonical is None or not self._policy(q,ctx) or not self._policy(canonical,ctx):
                return self._clarify(q,None,{},"I could not verify the requested scope and metric together. No data was queried.",False)
            # Exact original canonical alias/route, checked again by original service.
            v=self.base.service.preview(canonical,ctx)
            if v.get("status")!="Ready" or v.get("tool_keys")!=[key] or v.get("context")!=ctx:
                return self._clarify(q,None,{},"The requested scope and metric could not be verified. No data was queried.",False)
            self.pending=None
            z=self.base.service.ask(canonical,submit_for_review=False,context=ctx)
            if z.get("selected_tool_keys") and (z.get("selected_tool_keys")!=[key] or z.get("resolved_context")!=ctx):
                self.base.service.clear();self.anchor=None
                raise ValueError("Scoped result mismatch; response withheld")
            return self._remember(self.base._append(q,z))

def start_controller(root,config):
    return ScopeController(panel.start_controller(root,config))

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text, render_turn
def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask naturally, including a logistics scenario or case. I will ask when scope is missing. Recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Cell 8, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
