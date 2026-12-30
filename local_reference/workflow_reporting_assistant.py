"""Explicit, session-only workflow report export; no new queries or model calls."""
import copy
import hashlib
import unicodedata
import workflow_synthesis_assistant as synthesis
import relevance_panel as panel
import scope_assistant as scope

REQUESTS={"prepare workflow report","prepare a workflow report","create a workflow report","generate workflow report","generate a workflow report","prepare an executive workflow report"}
LABEL="Download workflow report (.txt)"
FILENAME="supply_chain_workflow_report.txt"
MIME="text/plain; charset=utf-8"

def report_request(q):
    return isinstance(q,str) and not any(x in q for x in ";\n\r") and scope.norm(q) in REQUESTS

def report_cue(q):
    if not isinstance(q,str):return False
    n=scope.norm(q)
    return any(n.startswith(x+" ") for x in REQUESTS)

def clean(s):
    """Plain text, no embedded control or bidi formatting characters."""
    return " ".join("".join(" " if unicodedata.category(x).startswith("C") else x for x in str(s)).split())

def build_report(t):
    """Recompute the report from the exact verified summary, never from chat prose."""
    try:
        if t.get("status")!="Memory" or t.get("cross_mode")!="summary" or not report_request(t["question"]):return None
        b=t["workflow_synthesis"];a=b["anchor"];p=b["brief"]
        if p!=synthesis.synthesis(t,a) or not p["reused"]:return None
        gs=synthesis.memory.verified_groups(t)
        source={c["fact_id"]:(g,c) for g in gs for c in g["facts"]}
        if len(source)!=sum(len(g["facts"]) for g in gs):return None
        deps=list(dict.fromkeys(p["takeaway_dependencies"]+[d for x in p["findings"]+p["comparisons"] for d in x["dependencies"]]))
        if not deps or not set(deps)<=set(source):return None
        lines=["SUPPLY CHAIN INTELLIGENCE — WORKFLOW REPORT","",
               "Executive summary",clean(p["title"]),clean(p["takeaway"]),"",
               "Verified findings"]
        for x in p["findings"]:
            lines.extend([f"Step {x['step']}: "+clean(x["label"]),clean(x["text"]),
                          "Scope: "+clean(x["scope"]),"Limitation: "+clean(x["boundary"])])
            if x["total_sections"]>1:lines.append("Selected finding from one of "+str(x["total_sections"])+" verified sections; not a complete analytical export.")
            lines.append("")
        if p["comparisons"]:
            lines.append("Comparable findings")
            lines.extend("- "+clean(x["text"]) for x in p["comparisons"])
            lines.append("")
        lines.extend(["Interpretation and limitations",clean(p["limits"]),"",
                      "Supporting evidence for the included findings",
                      "Values below are the cited, verified records used by this summary; not a full extract."])
        for i,(g,c) in enumerate([source[d] for d in deps],1):
            name=clean(synthesis.cross.LABELS[g["tool_key"]])
            entity=clean(synthesis.facts.identity(c));metric=clean(panel.metric_label(c["column"]))
            raw=synthesis.facts.exact_value(c)
            value=clean(format(raw,"f") if raw is not None else "Unavailable" if c["value"] is None else c["value"])
            unit=clean(c["unit"] or ("percent" if c["column"].endswith("_pct") else "unit not specified in source"))
            if not c["source_datasets"]:return None
            lines.extend([f"- Step {g['component']} | {name} | {entity} | {metric}: {value} ({unit})",
                          "  "+clean(synthesis.response.scope_note(g)),
                          "  Source: "+", ".join(clean(s) for s in c["source_datasets"])])
        lines.extend(["","Prepared from the previous verified workflow in this session. No new analytical query was run.",
                      "Read-only business analysis. Recommendations are not included; request them separately. No operational decision is approved or executed."])
        data=("\n".join(lines)+"\n").encode("utf-8")
        if not 1<=len(data)<=256000:return None
        return dict(data=data,sha256=hashlib.sha256(data).hexdigest(),size_bytes=len(data),fact_count=len(deps))
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError,AssertionError):return None

def metadata(p):
    return {k:p[k] for k in ("sha256","size_bytes","fact_count")}

def active_report(c):
    """Only the latest requested report, while its exact workflow is still current."""
    with c.lock:
        if c.closed or not c.turns or c.pending_workflow is not None or c.draft is not None or c.pending is not None:return None
        last=c.turns[-1];b=last.get("workflow_synthesis",{})
        if not last.get("workflow_report") or not synthesis.current_anchor(c.synthesis_anchor,c.last) or b.get("anchor")!=c.synthesis_anchor:return None
        p=build_report(last)
        return p if p and metadata(p)==last["workflow_report"] else None

class ReportingWorkflowController(synthesis.SynthesisWorkflowController):
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            if not (report_request(q) or report_cue(q)):return super().ask(q)
            # Evaluate original request before using any canonical replay phrase.
            if not self.scope._policy(q):return super().ask(q)
            before=self.counters()
            if not report_request(q):
                t=self._message(q,"Please request a report for the completed workflow exactly as reviewed. To change scope, create and confirm a new workflow. Recommendations can be requested separately.","workflow_report_scope")
            elif self.pending_workflow is not None or self.draft is not None or self.pending is not None or not synthesis.current_anchor(self.synthesis_anchor,self.last):
                t=self._message(q,"Complete a confirmed workflow first. I can prepare a report only from its current verified results.","workflow_report_missing")
            else:
                t=super().ask("Show workflow summary")
                panel.require(self.turns[-1]==t,"Report history mismatch")
                last=self.turns[-1]
                if t.get("status") in {"Blocked","Failed"}:return t
                last["question"]=q
                p=build_report(last)
                if p is None:
                    last.clear();last.update(panel.dialogue_view(q,"The current workflow report could not be reverified. Please run a new confirmed workflow.","workflow_report_unavailable",status="Clarification"))
                    self.synthesis_anchor=None
                else:
                    last["workflow_report"]=metadata(p)
                    last["response"]="Your workflow report is ready. It contains the executive findings, evidence and interpretation limits, without unsolicited recommendations."
                t=copy.deepcopy(last)
            panel.require(self.counters()==before,"Report preparation unexpectedly executed analysis")
            return t

def start_controller(root,config):
    return ReportingWorkflowController(synthesis.progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    if not t.get("workflow_report"):return synthesis.render_turn(st,t)
    p=build_report(t)
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        if p and metadata(p)==t["workflow_report"]:
            st.markdown("**Workflow report prepared**")
            st.markdown("The report contains the verified executive findings, supporting evidence, scope and interpretation limits. No new analytical query was run.")
        else:
            st.caption("This report is no longer verifiable. Run a new confirmed workflow.")

def render_download(st,c):
    p=active_report(c)
    if p is not None:
        st.download_button(LABEL,data=p["data"],file_name=FILENAME,mime=MIME,key="m21_workflow_report_download")

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question, plan a review, or after a completed workflow ask: Prepare workflow report.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 21 Cell 6, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
                if synthesis.workflow.intent(q)==("run",None) and c.pending_workflow is not None:
                    slot=st.empty()
                    c.progress_notify=lambda s:synthesis.render_live(st,slot,s)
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
        if mode==GENERAL:render_download(st,c)
    except Exception:
        try:c.close()
        finally:
            if SESSION_KEY in st.session_state:del st.session_state[SESSION_KEY]
        st.error("The response could not be verified. Start a new local session. No operational action was executed.")
