"""Natural business explanations rendered from verified facts, not free-form model claims."""
import copy
import relevance_panel as panel
import chart_assistant as chart
import cross_assistant as cross
import scope_assistant as scope
import intent_assistant as intent
import fact_assistant as facts

STYLES={
    "plain":{"explain that in simple terms","explain this in simple terms","explain those results in plain english",
        "explain the previous result in plain english","put that in plain english","what does that mean for our business",
        "what does this mean for our business","what is the business impact of these results","explain the business impact of these results"},
    "executive":{"give me an executive summary","give me an executive summary of that","summarize that for management",
        "summarize those findings for management","give me the executive takeaway","what is the executive takeaway"},
}
def style_request(q):
    if not isinstance(q,str) or any(x in q for x in (";","\n","\r")):return None
    n=scope.norm(q)
    return next((mode for mode,phrases in STYLES.items() if n in phrases),None)

def label(c):
    return facts.identity(c)
def value(c):
    d=facts.exact_value(c)
    return panel.fact_value({**c,"value":d}) if d is not None else panel.fact_value(c)
def metric(c):return panel.metric_label(c["column"]).lower()
def number(d):return panel.fmt_number(d)
def selection(group,kind):
    return next((r for r in group["relationships"] if r["kind"]==kind),None)
def related(group,r):
    src={c["fact_id"]:c for c in group["facts"]}
    panel.require(r["dependencies"] and len(set(r["dependencies"]))==len(r["dependencies"]) and set(r["dependencies"])<=set(src),"Invalid fact dependencies")
    return [src[k] for k in r["dependencies"]]
def same_row(group,c):
    return [x for x in group["facts"] if x["row_number"]==c["row_number"] and x["row_identity"]==c["row_identity"]]
def line(text,dependencies):
    panel.require(text and dependencies,"Unsupported business statement")
    return dict(text=text,dependencies=list(dict.fromkeys(c["fact_id"] if isinstance(c,dict) else c for c in dependencies)))
def scope_note(g):
    ctx=panel.scope_text(g["context"]) if g["context"] else "Fixed approved planning population" if g["population"]==facts.LEGACY else "Approved evidence population"
    pop={facts.LEGACY:"Planning snapshot",facts.OBS:"Observed events",facts.MODEL:"Modeled scenario"}.get(g["population"],"Approved evidence")
    return f"{pop} · {ctx}. {g['displayed_rows']} of {g['returned_rows']} returned rows shown. {g['scope']}"

