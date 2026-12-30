"""Cross-domain insight review: separate populations, exact dependencies, no causal inference."""
import copy
import exception_assistant as exceptions
import relevance_panel as panel
import scope_assistant as scope
import memory_assistant as memory
import response_assistant as response
import fact_assistant as facts

monitoring=exceptions.monitoring
reporting=exceptions.reporting
workflow=exceptions.workflow
composed=exceptions.composed
CANONICAL="Plan a review of capacity bottlenecks and modeled transit variability"
KEYS=("legacy:capacity_bottlenecks","logistics:modeled_high_contract_variability")
PLAN={"plan cross-domain insight review","plan a cross-domain insight review","plan supply chain insight review"}
INSIGHTS={"show cross-domain insights","summarize cross-domain insights","show cross domain insights","show integrated business insights"}
BOUNDARY="Planning and logistics evidence use independent populations and scopes. Reviewing them together does not establish a matched resource/contract, combined total, network-wide risk score, service-level result or shared cause."
POP_LABELS={facts.LEGACY:"V1 planning snapshot",facts.OBS:"V2 observed events",facts.MODEL:"V2 modeled scenario"}

def request(q):
    if not isinstance(q,str) or any(x in q for x in (";","\n","\r")):return None
    n=scope.norm(q)
    return "plan" if n in PLAN else "insights" if n in INSIGHTS else None

def cue(q):
    if not isinstance(q,str):return False
    n=scope.norm(q)
    return any(n.startswith(x+" ") or n.startswith(x+";") for x in PLAN|INSIGHTS)

def draft_contract(d):
    try:
        expected=composed.compose_request(CANONICAL)
        return bool(d and d["goal"]==expected["goal"] and d["tasks"]==expected["tasks"]
            and tuple(x["key"] for x in d["tasks"])==KEYS and all(x["explicit"]=={} for x in d["tasks"]))
    except (KeyError,TypeError,ValueError,AttributeError):return False

def population_ok(g):
    k=g["tool_key"];p=g["population"];ctx=g["context"]
    if k.startswith("legacy:"):return p==facts.LEGACY and ctx=={}
    if not k.startswith("logistics:") or p not in {facts.OBS,facts.MODEL} or not ctx:return False
    # Verify the known scope contracts explicitly; other approved logistics
    # groups remain descriptive, using their existing verified population.
    if k==KEYS[1]:return p==facts.MODEL and set(ctx)=={"scenario_id"} and bool(ctx["scenario_id"])
    if k==facts.EVENT:return p==facts.OBS and ctx in ({"event_family":"pickup"},{"event_family":"delivery"})
    return True

