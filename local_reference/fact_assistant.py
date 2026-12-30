"""Structured business facts and reviewed analytical dependencies; no new reads."""
import copy,re
from decimal import Decimal, localcontext
import relevance_panel as panel
import chart_assistant as chart
import scope_assistant as scope
import cross_assistant as cross
import entity_assistant as entity
import intent_assistant as intent

FACT_REQUESTS={
    "facts":{"show key business facts","show the key business facts","show business facts","show verified business facts","what are the key business facts"},
    "relationships":{"what do these numbers mean","what do these numbers tell us","what do these metrics tell us","explain the business implications","show analytical relationships","how do these metrics relate","explain these metrics","compare these metrics"},
    "causal":{"what caused these results","what caused these findings","what is the root cause of these results","do these results establish a cause"},
}
LEGACY=chart.LEGACY; OBS=chart.OBS; MODEL=chart.MODEL
CAPACITY={"legacy:capacity_bottlenecks":"peak_utilization_pct","legacy:rccp_resource_utilization":"utilization_pct"}
RANKED={"legacy:capacity_bottlenecks":"peak_utilization_pct","legacy:highest_risk_suppliers":"supplier_risk_score","logistics:modeled_high_contract_variability":"scenario_std_transit_days"}
SAFETY="legacy:safety_stock_analysis"; FORECAST="legacy:weekly_demand_plan"; EVENT=scope.FAMILY
def fact_request(q):
    if not isinstance(q,str) or any(x in q for x in (";","\n","\r")):return None
    n=scope.norm(q)
    return next((mode for mode,phrases in FACT_REQUESTS.items() if n in phrases),None)

def safe_unit(v):
    return v is None or (type(v) is str and len(v)<=80 and all(ord(c)>=32 for c in v))

def fmt(d):
    return panel.fmt_number(d)

def identity(c):
    return ", ".join(panel.metric_label(k)+": "+str(v) for k,v in c["row_identity"].items() if v is not None) or "Returned record "+str(c["row_number"])

def pct(c):
    return c["unit"] is None or (type(c["unit"]) is str and c["unit"].strip().lower() in {"","%","pct","percent","percentage"})

def equal_units(cs):
    return bool(cs) and all(c["unit"]==cs[0]["unit"] and c["source_datasets"]==cs[0]["source_datasets"] for c in cs)

def exact_value(c):
    return chart.finite(c["value"])

def relation(kind,cs,value,unit,text):
    return {"kind":kind,"dependencies":[c["fact_id"] for c in cs],"exact_value":None if value is None else format(value,"f"),
            "unit":unit,"interpretation":text}

