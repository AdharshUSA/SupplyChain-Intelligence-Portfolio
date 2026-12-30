"""Cell 7: governed multi-topic orchestration of the existing six-agent runtime.

Each task is an independently validated approved read. Never join evidence,
redefine grain, aggregate across domains, or instantiate a new query executor.
"""
import copy,re,threading
from decimal import Decimal
import relevance_panel as panel
import scope_assistant as scope
import chart_assistant as chart

# Reviewed topic-to-question contracts; the original preview must independently
# resolve each exact canonical question to its approved tool before execution.
TOPICS={
 "demand":("legacy:weekly_demand_plan","How does the forecast change from week to week?"),
 "weekly demand":("legacy:weekly_demand_plan","How does the forecast change from week to week?"),
 "weekly demand forecast":("legacy:weekly_demand_plan","How does the forecast change from week to week?"),
 "forecast demand":("legacy:weekly_demand_plan","How does the forecast change from week to week?"),
 "demand outlook":("legacy:weekly_demand_plan","How does the forecast change from week to week?"),
 "capacity":("legacy:capacity_bottlenecks",panel.RANK_QUESTION),
 "capacity bottlenecks":("legacy:capacity_bottlenecks",panel.RANK_QUESTION),
 "resource bottlenecks":("legacy:capacity_bottlenecks",panel.RANK_QUESTION),
 "highest capacity utilization":("legacy:capacity_bottlenecks",panel.RANK_QUESTION),
 "inventory risk":("legacy:stockout_risk_by_store","Which stores are exposed to stockout risk?"),
 "stockout risk":("legacy:stockout_risk_by_store","Which stores are exposed to stockout risk?"),
 "stockout exposure":("legacy:stockout_risk_by_store","Which stores are exposed to stockout risk?"),
 "replenishment allocation":("legacy:replenishment_allocation_analysis","Show replenishment allocation"),
 "supplier risk":("legacy:highest_risk_suppliers","Which suppliers have the highest supplier risk scores?"),
 "highest risk suppliers":("legacy:highest_risk_suppliers","Which suppliers have the highest supplier risk scores?"),
 "supplier reliability":("legacy:supplier_reliability_analysis","Show supplier reliability analysis"),
}
LEGACY_DOMAINS={
 "legacy:weekly_demand_plan":"Demand Planning",
 "legacy:capacity_bottlenecks":"Capacity Planning",
 "legacy:stockout_risk_by_store":"Inventory Optimization",
 "legacy:replenishment_allocation_analysis":"Inventory Optimization",
 "legacy:highest_risk_suppliers":"Supplier Risk",
 "legacy:supplier_reliability_analysis":"Supplier Risk",
}
LABELS={
 "legacy:weekly_demand_plan":"Weekly demand forecast",
 "legacy:capacity_bottlenecks":"Capacity bottlenecks",
 "legacy:stockout_risk_by_store":"Store-level projected stockout exposure",
 "legacy:replenishment_allocation_analysis":"Replenishment allocation",
 "legacy:highest_risk_suppliers":"Supplier risk rankings",
 "legacy:supplier_reliability_analysis":"Supplier reliability",
 scope.FAMILY:"Observed event elapsed time",
 scope.VARIABILITY:"Modeled contract transit variability",
 scope.CASE:"Modeled transportation optimization case",
 scope.EXPOSURE:"Modeled inventory and transport exposure",
}
MAX_TASKS=3
REPLAY_SUMMARY={"summarize","summarize that","summarize this","summarize the analysis","summarize these findings","give me the key findings","what are the key findings","explain that","explain these findings","explain the results","why","why is that","what does this mean","what does this mean for us"}
REPLAY_SOURCES={"show sources","show the evidence","show evidence","show the sources","what are the sources","where did these numbers come from"}
ADVICE_FIELDS=("rule_id","title","action","why","proposed_review_owner","predecision_checks","interpretation_boundary","evidence_references","tool_key","context","evidence_population")

def task(key,question=None,explicit=None):
    return {"key":key,"question":question,"explicit":copy.deepcopy(explicit or {})}

def parse_topic(text):
    raw=text.strip();n=scope.norm(raw)
    if n in TOPICS:
        key,q=TOPICS[n];return task(key,q)
    if re.match(r"^modeled transit variability\b",raw,re.I):raw="highest "+raw
    if re.match(r"^inventory transport exposure\b",raw,re.I):raw=re.sub(r"^inventory transport exposure","inventory item transport exposure",raw,flags=re.I)
    found=scope.parse_reviewed(raw) or scope.parse_reviewed("Show "+raw)
    if found:
        key,explicit,same=found
        # An implicit previous scope is not a valid multi-topic preflight.
        if same:return task(key,None,{})
        return task(key,None,explicit)
    return None