def build_group(g,style):
    key=g["tool_key"];cs=g["facts"];relations=g["relationships"]
    panel.require(cs and all(c["tool_key"]==key for c in cs),"Missing or inconsistent facts")
    allowed={c["fact_id"] for c in cs}
    panel.require(len(allowed)==len(cs) and all(set(r["dependencies"])<=allowed and r["dependencies"] for r in relations),"Relationship outside group")
    statements=[];rank=selection(g,"highest_shown_metric")
    if rank is not None:
        # Highest is explicitly limited to the comparable shown records; ties
        # remain ties. Use unrounded Decimal values when matching the peak.
        xs=related(g,rank);d=chart.finite(rank["exact_value"])
        ties=[c for c in xs if facts.exact_value(c)==d]
        panel.require(ties,"Missing highest fact")
        idfield={"legacy:capacity_bottlenecks":"resource_id","legacy:highest_risk_suppliers":"supplier_id",
            "logistics:modeled_high_contract_variability":"contract_id"}.get(key)
        panel.require(idfield is not None and all(c["row_identity"].get(idfield) is not None for c in ties),"Unreviewed ranking")
        names=", ".join(str(c["row_identity"][idfield]) for c in ties)
        desc={"resource_id":"modeled peak utilization","supplier_id":"supplier risk score","contract_id":"modeled transit-time variability"}[idfield]
        statements.append(line(f"{names} {'tie for' if len(ties)>1 else 'has'} the highest {desc} among the {len(xs)} verified shown records at {value(ties[0])}.",xs))
        if key=="legacy:capacity_bottlenecks":
            matched=[r for r in relations if r["kind"]=="capacity_benchmark_gap" and r["dependencies"]==[ties[0]["fact_id"]]]
            if matched:
                r=matched[0];gap=chart.finite(r["exact_value"]);panel.require(gap is not None,"Invalid benchmark")
                if gap>0:
                    msg=f"The modeled load exceeds available planning capacity by {number(gap)} percentage points, indicating a potential bottleneck in the plan."
                elif gap<0:
                    msg=f"The modeled peak is {number(-gap)} percentage points below the 100% planning capacity benchmark; that does not establish that every resource is unconstrained."
                else:msg="The modeled peak equals available planning capacity at the 100% benchmark."
                statements.append(line(msg,r["dependencies"]))
            boundary="This is modeled capacity utilization, not observed operational performance or a network-wide conclusion."
        elif key.startswith("logistics:"):
            boundary="Variability describes the modeled spread of transit time, not observed delay frequency, on-time performance or a verified cause."
        else:
            boundary="This is a relative risk ranking in the shown planning records, not a prediction of a supplier failure."
    elif key==facts.SAFETY and selection(g,"matched_safety_stock_change"):
        r=selection(g,"matched_safety_stock_change");a,b=related(g,r)
        panel.require(a["column"]=="original_safety_stock" and b["column"]=="optimized_safety_stock","Unexpected safety stock operands")
        d=chart.finite(r["exact_value"]);panel.require(d is not None,"Invalid delta")
        statements.append(line(f"For {label(a)}, the modeled safety stock changes from {value(a)} to {value(b)}.",[a,b]))
        if d!=0:
            direction="increase" if d>0 else "decrease"
            delta_text=f"That is a modeled {direction} of {number(abs(d))}"+(" "+r["unit"] if r["unit"] else "")
            ratio=next((x for x in relations if x["kind"]=="matched_safety_stock_relative_change" and x["dependencies"]==r["dependencies"]),None)
            if ratio:
                rel=chart.finite(ratio["exact_value"]);panel.require(rel is not None,"Invalid relative change")
                delta_text+=f" ({number(abs(rel))}% relative to the original, rounded)"
            statements.append(line(delta_text+".",r["dependencies"]))
        else:statements.append(line("There is no modeled change for this matched record.",r["dependencies"]))
        boundary="This is one matched planning record, not a network total or an approved inventory policy change."
    elif key==facts.EVENT and selection(g,"observed_p95_median_gap"):
        r=selection(g,"observed_p95_median_gap");a,b=related(g,r)
        statements.append(line(f"For {g['context']['event_family']} events, the median elapsed time is {value(a)} and the 95th percentile (P95) is {value(b)}.",[a,b]))
        statements.append(line(f"The P95 is {number(chart.finite(r['exact_value']))} minutes above the median. This describes the spread between typical and longer elapsed times.",r["dependencies"]))
        boundary="Elapsed time alone does not establish on-time performance, a delivery service-level agreement or the cause of delays."
    elif key==facts.FORECAST and selection(g,"forecast_shown_range"):
        r=selection(g,"forecast_shown_range");xs=related(g,r);d=chart.finite(r["exact_value"])
        if d==0:
            statements.append(line(f"The {len(xs)} shown forecast weeks have the same projected demand, {value(xs[0])} per shown week.",xs))
        else:
            low=min(xs,key=facts.exact_value);high=max(xs,key=facts.exact_value)
            statements.append(line(f"The shown weekly forecast ranges from {value(low)} to {value(high)}, a difference of {number(d)}"+(" "+r["unit"] if r["unit"] else "")+".",xs))
        boundary="These are planning forecasts, not actual sales or a prediction of future forecast error."
    elif key in facts.CAPACITY and selection(g,"capacity_benchmark_gap"):
        r=selection(g,"capacity_benchmark_gap");c=related(g,r)[0]
        statements.append(line(f"For {label(c)}, the modeled utilization is {value(c)}.",[c]))
        statements.append(line(r["interpretation"],r["dependencies"]))
        boundary="This is one shown planning record; it does not establish observed congestion or a network total."
    else:
        # Generic fallback: first verified returned record, not a ranking,
        # sum, aggregate, severity label, or diagnosis. Prefer same-row facts.
        a=cs[0];xs=same_row(g,a)[:2]
        if key==facts.EVENT:
            preferred=[next((c for c in cs if c["column"]==name),None) for name in ("mean_elapsed_minutes","median_elapsed_minutes","p95_elapsed_minutes")]
            preferred=[c for c in preferred if c is not None]
            if preferred:xs=preferred[:2]
        lead="; ".join(metric(c)+" is "+value(c) for c in xs)
        statements.append(line(f"For {label(xs[0])}, {lead}.",xs))
        if g["population"]==facts.OBS:boundary="These are observed elapsed-time or event measures; the available values do not establish a cause or on-time performance."
        elif g["population"]==facts.MODEL:boundary="These are modeled scenario results, not observed operational outcomes."
        else:boundary="These values describe the shown planning records. No broader total, ranking or causal explanation is established."
    # Executive mode limits each topic to one evidence-backed conclusion;
    # the scope and boundary remain visible. Plain mode explains the relation.
    if style=="executive":
        # Retain the primary result plus a reviewed implication when available.
        statements=[line(" ".join(x["text"] for x in statements[:2]),[dep for x in statements[:2] for dep in x["dependencies"]])]
    panel.require(all(set(x["dependencies"])<=allowed for x in statements),"Unsupported narrative dependencies")
    return dict(component=g["component"],section=g["section"],tool_key=key,title=g["title"],statements=statements,
        scope_note=scope_note(g),boundary=boundary)

