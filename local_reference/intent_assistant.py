"""Module 20 intent front end; original approved dispatch remains authoritative."""
import copy,re
import relevance_panel as panel
import cross_assistant as cross
import chart_assistant as chart
import scope_assistant as scope

# Entire utterances only. Never mask a second clause or a user-supplied ID.
GREETINGS={
    "hi","hello","hey","good morning","good afternoon","good evening",
    "hey how s it going","hello how are you","hi how are you",
    "how are you doing","hello there","hey there","how s it going",
    "hi there","good to see you"}
THANKS={"thanks","thank you","thank you very much","thanks a lot","much appreciated","that was helpful","great thanks"}
FAREWELLS={"bye","goodbye","see you","see you later","have a good day"}
CAPABILITY={"what can you help me with","what can you do","what are you capable of",
            "how can you help","what can i ask you","what kinds of questions can you answer",
            "tell me what you can do","what are your capabilities","how can this assistant help me"}
# Reviewed educational vocabulary. Each fallback is generic, never company data.
CONCEPTS={
    "safety stock":"Safety stock is buffer inventory held to protect against unexpected demand or replenishment delays. It reduces the chance of a stockout, but ties up inventory and carrying cost.",
    "reorder point":"A reorder point is the inventory position at which replenishment is triggered. A common planning model uses expected demand during lead time plus safety stock.",
    "rough cut capacity planning":"Rough-cut capacity planning checks whether an aggregate production or supply plan can fit available critical resource capacity over a planning horizon. It is a feasibility check, not a detailed schedule.",
    "long term capacity planning":"Long-term capacity planning evaluates future capacity needs and options such as expansion, shifts or investments against projected demand, constraints and costs.",
    "forecast accuracy":"Forecast accuracy describes how close forecasts are to observed reference values. Metrics such as MAE measure error magnitude; WAPE relates aggregate absolute error to aggregate absolute actual demand when the denominator is nonzero.",
    "lead time":"Lead time is the time from initiating a process or order until its completion or receipt. The relevant start and end events depend on the process being measured.",
    "supplier reliability":"Supplier reliability describes how consistently a supplier meets defined commitments, such as delivery timing or quantity. The metric definition, eligible transactions and observation window matter.",
    "stockout":"A stockout occurs when available stock is insufficient to satisfy demand when needed. Modeled stockout risk is not the same as observed lost sales.",
    "capacity utilization":"Capacity utilization compares resource load with defined available capacity for a matching time period. A modeled utilization above 100 percent indicates planned load exceeds that capacity.",
    "otif":"On-time in-full (OTIF) measures eligible deliveries that satisfy both a defined timing requirement and a defined quantity requirement. The denominator, delivery window and completeness criteria must be established before computing it.",
    "demand forecasting":"Demand forecasting estimates future demand using historical patterns and other relevant inputs. Forecasts are estimates, not guaranteed outcomes.",
}
ALIASES={"rccp":"rough cut capacity planning","ltcp":"long term capacity planning","stockouts":"stockout","on time in full":"otif"}
FOLLOWUPS={
    "summary":("summarize that",{"summarize that","summarize","summarise that","recap that","give me a recap","give me a brief recap","could you recap those findings","summarize those findings","can you summarize the previous results","what are the key takeaways from that"}),
    "explain":("explain that",{"explain that","explain those results","could you explain that result","what does that mean","what do those results mean","explain the previous answer"}),
    "sources":("show sources",{"show sources","show the evidence","where did those numbers come from","what are your sources for that","show me the supporting evidence","which data sources support that"}),
    "chart":("Show that as a chart",{"show that as a chart","can you visualize that","can you plot those results","plot the previous result","could you put that in a chart","show me a graph of those results"}),
    "advice":("What would you recommend based on this analysis?",{"what would you recommend based on this analysis","what should i do","what should we do","what should we do next","what actions should we take","what actions should we take based on those findings","could you suggest next steps","could you suggest next steps based on those findings","recommendations","next steps"}),
}
def norm(q):
    return panel.words(q)
def reviewed_concept(n):
    for phrase in (
        r"(?:please )?(?:can you |could you )?(?:explain|define|teach me about|help me understand|tell me about) (.+?)(?: in simple terms| in plain english| for a beginner| please)?",
        r"(?:please )?what (?:is|are) (.+?)(?: in simple terms| in plain english)?",
        r"(?:please )?what does (.+?) mean",
        r"(?:please )?how does (.+?) work",
    ):
        m=re.fullmatch(phrase,n)
        if m:
            topic=re.sub(r"^(?:a|an|the) ","",m[1])
            k=ALIASES.get(topic,topic)
            if k in CONCEPTS:return k
    return None