def parse_workflow(q):
    """Return None for an ordinary question, [] for an invalid compound request,
    or a bounded list of exact reviewed subtopics. No substring tool guessing."""
    n=scope.norm(q)
    m=re.fullmatch(r"(?:how (?:does|would) (demand|forecast demand) (?:impact|affect|relate to) (capacity|capacity bottlenecks)|can we meet (?:forecast )?demand given (?:the )?capacity bottlenecks)",n)
    if m:return [parse_topic("weekly demand"),parse_topic("capacity bottlenecks")]
    if n in {"compare pickup and delivery elapsed time","compare pickup vs delivery elapsed time","compare pickup versus delivery elapsed time"}:
        return [task(scope.FAMILY,None,{"event_family":"pickup"}),task(scope.FAMILY,None,{"event_family":"delivery"})]
    raw=q.strip().rstrip("?!.")

    prefix=re.match(r"^(?:please\s+)?(?:review|analy[sz]e|compare|show|assess|evaluate|plot|visuali[sz]e)\s+(?:the\s+)?",raw,re.I)
    if not prefix:return None
    raw=raw[prefix.end():].strip()
    raw=re.sub(r"\s+together$","",raw,flags=re.I)
    # Handle an Oxford comma but never reinterpret an unsupported clause.
    raw=re.sub(r",\s+and\s+"," and ",raw,flags=re.I)
    parts=re.split(r"\s+(?:and|alongside|versus|vs\.?)\s+|\s*;\s*|,\s*",raw,flags=re.I)
    if len(parts)<2:return None
    parsed=[parse_topic(p) for p in parts]
    if sum(x is not None for x in parsed)<2:return None
    if len(parts)>MAX_TASKS or any(x is None for x in parsed):return []
    signatures=[(x["key"],panel.context_key(x["explicit"])) for x in parsed]
    if len(signatures)!=len(set(signatures)):return []
    return parsed

def followup_mode(q):
    n=scope.norm(q)
    if panel.conversation_alias(q)=="what should I do?" or n in {"what actions should we take","what actions would you recommend","what should we do about these findings"}:return "advice"
    if n in REPLAY_SUMMARY:return "summary"
    if n in REPLAY_SOURCES:return "sources"
    x=chart.chart_request(q)
    if x and x[0]=="replay":return "charts"
    return None

def scoped_reply(q):
    raw=q.strip().rstrip("?!.")
    x=scope.parse_assignments(raw)
    if x is not None and len(x)==1:return x
    m=re.fullmatch(r"(?:what about |and |use |switch to |under |for )?(?:scenario )?([A-Za-z0-9_ -]{1,70})",raw,re.I)
    if m and (scope.token_value("scenario_id",m.group(1)) in scope.SCENARIO_NAMES or re.match(r"(?:scenario |use scenario |switch to scenario )",raw,re.I)):
        return {"scenario_id":m.group(1)}
    m=re.fullmatch(r"(?:what about |and |use |switch to |for )?(?:case(?: id| uid)? )?("+scope.ATOM+r")",raw,re.I)
    if m and ("::" in m.group(1) or re.match(r"(?:case |use case |switch to case )",raw,re.I)):return {"case_uid":m.group(1)}
    return None

def required_for(key):
    if key in LEGACY_DOMAINS:return []
    return scope.PROFILES[key][0] if key in scope.PROFILES else None

def replace_scope(tasks,reply):
    """Only one unambiguous matching task. No same-scenario inheritance across
    multiple tasks and no exact case guess."""
    if not reply or len(reply)!=1:return None
    field=next(iter(reply))
    candidates=[i for i,x in enumerate(tasks) if field in (required_for(x["key"]) or [])]
    if len(candidates)!=1:return None
    x=copy.deepcopy(tasks);i=candidates[0];x[i]["explicit"].update(reply);return x

def verify_tool(t,key):
    if not t or key not in LABELS:return False
    route="legacy" if key.startswith("legacy:") else "logistics"
    return (t.get("tool_key")==key and t.get("route")==route and t.get("approved") is True and
        t.get("evidence_ready") is True and t.get("local_read_only") is True and
        t.get("cloud_execution_allowed") is False and t.get("operational_execution_allowed") is False and
        t.get("required_context_filters")==required_for(key) and
        (t.get("domain")==LEGACY_DOMAINS[key] if route=="legacy" else t.get("domain")=="Logistics") and
        isinstance(t.get("agent_name"),str) and bool(t["agent_name"]))