def compose(t,style="standard"):
    # Rebuild the facts from the accepted citation projection and ensure the
    # presentation is complete. Never promote partial evidence or advice.
    try:
        if style not in {"standard","plain","executive"} or t.get("status") not in {"Answered","Memory"} or t.get("recommendations"):return None
        if t.get("status")=="Memory" and style=="standard":return None
        groups=facts.project(t)
        if not groups or t.get("business_facts")!=groups:return None
        if t.get("cross_domain"):
            comps=t["components"]
            if len(groups)!=sum(len(c["turn"]["sections"]) for c in comps) or {g["component"] for g in groups}!=set(range(1,len(comps)+1)):return None
        elif len(groups)!=len(t["sections"]):return None
        blocks=[build_group(g,style) for g in groups]
        multi=len({g["component"] for g in groups})>1
        return dict(style=style,blocks=blocks,reused=t["status"]=="Memory",independent_topics=multi,
            boundary="These topics come from independent evidence populations. They do not establish a combined total or a common cause." if multi else "")
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):return None

def narrative(p):
    if not p:return ""
    lines=[]
    if p["style"]=="plain":lines.append("In simple terms:")
    if p["style"]=="executive":lines.append("**Executive summary**")
    if p["reused"]:lines.append("Based on your previous verified analysis; no new data queried.")
    if p["boundary"]:lines.append(p["boundary"])
    for b in p["blocks"]:
        if len(p["blocks"])>1:lines.append("**"+b["title"]+"**")
        lines+= [s["text"] for s in b["statements"]]
        lines.extend((b["boundary"],b["scope_note"]))
    return "\n\n".join(lines)

class ResponseController(facts.FactController):
    def _present(self,t):
        if t["status"]!="Answered" or t.get("fact_request"):return t
        p=compose(t)
        if not p:return t
        last=self.turns[-1];panel.require(last==t,"Business response history mismatch")
        # Preserve the existing accepted response, raw facts, chart metadata
        # and recommendations. Only add the presentation plan.
        last["business_response"]=p
        return copy.deepcopy(last)
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not self.scope._policy(q):return super().ask(q)
            mode=style_request(q)
            if mode is None:return self._present(super().ask(q))
            before=self.counters()
            canonical="What do these numbers mean?"
            if not self.scope._policy(canonical):
                return self.core._save(panel.dialogue_view(q,"I cannot verify prior evidence for that explanation.","response_unavailable",status="Clarification"))
            # Reuse the full previously verified facts through Cell 3's
            # existing memory gate; no speculative reads and no LLM prose.
            t=super().ask(canonical)
            panel.require(self.counters()==before,"Explanation unexpectedly performed execution")
            last=self.turns[-1];panel.require(last==t,"Response replay history mismatch")
            if t["status"] in {"Blocked","Failed"}:return t
            last["question"]=q
            if t["status"]=="Memory":
                p=compose(t,mode)
                if p:
                    last["business_response"]=p
                    last["presentation_request"]=mode
                    last["response"]=narrative(p)
            return copy.deepcopy(last)
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:return self._present(super().analyze_scope(tid,key,offset))

def start_controller(root,config):return ResponseController(intent.chart.start_controller(root,config))

def render_turn(st,t):
    p=t.get("business_response")
    if not p:return facts.render_turn(st,t)
    # Recompute the plan; if it no longer agrees with the verified turn, fall
    # back to accepted Cell 3 rendering instead of displaying altered claims.
    if compose(t,p.get("style"))!=p:return facts.render_turn(st,t)
    import pandas as pd
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        st.markdown(panel.safe_md(narrative(p)),unsafe_allow_html=False)
        if p["style"]=="standard":
            # Keep all verified tables and any existing charts, with no
            # duplicated generic answer and no additional technical panels.
            ts=[c["turn"] for c in t["components"]] if t.get("cross_domain") else [t]
            for v in ts:
                display=panel.business_presentation({**v,"question":v.get("analysis_question",v["question"])})
                if display:
                    for b in display["blocks"]:
                        st.markdown("**"+panel.safe_md(b["title"])+"**",unsafe_allow_html=False)
                        st.dataframe(pd.DataFrame(b["rows"]).fillna("Not in evidence"),hide_index=True,width="stretch")
                        if b.get("note"):st.caption(b["note"])
                else:
                    st.markdown(panel.safe_md(panel.hide_refs(v["response"],v["citations"])),unsafe_allow_html=False)
                chart.draw(st,v)

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask about planning or logistics, or request a plain-English explanation or executive summary. Recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 20 Cell 4, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