def derive(group):
    # Every rule is scoped to ONE verified tool section (population, scenario,
    # source and row identity are not inferred from similar labels).
    key=group["tool_key"];p=group["population"];cs=group["facts"]
    rows={}
    for c in cs:rows.setdefault(c["row_number"],{})[c["column"]]=c
    out=[]
    with localcontext() as ctx:
        ctx.prec=64
        if key in CAPACITY and p==LEGACY:
            metric=CAPACITY[key]
            for r,g in sorted(rows.items()):
                c=g.get(metric)
                if not c or not pct(c):continue
                d=exact_value(c)
                if d is None or d<0:continue
                delta=d-Decimal(100)
                if delta>0:
                    msg=f"{identity(c)}: modeled utilization is {fmt(delta)} percentage points above the 100% planning capacity benchmark."
                elif delta<0:
                    msg=f"{identity(c)}: modeled utilization is {fmt(-delta)} percentage points below the 100% planning capacity benchmark."
                else:msg=f"{identity(c)}: modeled utilization equals the 100% planning capacity benchmark."
                out.append(relation("capacity_benchmark_gap",[c],delta,"percentage points",msg+" This is a modeled load/capacity comparison, not an observed service failure."))
        if key==SAFETY and p==LEGACY:
            for _,g in sorted(rows.items()):
                a,b=g.get("original_safety_stock"),g.get("optimized_safety_stock")
                if not a or not b or not equal_units([a,b]):continue
                x,y=exact_value(a),exact_value(b)
                if x is None or y is None or min(x,y)<0:continue
                delta=y-x; direction="higher" if delta>0 else "lower" if delta<0 else "unchanged"
                msg=f"{identity(a)}: the optimized safety stock is {direction} than the original by {fmt(abs(delta))}" if delta else f"{identity(a)}: original and optimized safety stock are equal"
                if delta and a["unit"]:msg+=" "+a["unit"]
                msg+=". This is one matched modeled record, not a network total or an approved inventory change."
                out.append(relation("matched_safety_stock_change",[a,b],delta,a["unit"],msg))
                if x>0:
                    ratio=((y-x)/x*100).quantize(Decimal("0.01"))
                    out.append(relation("matched_safety_stock_relative_change",[a,b],ratio,"percent (rounded to 2 decimals)",
                       f"{identity(a)}: the relative change from original to optimized safety stock is {fmt(ratio)}% (rounded)."))
        if key==EVENT and p==OBS and group["displayed_rows"]==group["returned_rows"]==1 and set(group["context"])=={"event_family"}:
            g=rows.get(1,{});a,b=g.get("median_elapsed_minutes"),g.get("p95_elapsed_minutes")
            if a and b and equal_units([a,b]) and a["unit"]=="minutes":
                x,y=exact_value(a),exact_value(b)
                if x is not None and y is not None and 0<=x<=y:
                    gap=y-x
                    out.append(relation("observed_p95_median_gap",[a,b],gap,"minutes",
                        f"For {group['context']['event_family']} events, the P95 elapsed time is {fmt(gap)} minutes above the median. This describes observed elapsed-time spread; it does not establish on-time performance or the cause of delays."))
        if key==FORECAST and p==LEGACY:
            vals=[c for c in cs if c["column"]=="projected_demand"]
            weeks=[chart.finite(c["row_identity"].get("forecast_week")) for c in vals]
            ds=[exact_value(c) for c in vals]
            if len(vals)>=2 and len(vals)==group["displayed_rows"] and equal_units(vals) and all(w is not None and w>=1 and w==w.to_integral_value() for w in weeks) and len(set(weeks))==len(weeks) and all(d is not None and d>=0 for d in ds):
                lo,hi=min(ds),max(ds);gap=hi-lo
                out.append(relation("forecast_shown_range",vals,gap,vals[0]["unit"],
                    f"The shown forecast weeks {'have equal projected demand' if gap==0 else 'differ in projected demand by a maximum-to-minimum range of '+fmt(gap)}. This is the shown planning forecast, not actual historical sales."))
        if key in RANKED and p==(MODEL if key.startswith("logistics:") else LEGACY):
            metric=RANKED[key];vals=[c for c in cs if c["column"]==metric]
            idfield={"legacy:capacity_bottlenecks":"resource_id","legacy:highest_risk_suppliers":"supplier_id","logistics:modeled_high_contract_variability":"contract_id"}[key]
            ids=[str(c["row_identity"].get(idfield) or "") for c in vals];ds=[exact_value(c) for c in vals]
            if len(vals)>=2 and len(vals)==group["displayed_rows"] and all(ids) and len(ids)==len(set(ids)) and equal_units(vals) and all(d is not None and d>=0 for d in ds):
                high=max(ds);ties=[c for c,d in zip(vals,ds) if d==high]
                names=", ".join(str(c["row_identity"][idfield]) for c in ties)
                msg=f"{names} {'tie for' if len(ties)>1 else 'has'} the highest {panel.metric_label(metric).lower()} among the {len(vals)} verified shown records: {panel.fact_value(ties[0])}. Not necessarily the highest across the entire network."
                out.insert(0,relation("highest_shown_metric",vals,high,vals[0]["unit"],msg))
    return out

def single_groups(t,component):
    if t.get("status") not in {"Answered","Memory"} or t.get("recommendations"):return []
    if t["status"]=="Memory" and t.get("turn_kind")!="replay_explain":return []
    cs=t.get("citations");sections=t.get("sections")
    if not cs or not sections:return []
    panel.require(len(cs)<=500 and len(sections)<=20,"Fact projection size")
    groups=[];seen=set()
    for i,s in enumerate(sections,1):
        key=s["tool_key"]
        checked=chart.section_citations(t,i,s)
        panel.require(checked is not None,"Section provenance invalid")
        if not checked:continue
        facts=[]
        for r,c in checked:
            panel.require(safe_unit(c["unit"]) and type(c["column"]) is str and type(c["row_identity"]) is dict
                and all(v is None or chart.label_value(v) is not None for v in c["row_identity"].values()),"Invalid fact identity or unit")
            f=copy.deepcopy(c);f.update(fact_id=f"C{component}/"+c["reference"],row_number=r,tool_key=key)
            panel.require(f["fact_id"] not in seen,"Duplicate fact identity")
            seen.add(f["fact_id"]);facts.append(f)
        g=dict(component=component,section=i,tool_key=key,title=s["title"],scope=s["scope"],context=copy.deepcopy(s["context"]),population=s["evidence_population"],
            displayed_rows=s["displayed_rows"],returned_rows=s["returned_rows"],facts=facts)
        g["relationships"]=derive(g);groups.append(g)
    panel.require(len(seen)==len(cs),"Unassigned or duplicate citations")
    return groups