def preflight(controller,tasks):
    """Resolve every task against approved metadata and exact original preview.
    No query or model can be dispatched until *all* plans are ready."""
    if not 2<=len(tasks)<=MAX_TASKS:return None,"Choose two or three supported topics."
    service=controller.service
    resolved=[];seen=set()
    for x in tasks:
        key=x["key"];t=service.tools.get(key)
        if not verify_tool(t,key):return None,"One requested metric is not available in the approved evidence catalog."
        req=required_for(key)
        if req:
            if not scope.approved_tool(controller,key):return None,"The requested logistics metric is not approved."
            try:rows=scope.read_metadata(controller,key)
            except Exception:return None,"I could not verify the approved logistics scopes."
            status,ctx=scope.choose_context(req,rows,x["explicit"])
            if status!="ready":
                provided={k:v for k,v in x["explicit"].items() if k in req and any(scope.approved_match(k,v,r[k]) for r in rows)}
                return None,("For "+LABELS[key]+": "+scope.choices_text(req,rows,provided)+
                    " No analytical query has been run for this combined request.")
            q=controller.scoped_question(t["tool_id"],ctx)
        else:
            if x["explicit"]:return None,"The planning snapshot cannot accept an arbitrary filter."
            ctx={};q=x["question"]
        if not q or not controller._policy(q,ctx or None):return None,"The requested metric and scope could not be approved together."
        plan=service.preview(q,ctx or None)
        if plan.get("status")!="Ready" or plan.get("tool_keys")!=[key] or plan.get("context")!=ctx:
            return None,"The original approved router could not verify each requested metric."
        sig=(key,panel.context_key(ctx))
        if sig in seen:return None,"The requested sub-analyses duplicate the same exact scope."
        seen.add(sig)
        resolved.append({"key":key,"question":q,"context":copy.deepcopy(ctx),"domain":t["domain"],"agent":t["agent_name"]})
    return resolved,None

def make_component(core,resolved,z):
    """Keep original references inside each component, never concatenate E1 IDs."""
    key=resolved["key"];ctx=resolved["context"]
    panel.require(core.validator(z,core.service.tools) is True,"Invalid original response")
    panel.require(z["status"] in {"Answered","Partial Evidence","No Evidence"} and z["selected_tool_keys"]==[key] and z["resolved_context"]==ctx,
                  "Component result does not match approved task")
    read_counts=(z["legacy_queries_attempted"],z["logistics_queries_attempted"],z["local_model_attempts"])
    panel.require(read_counts==((1,0,0) if key.startswith("legacy:") else (0,1,0)),"Unexpected task accounting")
    t=panel.public_turn(resolved["question"],z,core.service.tools,core.validator)
    panel.require(not t["recommendations"] and t["context"]==ctx,"Public component leaked advice or scope")
    if t["status"]=="Answered":
        t["response"]=panel.compact_answer(t["question"],z,t)
    return {"key":key,"domain":resolved["domain"],"agent":resolved["agent"],"label":LABELS[key],"turn":t}

def validated_advice(core,resolved,z,component):
    # The original accepted advisor already produced these private candidates
    # from the verified original result. Do not create a synthetic Memory envelope
    # or synthesize new recommendation rules. Reveal only on explicit request.
    panel.require(core.validator(z,core.service.tools) is True,"Original evidence no longer validates")
    if z["status"]!="Answered":return []
    panel.require(z["selected_tool_keys"]==[resolved["key"]] and z["resolved_context"]==resolved["context"],"Advice context mismatch")
    out=[]
    for r in z["recommendations"]:
        panel.require(r["tool_key"]==resolved["key"] and r["context"]==resolved["context"] and
            set(r["evidence_references"])<= {c["reference"] for c in component["turn"]["citations"]},"Advice evidence mismatch")
        out.append({k:copy.deepcopy(r[k]) for k in ADVICE_FIELDS})
    return out

