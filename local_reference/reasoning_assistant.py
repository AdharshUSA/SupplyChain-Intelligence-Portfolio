"""Reviewed multi-step BI workflows and evidence-dependent synthesis.
Uses existing CrossController for all approved reads; no new SQL or model routes.
"""
import copy
from decimal import Decimal, localcontext
import relevance_panel as panel
import memory_assistant as memory
import response_assistant as response
import fact_assistant as facts
import cross_assistant as cross
import scope_assistant as scope
import chart_assistant as chart
import intent_assistant as intent

DEMAND=facts.FORECAST
CAPACITY="legacy:capacity_bottlenecks"
STOCK="legacy:stockout_risk_by_store"
EVENT=scope.FAMILY
VAR=scope.VARIABILITY
WORKFLOWS={
 "can we meet projected demand":"Review demand and capacity",
 "can our supply chain meet projected demand":"Review demand and capacity",
 "can our supply chain meet the forecast":"Review demand and capacity",
 "assess supply chain planning readiness":"Analyze demand, inventory risk, and capacity bottlenecks",
 "assess planning readiness":"Analyze demand, inventory risk, and capacity bottlenecks",
 "review demand capacity and inventory readiness":"Analyze demand, inventory risk, and capacity bottlenecks",
 "which observed process takes longer pickup or delivery":"Compare pickup and delivery elapsed time",
 "compare baseline and severe stress transit variability":"Compare modeled transit variability under baseline and modeled transit variability under severe stress",
 "compare baseline and variability 50 transit variability":"Compare modeled transit variability under baseline and modeled transit variability under variability 50",
}
REPLAY={"what can we conclude from these findings","what is the overall business conclusion","what can we conclude from this analysis",
        "compare the two results","compare the two scenarios","what do these findings mean together","show the business assessment"}
def request(q):
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    # Exact full utterances only. Preserve filters, identifiers and other clauses.
    n=scope.norm(q)
    if n in WORKFLOWS:return "fresh",WORKFLOWS[n]
    if n in REPLAY:return "replay",None
    return None

def claim(kind,text,cs):
    panel.require(cs and text,"Unbacked analytical claim")
    deps=list(dict.fromkeys(c["fact_id"] for c in cs))
    return dict(kind=kind,text=text,dependencies=deps)

def one(groups,key):
    g=[x for x in groups if x["tool_key"]==key]
    return g[0] if len(g)==1 else None

def subset(g,metric):
    return [c for c in g["facts"] if c["column"]==metric and facts.exact_value(c) is not None]

def compatible(cs):
    return facts.equal_units(cs) and all(facts.exact_value(c) is not None and facts.exact_value(c)>=0 for c in cs)

def delta(a,b):
    with localcontext() as ctx:
        ctx.prec=64
        return facts.exact_value(b)-facts.exact_value(a)

def event_comparison(groups):
    if len(groups)!=2 or any(g["tool_key"]!=EVENT or g["population"]!=facts.OBS or g["displayed_rows"]!=g["returned_rows"] or g["returned_rows"]!=1 or set(g["context"])!={"event_family"} for g in groups):return []
    by={g["context"]["event_family"]:g for g in groups}
    if set(by)!={"pickup","delivery"}:return []
    out=[]
    for col,label in (("median_elapsed_minutes","Median"),("mean_elapsed_minutes","Mean"),("p95_elapsed_minutes","P95")):
        a=subset(by["pickup"],col);b=subset(by["delivery"],col)
        if len(a)!=1 or len(b)!=1 or not compatible(a+b) or a[0]["unit"]!="minutes":continue
        x,y=a[0],b[0];d=delta(x,y)
        gap=("Delivery is "+response.number(abs(d))+" minutes "+("higher" if d>0 else "lower")+" than pickup." if d else "The two displayed statistics are equal.")
        out.append(claim("observed_statistic_difference",f"{label} elapsed time: pickup {response.value(x)}, delivery {response.value(y)}. {gap}",[x,y]))
    return out