def insight_plan(t):
    try:
        if t.get("status")!="Memory" or t.get("cross_domain") is not True or t.get("cross_mode")!="summary" or t.get("recommendations") or t.get("decision_support"):return None
        groups=memory.verified_groups(t)
        if not groups or not all(population_ok(g) for g in groups):return None
        if not {facts.LEGACY} <= {g["population"] for g in groups} or not any(g["population"] in {facts.OBS,facts.MODEL} for g in groups):return None
        review=exceptions.exception_report(t)
        if review is None or len(review["sections"])!=len(groups):return None
        sections=[]
        for g,s in zip(groups,review["sections"]):
            if (g["component"],g["section"],g["tool_key"],g["population"],g["context"])!=(s["component"],s["section"],s["tool_key"],s["population"],s["context"]):return None
            allowed={x["fact_id"]:x for x in g["facts"]}
            statements=[];boundary=""
            if s["rule_id"] is not None:
                rule=next(r for r in monitoring.RULES if r["id"]==s["rule_id"])
                source=[c for c in g["facts"] if c["column"]==rule["metric"]]
                if s["exceptions"]:
                    peak=s["exceptions"][0]
                    tied=[x for x in s["exceptions"] if x["value"]==peak["value"] or facts.exact_value(allowed[x["dependencies"][0]])==facts.exact_value(allowed[peak["dependencies"][0]])]
                    unit="%" if peak["unit"]=="%" else " units"
                    statements.append(response.line(
                        f"{len(s['exceptions'])} of {s['evaluated']} evaluated shown records exceed {s['criterion'].removeprefix('> ')}. "
                        f"Highest breached value: {peak['value']}{unit} ({len(tied)} record(s) at this value).",
                        source))
                elif source:
                    msg=(f"No breach was found among {s['evaluated']} evaluated shown records." if s["evaluated"] else "No displayed record could be evaluated against the configured threshold.")
                    statements.append(response.line(msg,source))
                boundary=s["boundary"]+" No conclusion is made about records not evaluated."
            elif g["tool_key"]==KEYS[1]:
                valid=[c for c in g["facts"] if c["column"]=="scenario_std_transit_days" and c["unit"]=="days" and c["row_identity"].get("contract_id") and facts.exact_value(c) is not None and facts.exact_value(c)>=0]
                # Rank only if every shown record has one compatible metric and
                # unique contract ID; otherwise state the available value only.
                if valid and len(valid)==g["displayed_rows"] and len({c["row_number"] for c in valid})==len(valid) and len({c["row_identity"]["contract_id"] for c in valid})==len(valid) and facts.equal_units(valid):
                    high=max(facts.exact_value(c) for c in valid)
                    ties=[c for c in valid if facts.exact_value(c)==high]
                    names=", ".join(str(c["row_identity"]["contract_id"]) for c in ties)
                    statements.append(response.line(f"{names} {'tie for' if len(ties)>1 else 'has'} the highest modeled transit-time standard deviation among {len(valid)} shown contracts: {format(high,'f')} days.",valid))
                elif valid:
                    c=valid[0]
                    statements.append(response.line(f"For {c['row_identity']['contract_id']}, modeled transit-time standard deviation is {format(facts.exact_value(c),'f')} days. The shown values are not sufficient for a comparable ranking.",[c]))
                boundary="This is modeled transit variability, not observed delays or carrier service-level performance."
            elif g["tool_key"]==facts.EVENT and response.selection(g,"observed_p95_median_gap"):
                b=response.build_group(g,"executive");statements=b["statements"];boundary=b["boundary"]
            else:
                # Other verified sources are descriptive. Reuse only the
                # already reviewed statement builder; never invent a threshold.
                b=response.build_group(g,"executive");statements=b["statements"];boundary=b["boundary"]
            if any(not x["dependencies"] or not set(x["dependencies"])<=set(allowed) for x in statements):return None
            entry={k:copy.deepcopy(g[k]) for k in ("component","section","tool_key","title","context","population","displayed_rows","returned_rows")}
            entry.update(population_label=POP_LABELS[g["population"]],state=s["state"],criterion=s.get("criterion"),
                         evaluated=s["evaluated"],unavailable=s["unavailable"],not_shown=s["not_shown"],
                         breach_count=len(s["exceptions"]) if s["rule_id"] else None,
                         statements=statements,boundary=boundary or "No reviewed conclusion is available for this section.",
                         scope_note=response.scope_note(g))
            sections.append(entry)
        has_exception=any(s["state"]=="Exceptions found" for s in sections if s["population"]==facts.LEGACY)
        has_model=any(s["population"]==facts.MODEL for s in sections)
        headline=("The selected planning records contain threshold exceptions." if has_exception else "The selected planning evidence is summarized below; unevaluated or unconfigured records are not established as safe.")
        headline+=" Review these independently alongside the "+("selected modeled logistics scenario(s)" if has_model else "selected observed logistics events")+"."
        return dict(headline=headline,sections=sections,boundary=BOUNDARY,evidence_fingerprint=memory.fingerprint(groups))
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError,AssertionError,StopIteration):return None

def table_rows(p):
    return [{"Topic":s["title"],"Evidence":s["population_label"],"Scope":panel.scope_text(s["context"]) if s["context"] else "Fixed planning snapshot",
             "Shown / returned":f"{s['displayed_rows']} / {s['returned_rows']}",
             "Threshold review":s["state"],
             "Breaches / evaluated":f"{s['breach_count']} / {s['evaluated']}" if s["breach_count"] is not None else "Not configured"} for s in p["sections"]]