def component_summary(component):
    """One deterministic business fact per component; no cross-domain arithmetic."""
    t=component["turn"];cs=t.get("citations",[])
    if t["status"]!="Answered":return "Complete verified evidence is unavailable for this topic."
    if not cs:return "No verified numerical fact is available."
    # Choose a chart's reviewed ranking/forecast metric only when its entire
    # projected group qualifies; do not claim a network-wide maximum.
    info=next((x for x in chart.build_charts(t) if x["kind"] in {"line","bar"} and component["key"] in chart.PROFILES),None)
    if info and info["rows"]:
        high=max(Decimal(r["exact"]) for r in info["rows"])
        ties=[r for r in info["rows"] if Decimal(r["exact"])==high]
        ref=ties[0]["reference"];c=next(x for x in cs if x["reference"]==ref)
        labels=", ".join(x["label"] for x in ties)
        return f"Highest shown {info['axis'].lower()}: {panel.fact_value(c)} ({labels}). "+("The shown records tie at this value." if len(ties)>1 else "Limited to the verified shown records.")
    c=cs[0];idn=", ".join(panel.metric_label(k)+": "+str(v) for k,v in c["row_identity"].items()) or "First verified returned record"
    return idn+" — "+panel.metric_label(c["column"])+": "+panel.fact_value(c)+"."

class CrossController:
    def __init__(self,base):
        self.base=base;self.scope=base.base;self.core=self.scope.base
        self.lock=threading.RLock();self.last=None;self.pending=None;self.seq=0
    def __getattr__(self,name):return getattr(self.base,name)
    def _clear_single(self):
        self.core.service.clear();self.scope.anchor=None;self.scope.pending=None
    def _reset(self):
        self.last=None;self.pending=None
    def close(self):
        with self.lock:self._reset();self.base.close()
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:
            if self.last is not None or self.pending is not None:self._clear_single()
            self._reset();return self.base.analyze_scope(tid,key,offset)
    def _view(self,q,status,text,kind,components=None,delta=(0,0,0,0),mode="answer",analysis_id=None):
        v=panel.dialogue_view(q,text,kind,status=status)
        v.update(cross_domain=True,cross_mode=mode,cross_analysis_id=analysis_id,components=copy.deepcopy(components or []),
            selected_tool_keys=list(dict.fromkeys(x["key"] for x in (components or []))),
            legacy_queries_attempted=delta[0],logistics_queries_attempted=delta[1],local_model_attempts=delta[2])
        return self.core._save(v)
    def _clarify(self,q,message,tasks=None):
        self._clear_single();self.last=None;self.pending=copy.deepcopy(tasks)
        return self._view(q,"Clarification",message,"cross_clarification")
    def _run(self,q,tasks):
        self._clear_single();self._reset()
        before=self.counters()
        try:plan,message=preflight(self.scope,tasks)
        except Exception:return self._clarify(q,"I could not verify all approved topics and scopes. No analytical query was run.")
        if plan is None:
            panel.require(self.counters()==before,"Preflight unexpectedly executed analysis")
            return self._clarify(q,message,tasks if any(required_for(x["key"]) for x in tasks) else None)
        raw=[];components=[]
        try:
            for x in plan:
                b=self.counters()
                z=self.core.service.ask(x["question"],submit_for_review=False,context=x["context"] or None)
                a=self.counters()
                expected=(1,0,0,0) if x["key"].startswith("legacy:") else (0,1,0,0)
                panel.require(tuple(j-i for i,j in zip(b,a))==expected,"Unexpected approved query accounting")
                components.append(make_component(self.core,x,z));raw.append(copy.deepcopy(z))
        except Exception:
            self._clear_single();self._reset()
            delta=tuple(a-b for a,b in zip(self.counters(),before))
            return self._view("[Analysis withheld]","Failed","The combined analysis could not be fully verified. No mixed or unverified result is displayed.","cross_failed",delta=delta)
        self._clear_single()
        delta=tuple(a-b for a,b in zip(self.counters(),before))
        self.seq+=1;aid="combined-"+str(self.seq)
        complete=all(c["turn"]["status"]=="Answered" for c in components)
        if complete:self.last=dict(id=aid,tasks=copy.deepcopy(tasks),plan=copy.deepcopy(plan),raw=raw,components=copy.deepcopy(components))
        msg=("Here is the coordinated review. Each topic uses its own approved evidence, scope and units. These results are not a matched dataset, so they do not establish a causal relationship or a combined network total." if complete else
             "Some approved topics did not return complete verified evidence. Review the available results separately; a combined conclusion or recommendation is not supported.")
        return self._view(q,"Answered" if complete else "Partial Evidence",msg,"cross_analysis",components,delta,analysis_id=aid)
    def _replay(self,q,mode):
        if not self.last:return self._clarify(q,"Complete a verified combined analysis first. I will not reuse an unresolved or earlier unrelated result.",self.pending)
        before=self.counters();x=self.last;components=copy.deepcopy(x["components"])
        try:
            for i,(p,z,c) in enumerate(zip(x["plan"],x["raw"],components)):
                panel.require(self.scope._policy(p["question"],p["context"] or None),"Prior query no longer approved")
                rebuilt=make_component(self.core,p,z)
                panel.require(rebuilt==c,"Prior component changed")
                if mode=="advice":c["turn"]["recommendations"]=validated_advice(self.core,p,z,c)
            panel.require(self.counters()==before,"Replay unexpectedly queried the data")
        except Exception:
            self._clear_single();self._reset()
            return self._view("[Analysis withheld]","Failed","I could not verify the prior combined analysis. Please run the requested analysis again.","cross_failed")
        messages={"summary":"Here are the key verified findings from the previous combined review.",
                  "charts":"Here are the charts for the previous verified review, shown separately by topic and scope.",
                  "sources":"Here are the evidence sources and scopes for the previous combined review.",
                  "advice":"Here are the approved evidence-backed review suggestions, organized by topic. They require human review; none are approved actions."}
        return self._view(q,"Memory",messages[mode],"cross_replay",components,mode=mode,analysis_id=x["id"])
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not self.scope._policy(q):
                self._reset();return self.base.ask(q)
            v=self.core.service.preview(q)
            if v.get("status") in {"Blocked","Unsupported"}:
                self._reset();return self.base.ask(q)
            mode=followup_mode(q)
            if mode and (self.last is not None or self.pending is not None):return self._replay(q,mode)
            previous=self.pending if self.pending is not None else self.last["tasks"] if self.last is not None else None
            reply=scoped_reply(q) if previous is not None else None
            if reply:
                revised=replace_scope(previous,reply)
                if revised is None:return self._clarify(q,"Specify the intended topic and exact scope; I cannot apply that scope to multiple or unrelated analyses.",previous)
                return self._run(q,revised)
            plan=None if panel.concept_cue(q) or panel.advice_cue(q) else parse_workflow(q)
            if plan==[]:return self._clarify(q,"Please request two or three distinct supported topics and an exact scope for each logistics metric. I have not queried the data.")
            if plan:return self._run(q,plan)
            self._reset();return self.base.ask(q)