def scenario_comparison(groups):
    if len(groups)!=2 or any(g["tool_key"]!=VAR or g["population"]!=facts.MODEL or set(g["context"])!={"scenario_id"} for g in groups):return []
    baseline=[g for g in groups if g["context"]["scenario_id"]=="BASELINE"]
    if len(baseline)!=1:return []
    a=baseline[0];b=next(g for g in groups if g is not a)
    other=b["context"]["scenario_id"]
    if other=="BASELINE" or other not in scope.SCENARIO_NAMES:return []
    def index(g):
        vals=subset(g,"scenario_std_transit_days")
        ids=[c["row_identity"].get("contract_id") for c in vals]
        # No row-number joins or duplicate identifiers; all compared records
        # must carry the verified metric and a unique contract identity.
        if len(vals)!=g["displayed_rows"] or not all(type(k) is str and k for k in ids) or len(set(ids))!=len(ids):return {}
        return dict(zip(ids,vals))
    def comparable_identity(c,g):
        identity=dict(c["row_identity"])
        # Scenario is explicitly the changed dimension, not a join key.
        if "scenario_id" in identity:
            if identity["scenario_id"]!=g["context"]["scenario_id"]:return None
            identity.pop("scenario_id")
        return identity
    ai,bi=index(a),index(b);common=sorted(set(ai)&set(bi));pairs=[]
    for ident in common:
        x,y=ai[ident],bi[ident]
        if not compatible([x,y]) or x["unit"]!="days" or comparable_identity(x,a) is None or comparable_identity(x,a)!=comparable_identity(y,b):continue
        pairs.append((ident,x,y,delta(x,y)))
    # Explicitly scope to shared shown records, never the full network.
    out=[]
    for ident,x,y,d in pairs[:5]:
        msg=("increases" if d>0 else "decreases")
        text=f"Contract {ident}: baseline {response.value(x)}, {other} {response.value(y)}. "
        text+=f"Modeled standard deviation {msg} by {response.number(abs(d))} days." if d else "Modeled standard deviation is unchanged."
        out.append(claim("matched_scenario_difference",text,[x,y]))
    return out

def planning_claims(groups):
    out=[]
    g=one(groups,DEMAND)
    if g and g["population"]==facts.LEGACY:
        r=response.selection(g,"forecast_shown_range")
        if r:
            cs=response.related(g,r)
            out.append(claim("forecast_range",r["interpretation"],cs))
    g=one(groups,CAPACITY)
    if g and g["population"]==facts.LEGACY:
        xs=memory.ranked(g)
        if xs:
            n=sum(facts.exact_value(c)>100 for c in xs)
            peak=facts.exact_value(xs[0]);ties=[c for c in xs if facts.exact_value(c)==peak]
            ids=", ".join(str(c["row_identity"]["resource_id"]) for c in ties)
            out.append(claim("shown_capacity_benchmark",f"{n} of {len(xs)} verified shown resources exceed the 100% modeled peak capacity benchmark. Highest shown utilization: {response.value(xs[0])} ({ids}).",xs))
    g=one(groups,STOCK)
    if g and g["population"]==facts.LEGACY:
        xs=subset(g,"projected_shortage_units")
        # The source grain may have multiple risk categories per store, so
        # report the largest shown row rather than claiming the highest store.
        if xs and len(xs)==g["displayed_rows"] and len({c["row_number"] for c in xs})==len(xs) and compatible(xs):
            high=max(facts.exact_value(c) for c in xs)
            ties=[c for c in xs if facts.exact_value(c)==high]
            out.append(claim("shown_shortage_record","Largest shown projected shortage record: "+response.value(ties[0])+" ("+"; ".join(facts.identity(c) for c in ties)+"). This is modeled exposure, not actual lost sales or a network shortage total.",xs))
    return out

def assessment(t):
    """Generate a verifiable plan from complete independently validated groups."""
    if not t.get("cross_domain") or t.get("status") not in {"Answered","Memory"} or t.get("recommendations"):return None
    try:
        groups=memory.verified_groups(t)
        if len(groups)<2 or len({g["component"] for g in groups})<2:return None
        if any(not g["facts"] for g in groups):return None
        keys={g["tool_key"] for g in groups}
        claims=planning_claims(groups)
        comparisons=event_comparison(groups) or scenario_comparison(groups)
        claims.extend(comparisons)
        if keys=={EVENT}:
            title="Observed elapsed-time comparison"
            limits="Pickup and delivery are distinct observed event populations. Their elapsed-time statistics can be contrasted, but this does not establish on-time rates, causal drivers, equal process definitions or service-level performance."
            if not comparisons:limits+=" Comparable elapsed-time metrics are unavailable in the verified returned evidence."
        elif keys=={VAR}:
            title="Modeled transit sensitivity comparison"
            limits="Comparisons apply only to matched contract identities with compatible metrics in both shown scenario results, not the full network, actual carrier performance or realized impact."
            if not comparisons:limits+=" No qualifying matched contract records are available in the shown evidence."
        elif {DEMAND,CAPACITY}<=keys:
            title="Demand and capacity readiness assessment"
            limits="The forecasts and modeled capacity records describe different planning grains. They can identify indicators of potential constraints, but do not establish feasible fulfillment or the size of a network shortfall. A feasibility conclusion needs matched demand, resource requirements, time periods, and capacity constraints."
            if STOCK in keys:limits+=" Projected shortage records are a separate modeled exposure indicator, not proof that capacity constraints caused stockouts."
        else:
            title="Coordinated business assessment"
            limits="The topics are separate verified evidence populations. No shared cause, cross-domain total or combined operational decision is established."
        # Include each independent step's primary verified takeaway even if
        # it has no reviewed derived relationship. Use Cell 4's guarded logic.
        steps=[]
        for g in groups:
            p=response.build_group(g,"executive")
            steps.append(dict(title=p["title"],statements=p["statements"],scope_note=p["scope_note"],boundary=p["boundary"]))
        allowed={c["fact_id"] for g in groups for c in g["facts"]}
        panel.require(all(x["dependencies"] and set(x["dependencies"])<=allowed for x in claims),"Assessment dependency mismatch")
        return dict(title=title,steps=steps,claims=claims,limits=limits,reused=t["status"]=="Memory")
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):return None