class InsightController(exceptions.ExceptionController):
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            mode=request(q)
            if mode is None and not cue(q):return super().ask(q)
            if not self.scope._policy(q):return super().ask(q)
            before=self.counters()
            if mode=="plan":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending():
                    t=self._message(q,"Complete or cancel the pending analysis or workflow first.","insight_pending")
                elif not self.scope._policy(CANONICAL):
                    t=self._message(q,"The approved insight plan cannot be authorized.","insight_unavailable")
                else:
                    t=super().ask(CANONICAL)
                    panel.require(self.turns[-1]==t,"Insight draft history mismatch")
                    last=self.turns[-1]
                    if t["status"]=="Clarification" and self.pending_workflow is None and draft_contract(self.draft):
                        last["question"]=q
                        last["insight_draft_proposed"]=True
                        last["response"]+="\n\nAfter selecting the transit scenario and running the workflow, ask Show cross-domain insights."
                        t=copy.deepcopy(last)
                    elif t["status"] not in {"Blocked","Failed"}:
                        self._forget_workflow_context()
                        last.clear();last.update(panel.dialogue_view(q,"The exact two-topic insight workflow could not be prepared.","insight_unavailable",status="Clarification"))
                        t=copy.deepcopy(last)
            elif mode=="insights":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending() or not self._has_anchor():
                    t=self._message(q,"Complete a verified planning and logistics analysis first. Try Plan cross-domain insight review. I will not reuse unresolved or unrelated evidence.","insight_missing")
                elif not self.scope._policy("Show key business facts"):
                    t=self._message(q,"The current evidence cannot be reverified.","insight_missing")
                else:
                    t=super().ask("Show key business facts")
                    panel.require(self.turns[-1]==t,"Insight replay history mismatch")
                    last=self.turns[-1]
                    if t["status"] not in {"Blocked","Failed"}:
                        last["question"]=q
                        p=insight_plan(last)
                        if p is None:
                            last.clear();last.update(panel.dialogue_view(q,"A cross-domain insight requires both verified planning and logistics evidence in the current analysis. Ask Plan cross-domain insight review.","insight_missing",status="Clarification"))
                        else:
                            last["cross_domain_insights"]=p
                            last["response"]=p["headline"]
                        t=copy.deepcopy(last)
            else:t=self._message(q,"Use Plan cross-domain insight review or Show cross-domain insights. First resolve any new scope through an approved analysis; no extra filter was silently removed.","insight_scope")
            panel.require(self.counters()==before,"Insight proposal or replay unexpectedly executed data")
            return t

def start_controller(root,config):
    return InsightController(reporting.synthesis.progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    if not t.get("cross_domain_insights"):return exceptions.render_turn(st,t)
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        p=insight_plan(t)
        if not p or p!=t["cross_domain_insights"] or request(t["question"])!="insights":
            st.caption("The insight evidence could not be reverified. Run an approved analysis again.");return
        st.markdown("**Cross-domain business insights**")
        st.write(p["headline"])
        st.table(table_rows(p))
        for s in p["sections"]:
            st.markdown(panel.safe_md("**"+s["title"]+"**"))
            for x in s["statements"]:st.write(x["text"])
            if not s["statements"]:st.caption("No reviewed numerical conclusion is supported by the available records.")
            st.caption(s["scope_note"])
            st.caption(s["boundary"])
            if s["evaluated"] is not None:st.caption(f"{s['unavailable']} unavailable; {s['not_shown']} returned but not shown.")
            else:st.caption(monitoring.UNCONFIGURED)
        st.caption(p["boundary"])
        st.caption("No new analytical query or model call.")
from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question, plan an insight review, or examine verified cross-domain findings.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 22 Cell 3, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
                if reporting.synthesis.workflow.intent(q)==("run",None) and c.pending_workflow is not None:
                    slot=st.empty()
                    c.progress_notify=lambda s:reporting.synthesis.render_live(st,slot,s)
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
        if mode==GENERAL:reporting.render_download(st,c)
    except Exception:
        try:c.close()
        finally:
            if SESSION_KEY in st.session_state:del st.session_state[SESSION_KEY]
        st.error("The response could not be verified. Start a new local session. No operational action was executed.")