def project(t):
    # Input is the existing validated public turn, never raw model output.
    try:
        if t.get("cross_domain"):
            if not ((t.get("status")=="Answered" and t.get("cross_mode")=="answer") or (t.get("status")=="Memory" and t.get("cross_mode")=="summary")):return []
            comps=t["components"]
            panel.require(1<=len(comps)<=3 and all(c["turn"]["status"]=="Answered" and c["turn"]["selected_tool_keys"]==[c["key"]] for c in comps),"Incomplete components")
            result=[g for j,c in enumerate(comps,1) for g in single_groups(c["turn"],j)]
        else:result=single_groups(t,1)
        return result
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):return []

def explain_groups(groups,mode):
    # User-facing text is built only from the verified projection. The
    # internal dependencies stay session-only and retain all exact values.
    if not groups:return "I do not have complete verified evidence for that interpretation. Ask for a specific approved analysis first."
    lines=["These findings use the previously verified analysis, with no new data queried."]
    if mode=="causal":
        lines.append("The available evidence describes outcomes and modeled relationships; it does not establish a root cause. A causal conclusion would require separately validated driver evidence.")
    if len({g["component"] for g in groups})>1:
        lines.append("Planning and logistics topics are kept separate. They do not establish a shared cause, a matched population or a combined total.")
    for g in groups:
        lines.append("**"+str(g["title"])+"**")
        if mode in ("relationships","causal") and g["relationships"]:
            # Prefer different types of relationships rather than repeating
            # several near-identical rows; preserve detail in private facts.
            chosen=[];kinds=set()
            for r in g["relationships"]:
                if r["kind"] not in kinds:chosen.append(r);kinds.add(r["kind"])
            for r in chosen[:3]:lines.append("- "+r["interpretation"])
        else:
            for c in g["facts"][:3]:
                lines.append("- "+identity(c)+" — "+panel.metric_label(c["column"])+": "+panel.fact_value(c)+".")
            if mode!="facts":lines.append("No reviewed numerical relationship is supported for these fields; the values are reported independently.")
        scope_text=panel.scope_text(g["context"]) if g["context"] else "Fixed approved population"
        lines.append(f"Scope: {scope_text}. {g['displayed_rows']} of {g['returned_rows']} returned rows displayed.")
    return "\n\n".join(lines)

class FactController(entity.EntityController):
    def _attach(self,t):
        groups=project(t)
        if groups:
            last=self.turns[-1]
            panel.require(last==t,"Fact turn history mismatch")
            last["business_facts"]=groups
            return copy.deepcopy(last)
        return t
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            # Original policy always runs before the reviewed alias.
            if not self.scope._policy(q):return super().ask(q)
            mode=fact_request(q)
            if mode is None:return self._attach(super().ask(q))
            before=self.counters()
            if self._has_pending() or not self._has_anchor():
                t=self.core._save(panel.dialogue_view(q,"Please complete a verified analysis first. I will not interpret an unresolved scope or reuse unrelated results.","facts_unavailable",status="Clarification"))
                panel.require(self.counters()==before,"Clarification used new evidence")
                return t
            # Revalidate the original full evidence through the existing
            # memory gate. Cross-domain summary keeps full isolated components.
            canonical="Could you recap those findings?" if self.last is not None else "Explain that"
            if not self.scope._policy(canonical):
                return self.core._save(panel.dialogue_view(q,"I cannot verify the prior evidence for this request.","facts_unavailable",status="Clarification"))
            t=super().ask(canonical)
            panel.require(self.counters()==before,"Fact replay performed new execution")
            if t["status"]!="Memory":return t
            groups=project(t)
            last=self.turns[-1];panel.require(last==t,"Fact replay history mismatch")
            last.update(question=q,fact_request=mode,business_facts=groups,
                        response=explain_groups(groups,mode))
            return copy.deepcopy(last)
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:return self._attach(super().analyze_scope(tid,key,offset))

def start_controller(root,config):return FactController(intent.chart.start_controller(root,config))

def render_turn(st,t):
    if not t.get("fact_request"):return cross.render_turn(st,t)
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        st.markdown(panel.safe_md(t["response"]),unsafe_allow_html=False)

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask about planning or logistics. Request business facts or analytical relationships after an analysis. Recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 20 Cell 3, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