def narrative(plan):
    lines=["**"+plan["title"]+"**"]
    if plan["reused"]:lines.append("Based on the previous verified analysis. No new analytical query was run.")
    for n,s in enumerate(plan["steps"],1):
        lines.append(f"**Step {n}: {s['title']}**")
        lines.extend(x["text"] for x in s["statements"])
        lines.extend((s["boundary"],s["scope_note"]))
    if plan["claims"]:
        lines.append("**Combined interpretation**")
        lines.extend(c["text"] for c in plan["claims"])
    lines.append("**What the evidence can and cannot establish**")
    lines.append(plan["limits"])
    return "\n\n".join(lines)

class ReasoningController(memory.MemoryController):
    def _attach_assessment(self,t):
        if t["status"]!="Answered":return t
        p=assessment(t)
        if p is None:return t
        last=self.turns[-1];panel.require(last==t,"Assessment history mismatch")
        last["reasoning_assessment"]=p
        return copy.deepcopy(last)
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            # Original policy is consulted before reviewed workflow translation.
            if not self.scope._policy(q):return super().ask(q)
            req=request(q)
            if req is None:return self._attach_assessment(super().ask(q))
            if req[0]=="fresh":
                canonical=req[1];tasks=cross.parse_workflow(canonical)
                panel.require(tasks and 2<=len(tasks)<=3,"Invalid reviewed workflow")
                if not self.scope._policy(canonical):return super().ask(q)
                t=super().ask(canonical)
                if t["status"] in {"Blocked","Failed"}:return t
                last=self.turns[-1];panel.require(last==t,"Workflow history mismatch")
                if t["status"]=="Answered":
                    panel.require(t.get("cross_domain") and [c["key"] for c in t["components"]]==[x["key"] for x in tasks],"Reviewed workflow result mismatch")
                    for x,c in zip(tasks,t["components"]):
                        panel.require(set(c["turn"]["context"])==set(x["explicit"]) and all(scope.approved_match(k,v,c["turn"]["context"][k]) for k,v in x["explicit"].items()),"Reviewed workflow scope mismatch")
                last["question"]=q
                return self._attach_assessment(copy.deepcopy(last))
            before=self.counters()
            if self._has_pending() or self.last is None:
                t=self.core._save(panel.dialogue_view(q,"Please complete a coordinated analysis of two or three topics first. I cannot assess unrelated or incomplete results together.","reasoning_missing",status="Clarification"))
                panel.require(self.counters()==before,"Unexpected synthesis execution")
                return t
            t=super().ask("What do these numbers mean?")
            panel.require(self.counters()==before,"Synthesis unexpectedly queried data")
            if t["status"] in {"Blocked","Failed"}:return t
            last=self.turns[-1];panel.require(last==t,"Assessment replay history mismatch")
            p=assessment(t)
            if p is None:
                last.clear();last.update(panel.dialogue_view(q,"The earlier evidence is incomplete or incompatible for a coordinated assessment.","reasoning_missing",status="Clarification"))
            else:
                last.update(question=q,response=narrative(p),reasoning_assessment=p)
                last.pop("business_response",None)
            return copy.deepcopy(last)

def start_controller(root,config):return ReasoningController(intent.chart.start_controller(root,config))

def render_turn(st,t):
    p=t.get("reasoning_assessment")
    if not p:return memory.render_turn(st,t)
    if assessment(t)!=p:return memory.render_turn(st,t)
    import pandas as pd
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        st.markdown(panel.safe_md(narrative(p)),unsafe_allow_html=False)
        # On fresh coordinated analysis preserve original verified tables/charts.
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
from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question or request a coordinated assessment of planning and logistics. Recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 20 Cell 6, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