def plan(q,has_anchor=False,has_pending=False):
    # No model or DB is used here. Intent labels never select tools or scopes.
    # A semicolon/newline or imperative tail cannot be dropped by alias matching.
    n=norm(q)
    if any(ch in q for ch in (";","\n","\r")):return {"intent":"analysis","mode":"original","canonical":q,"concept":None}
    if n in GREETINGS:return {"intent":"greeting","mode":"social","canonical":None,"concept":None}
    if n in THANKS:return {"intent":"thanks","mode":"social","canonical":None,"concept":None}
    if n in FAREWELLS:return {"intent":"farewell","mode":"social","canonical":None,"concept":None}
    if n in CAPABILITY:return {"intent":"capabilities","mode":"social","canonical":None,"concept":None}
    for k,(canonical,phrases) in FOLLOWUPS.items():
        if n in phrases:
            return {"intent":k,"mode":"followup" if has_anchor and not has_pending else "clarify","canonical":canonical,"concept":None}
    # Scope resolution has priority for exact scope replies. Leave original text intact.
    if (has_pending or has_anchor) and (cross.scoped_reply(q) is not None or scope.parse_assignments(q.strip()) is not None or re.fullmatch(r"(?:what about |and |use |switch to |show )?(?:pickup|delivery)(?: elapsed time)?",n)):
        return {"intent":"scope_reply","mode":"original","canonical":q,"concept":None}
    k=reviewed_concept(n)
    if k:return {"intent":"concept","mode":"concept","canonical":None,"concept":k}
    if panel.advice_cue(q) or re.search(r"\b(how (?:can|could|should) (?:we|i) (?:reduce|improve|prevent|address|mitigate|optimize)|what actions)\b",n):
        kind="recommendation_request"
    elif chart.chart_request(q):kind="visualization"
    elif re.search(r"\b(compare|versus|vs|difference between|difference in)\b",n):kind="comparison"
    elif panel.concept_cue(q):kind="educational_request"
    elif panel.followup_cue(q):kind="contextual_request"
    else:kind="analysis"
    return {"intent":kind,"mode":"original","canonical":q,"concept":None}

def social_reply(kind,q):
    if kind=="capabilities":return panel.CAPABILITIES
    if kind=="thanks":return "You're welcome! Let me know if you'd like to explore another supply-chain question."
    if kind=="farewell":return "Take care! I'm here whenever you want to continue your supply-chain analysis."
    if norm(q) in {"good morning","good afternoon","good evening"}:return q.strip().rstrip("!.?").capitalize()+"! How can I help with your supply-chain planning or logistics?"
    return "Hello! I'm ready to help with your supply-chain questions. What would you like to explore?"

def concept_text(topic,classified):
    # Local model is deliberately tool-less and receives only a fixed topic.
    # Reject specific claims about company data and use the reviewed definition.
    if isinstance(classified,dict) and classified.get("intent")=="concept":
        text=classified.get("reply","")
        if isinstance(text,str) and text.strip() and len(text)<=1400 and not re.search(
            r"\b(?:your|our)\s+(?:company|business|network|actual data|planning data|inventory data|suppliers?|warehouse|stores?)\b|\b(?:data shows|we found|according to your|as of today)\b",text,re.I):
            return text.strip()
    return CONCEPTS[topic]

class IntentController(cross.CrossController):
    def _has_pending(self):
        return self.pending is not None or self.scope.pending is not None
    def _has_anchor(self):
        return self.last is not None or self.scope.anchor is not None or self.core.service.session._last is not None
    def _annotate(self,q,t,p):
        # Session-only internal metadata. Preserve withheld text on blocked turns.
        last=self.turns[-1]
        panel.require(last==t,"Turn history mismatch")
        last["intent_profile"]={"intent":p["intent"],"mode":p["mode"],"concept":p["concept"]}
        if last["status"] not in {"Blocked","Failed"}:last["question"]=q
        return copy.deepcopy(last)
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            # Never interpret or alias a request ahead of the original input guard.
            if not self.scope._policy(q):
                t=super().ask(q)
                return self._annotate(q,t,{"intent":"policy_block","mode":"original","concept":None})
            p=plan(q,self._has_anchor(),self._has_pending())
            mode=p["mode"];before=self.counters()
            if mode=="social":
                t=self.core._save(panel.dialogue_view(q,social_reply(p["intent"],q),"intent_"+p["intent"]))
                panel.require(self.counters()==before,"Social response performed execution")
            elif mode=="concept":
                # Educational intent is separate from company analysis. Old
                # analytical anchors must not be reused after a topic change.
                self._clear_single();self._reset()
                client=self.core.service.client
                classified=panel.classify_dialogue(client,"Can you explain "+p["concept"]+" in simple terms?",False,True)
                delta=tuple(b-a for a,b in zip(before,self.counters()))
                panel.require(delta[:2]==(0,0) and 1<=delta[2]<=2 and 0<=delta[3]<=delta[2],"Concept executed outside dialogue boundary")
                t=self.core._save(panel.dialogue_view(q,concept_text(p["concept"],classified)+"\n\n*General explanation — not an analysis of your planning data.*","intent_concept",delta[2]))
            elif mode=="clarify":
                # Retain pending scope, but never read data speculatively.
                msg="Please complete the missing analysis scope first, then I can use its verified evidence." if self._has_pending() else "I don't have a verified analysis to refer to yet. Which supply-chain metric or scenario would you like to review?"
                t=self.core._save(panel.dialogue_view(q,msg,"intent_missing_context",status="Clarification"))
                panel.require(self.counters()==before,"Clarification performed execution")
            elif mode=="followup":
                if not self.scope._policy(p["canonical"]):
                    t=super().ask(q)
                    p={"intent":p["intent"],"mode":"original","concept":None}
                else:
                    t=super().ask(p["canonical"])
                    panel.require(self.counters()==before,"Explicit replay unexpectedly queried or called a model")
            else:
                t=super().ask(q)
            return self._annotate(q,t,p)
    def analyze_scope(self,tid,key,offset=0):
        t=super().analyze_scope(tid,key,offset)
        return self._annotate(t["question"],t,{"intent":"scoped_analysis","mode":"original","concept":None})

def start_controller(root,config):return IntentController(chart.start_controller(root,config))

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text
from cross_assistant import render_turn

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask naturally, explore planning or logistics data, request charts, or follow up on verified findings. Recommendations appear only when requested.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 20 Cell 1, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