def start_controller(root,config):return CrossController(chart.start_controller(root,config))

def render_cross(st,t):
    import pandas as pd
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        st.markdown(panel.safe_md(t["response"]))
        mode=t["cross_mode"]
        for comp in t["components"]:
            v=comp["turn"]
            title=comp["label"]+(" · "+panel.scope_text(v["context"]) if v["context"] else "")
            st.markdown("**"+panel.safe_md(title)+"**")
            if mode=="summary":
                st.markdown(panel.safe_md(component_summary(comp)))
            elif mode=="sources":
                st.markdown(panel.safe_md(", ".join(v["source_datasets"])))
                for sec in v["sections"]:
                    st.caption(sec["scope"]+" · "+str(sec["displayed_rows"])+" of "+str(sec["returned_rows"])+" returned records shown.")
            elif mode=="charts":
                if chart.build_charts(v):chart.draw(st,v)
                else:panel.render_business(st,v,pd)
            elif mode=="advice":
                groups=panel.group_recommendations(v["recommendations"])
                if not groups:st.caption("No evidence-backed review suggestion is available for this topic.")
                for group in groups:
                    r=group["card"]
                    with st.container(border=True):
                        st.markdown("**"+panel.safe_md(r["title"])+"**")
                        st.markdown(panel.safe_md(r["action"]))
                        st.caption("Proposed review owner: "+r["proposed_review_owner"])
                        for evidence in group["evidence"]:
                            rows=panel.recommendation_facts(v,evidence)
                            if rows:st.dataframe(pd.DataFrame(rows).fillna("Not in evidence"),hide_index=True,width="stretch")
                            else:st.markdown(panel.safe_md(panel.hide_refs(evidence["why"],v["citations"])))
                        st.caption(r["interpretation_boundary"])
            else:
                panel.render_business(st,v,pd);chart.draw(st,v)
        if t["components"] and mode in {"summary","charts","advice"}:
            st.caption("Independent evidence populations; no causal attribution, cross-domain sum or operational action.")

def render_turn(st,t):
    if t.get("cross_domain"):render_cross(st,t)
    else:chart.render_turn(st,t)

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text
def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask about one or more planning and logistics topics. I will ask for missing scopes; charts and requested recommendations use verified evidence.")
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
