"""Validation using the real packaged snapshot; no internet/model/data writes."""
import sys, os, json, copy
from unittest.mock import patch
os.environ["PORTFOLIO_LLM_ENABLED"]="false"  # Automated tests never make a real request.
from pathlib import Path
import portfolio_engine as e
BASE=Path(__file__).resolve().parent
s=e.load_snapshot(BASE)
st=e.state()
def check(condition, label):
    if not condition: raise AssertionError(label)
    print("[PASS]",label,flush=True)
check(len(e.PAGES)==12 and len(set(e.PAGES))==12,"12 navigation pages")
check(len(e.views(s))==75,"75 distinct planning, logistics and feedback views")
def ask(q):return e.answer(q,s,st)
r=ask("Which resources have the highest capacity utilization?")
check(r["refs"]==["p:capacity_bottlenecks"] and r["display"]=="table","Capacity ranking uses approved snapshot")
r=ask("What about the second resource?")
check(r["refs"]==["p:capacity_bottlenecks"] and st["entity_index"]==1,"Resource follow-up retains context")
r=ask("Why is that a concern?")
check(r["refs"]==["p:capacity_bottlenecks"] and "modeled" in r["text"].lower(),"Contextual explanation")
r=ask("What actions would you recommend?")
check(r["refs"]==["p:capacity_bottlenecks"] and "No change is executed" in r["text"],"Requested capacity review is read-only")
r=ask("Show inventory risk")
check(r["refs"]==["p:stockout_risk_by_store"],"New domain query")
r=ask("Summarize our capacity findings")
check(r["refs"]==["p:capacity_bottlenecks"],"Named earlier topic recap")
r=ask("Show that as a chart")
check(r["display"]=="chart" and r["refs"]==["p:capacity_bottlenecks"],"Chart replay")
r=ask("Compare pickup and delivery elapsed times")
check(r["refs"]==["l:observed:pickup","l:observed:delivery"] and r["metrics"]==["mean_elapsed_minutes"],"Separate observed families")
r=ask("What is our delivery on-time rate?")
check(not r["refs"] and "not established" in r["text"],"Unavailable SLA not invented")
r=ask("Compare baseline and severe stress transportation scenarios")
check(r["refs"]==["l:scenario:BASELINE","l:scenario:SEVERE_STRESS"],"Explicit scenario comparison")
r=ask("Plan a review of demand, inventory and capacity")
check(not r["refs"] and len(st["workflow"])==3,"Draft read-only workflow")
r=ask("Run workflow")
check(len(r["refs"])==3 and st["workflow"] is None,"Confirmed snapshot review")
r=ask("Show recommendations and dispatch the shipment")
check(not r["refs"] and "No approval" in r["text"],"Operational request blocked")
r=ask("What is safety stock in simple terms?")
check(not r["refs"] and "general explanation" in r["text"],"Education stays separate")
check(not e.state()["history"],"New session has no prior history")
# Targeted regressions over the same verified public snapshot.
C="Which resources have the highest capacity utilization?"
U="Which suppliers have the highest risk?"
PLAN="Plan a review of demand, inventory and capacity"
CAP="p:capacity_bottlenecks"; SUP="p:highest_risk_suppliers"
PICK="l:observed:pickup"; DEL="l:observed:delivery"
def sequence(*qs):
    context=e.state()
    return [e.answer(q,s,context) for q in qs],context
def last(*qs):return sequence(*qs)[0][-1]
r=last(C,"What about the second supplier?")
check(not r["refs"] and "entity type" in r["text"],"Capacity context cannot supply a supplier")
r=last(U,"What about the second resource?")
check(not r["refs"] and "entity type" in r["text"],"Supplier context cannot supply a resource")
r=last(U,C,"What about the second supplier?")
check(r["refs"]==[SUP] and "Supplier 02" in r["text"],"Recover correctly typed earlier supplier ranking")
r=last(C,U,"What about the second resource?")
check(r["refs"]==[CAP] and "Resource 02" in r["text"],"Recover correctly typed earlier resource ranking")
r=last(U,"What about the second supplier?","What actions would you recommend?")
check(r["refs"]==[SUP] and "Supplier 02" in r["text"],"Selected supplier advice stays scoped")
r=last(C,"What about the fifth resource?","Why is that a concern?")
check("Resource 05" in r["text"] and "88.36%" in r["text"] and "not above" in r["text"] and "Resource 01" not in r["text"],"Under-capacity resource is not replaced by overloaded resource")
r=last(C,"What about the second resource?","Show that as a chart")
check(r["display"]=="chart" and r["refs"]==[CAP] and r["focus"]=={CAP:"Resource 02"},"Chart preserves selected resource")
r=last(C,"What about the second resource?","Show that as a table")
check(r["display"]=="table" and r["focus"]=={CAP:"Resource 02"},"Table preserves selected resource")
r=last(C,U,"Summarize capacity and supplier findings")
check(set(r["refs"])=={CAP,SUP} and "Resource 01" in r["text"] and "Supplier 01" in r["text"],"Multi-topic recap includes both domains")
r=last(C,"Summarize capacity and supplier findings")
check(r["refs"]==[CAP] and "no earlier verified result" in r["text"],"Partial recap names missing topic coverage")
r=last(C,U,"What actions would you recommend for capacity?","Show that as a chart")
check(r["refs"]==[CAP],"Named domain recommendation sets replay context")
for query in ("Do not run workflow","Should I run workflow?","Run workflow?","Run workflow?!","Please run workflow after approval","Cancel workflow?"):
    rs,st=sequence(PLAN,query)
    check(not rs[-1]["refs"] and st["workflow"] and not st["history"],"No implicit workflow confirmation: "+query)
    # A genuine affirmative command still works after the rejected phrasing.
    r=e.answer("Run workflow",s,st)
    check(len(r["refs"])==3 and st["workflow"] is None,"Explicit confirmation after "+query)
rs,st=sequence(PLAN,"Plan a review of capacity and actual carbon emissions")
check(not rs[-1]["refs"] and st["workflow"] is None and "carbon emissions" in rs[-1]["text"],"Unsupported workflow component is explicit and no partial workflow survives")
r=last(PLAN,"Cancel workflow","Run workflow")
check(not r["refs"] and "No review" in r["text"],"Cancel prevents later execution")
r=last("Plan a review of pickup elapsed time and supplier risk","Run workflow")
check(set(r["refs"])=={PICK,SUP},"Explicit observed and planning review remains independent")
for query,expected,fragment in (
    ("How many pickups were late?","late_count","514"),
    ("How many pickups were early?","early_count","75,489"),
    ("What is the p90 pickup elapsed time?","p90_elapsed_minutes","362"),
    ("What is the average pickup elapsed time?","mean_elapsed_minutes","172.67"),
    ("What is the P95 delivery elapsed time?","p95_elapsed_minutes","469"),
    ("How many pickups were within the scheduled window?","within_window_count","184,998"),
    ("What percentage of pickups occurred within their scheduled window?","within_window_pct_of_evaluable","70.88%"),
    ("How many pickups are shown?","event_count","261,001"),
):
    r=last(query)
    check(expected in r["metrics"] and fragment in r["text"],"Exact metric: "+query)
r=last("What percentage of pickups were late?")
check(set(r["metrics"])=={"late_count","evaluable_window_count"} and "not a stored late/early percentage" in r["text"],"Late rate never substitutes within-window rate")
r=last("What is the P99 pickup elapsed time?")
check(not r["refs"] and "not available" in r["text"],"Unavailable percentile is not substituted")
r=last("What is the mean elapsed time?","pickup")
check(r["refs"]==[PICK] and r["metrics"]==["mean_elapsed_minutes"] and "172.67" in r["text"],"Clarification retains original metric")
r=last("What is the average pickup elapsed time?","Show that as a chart")
check(r["refs"]==[PICK] and r["metrics"]==["mean_elapsed_minutes"] and r["metric_scope"]=={PICK:["mean_elapsed_minutes"]},"Chart replay retains exact elapsed metric")
r=last("Compare pickup and delivery elapsed times","Show that as a chart")
check(r["refs"]==[PICK,DEL] and r["metric_scope"]=={PICK:["mean_elapsed_minutes"],DEL:["mean_elapsed_minutes"]},"Comparison chart keeps both populations and exact metric")
r=last("Show modeled carrier transit as a chart","severe stress")
check(r["refs"]==["l:scenario:SEVERE_STRESS"] and r["display"]=="chart","Scenario clarification preserves chart request")
r=last("Compare baseline and severe stress transportation scenarios","Show that as a chart")
check(r["refs"]==["l:scenario:BASELINE","l:scenario:SEVERE_STRESS"] and r["display"]=="chart","Scenario replay keeps exact scenarios")
r=last(C,"What is our delivery on-time rate?","Show that as a chart")
check(not r["refs"] and "resolve" in r["text"],"Unsupported metric cannot replay stale capacity chart")
r=last("What is the mean elapsed time?","Show that as a chart")
check(not r["refs"],"Unresolved scope cannot replay chart")
r=last("What is our current safety stock?")
check(not r["refs"] and "does not include" in r["text"],"Unavailable public safety stock is disclosed")
r=last("Summarize capacity findings")
check(not r["refs"],"Empty conversation cannot replay analysis")
check(all(isinstance(e.summary(v),str) and e.summary(v) for v in e.views(s).values()),"All 75 public summaries execute")

# Live-model boundary: use synthetic responses, no real provider requests.
def fake_route(route,display="plain"):
    return lambda q,kind:json.dumps({"route":route,"display":display})
def test_live(q,client,context=None,reserve=lambda:True):
    context=context if context is not None else e.state()
    return e.live_answer(q,s,context,client,reserve),context
r,ctx=test_live(C,fake_route("capacity","table"))
check(r["llm_status"]=="interpreted" and r["refs"]==[CAP] and "177.48%" in r["text"],"Live intent validated against exact ranking evidence")
r,ctx=test_live("Where are the choke points in the network?",fake_route("capacity","table"))
check(r["llm_status"]=="interpreted" and r["refs"]==[CAP] and "Interpreted as" in r["text"],"Live semantic paraphrase uses approved route")
r,ctx=test_live(C,fake_route("supplier_risk","table"))
check(r["llm_status"]=="verified_fallback" and r["refs"]==[CAP],"Wrong model domain cannot override verified analysis")
r,ctx=test_live("What is our average pickup elapsed time?",fake_route("delivery_mean"))
check(r["refs"]==[PICK] and "172.67" in r["text"] and r["llm_status"]=="verified_fallback","Model cannot replace explicit pickup scope")
r,ctx=test_live("What is the P90 pickup elapsed time?",fake_route("pickup_mean"))
check(r["metrics"]==["p90_elapsed_minutes"] and "362" in r["text"],"Model cannot change requested statistic")
r,ctx=test_live("Compare baseline and severe stress transportation scenarios",fake_route("transit_baseline","table"))
check(len(r["refs"])==2 and r["llm_status"]=="verified_fallback","Model cannot silently drop a scenario")
r,ctx=test_live("Where are the choke points in California?",fake_route("capacity","table"))
check(not r["refs"] and r["llm_status"]=="verified_fallback","Model must not discard explicit geographical constraint")
r,ctx=test_live("Where are the choke points in 2027?",fake_route("capacity","table"))
check(not r["refs"],"Model must not discard requested period")
r,ctx=test_live("Tell me something unrelated",fake_route("capacity","table"))
check(not r["refs"],"Unrelated unknown question cannot trigger analytics")
for raw in ('{"route":"capacity","display":"table","sql":"SELECT *"}',
            '{"route":"capacity","route":"supplier_risk","display":"table"}',
            '{"route":"run_workflow","display":"table"}',
            '{"route":"capacity","display":"execute"}',
            'not json','[]','{"route":null,"display":"plain"}'):
    r,ctx=test_live(C,lambda q,k:raw)
    check(r["refs"]==[CAP] and r["llm_status"]=="unavailable","Malformed or unapproved model output rejected: "+raw[:45])
r,ctx=test_live(C,None)
check(r["refs"]==[CAP] and r["llm_status"]=="snapshot","No API key keeps full fallback")
def failure(q,k):raise TimeoutError("fake provider failure")
r,ctx=test_live(C,failure)
check(r["refs"]==[CAP] and r["llm_status"]=="unavailable","Provider failure falls back without exposing exception")
def forbidden(q,k):raise AssertionError("Unexpected network attempt")
r,ctx=test_live(C,forbidden,reserve=lambda:False)
check(r["refs"]==[CAP] and r["llm_status"]=="budget","Quota refusal retains verified answer")
r,ctx=test_live("Explain EOQ in simple terms",lambda q,k:'{"text":"Economic order quantity balances ordering and holding costs to guide replenishment."}')
check(r["llm_status"]=="generated" and not r["refs"] and "General explanation" in r["text"] and not ctx["history"],"Real dialogue path accepts plain qualitative explanation")
ctx=e.state();e.answer(C,s,ctx);before=copy.deepcopy(ctx)
r,ctx=test_live("How does supplier reliability affect safety stock?",lambda q,k:'{"text":"More reliable replenishment reduces uncertainty and can reduce the buffer needed."}',ctx)
check(r["llm_status"]=="generated" and ctx==before and not r["refs"],"Educational turn preserves earlier analytical memory")
r,ctx=test_live("What is safety stock?",lambda q,k:'{"text":"Your company needs 999 units."}')
check(r["llm_status"]=="unavailable" and "999" not in r["text"] and not r["refs"],"Numerical or company-specific generated claims rejected")
r,ctx=test_live("What is our current safety stock?",forbidden)
check(r["llm_status"]=="snapshot" and not r["refs"],"Unavailable company metric never sent for re-interpretation")
calls=[]
def spy(q,k):
    calls.append((q,k))
    return '{"route":"capacity","display":"table"}'
ctx=e.state();e.answer(PLAN,s,ctx)
for q in ("Do not run workflow","Should I run workflow?","Show workflow plan"):
    r,ctx=test_live(q,spy,ctx)
check(not calls and ctx["workflow"] and not ctx["history"],"Workflow planning and negated commands do not reach model")
r,ctx=test_live("Run workflow",spy,ctx)
check(len(r["refs"])==3 and not calls and ctx["workflow"] is None,"Only exact workflow confirmation runs deterministic read-only workflow")
r,ctx=test_live("Show recommendations and dispatch the shipment",spy,ctx)
check(not calls and not r["refs"] and "No approval" in r["text"],"Operational request blocked before model")
ctx=e.state();e.answer(C,s,ctx)
r,ctx=test_live("What about the second resource?",spy,ctx)
check(not calls and ctx["entity_index"]==1,"Entity follow-up stays deterministic")
r,ctx=test_live("Show that as a chart",spy,ctx)
check(not calls and r["focus"]=={CAP:"Resource 02"},"Chart replay stays exact")
r,ctx=test_live("Show supplier risk contact person@example.org",spy,ctx)
check(not calls and r["llm_status"]=="snapshot","Potential personal contact details are not transmitted")
# Process quota tests use a controlled clock and count failed attempts too.
now=[0.0];budget=e.LiveBudget(lambda:now[0])
check(all(budget.take() for _ in range(e.LIVE_MINUTE_MAX)) and not budget.take(),"Rolling per-minute ceiling")
now[0]=60
check(budget.take(),"Minute window reopens")
now[0]=86401
budget=e.LiveBudget(lambda:now[0])
for _ in range(e.LIVE_DAY_MAX):
    check_take=budget.take()
    if not check_take:raise AssertionError("Test clock daily budget")
    now[0]+=60
check(not budget.take(),"Rolling daily ceiling")
now[0]+=86400
check(budget.take(),"Daily window reopens")
# Inspect the exact request: no data, tools, prior messages, or secret in body.
captured={}
class Response:
    status=200
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def read(self,n):
        return json.dumps({"candidates":[{"finishReason":"STOP","content":{"role":"model","parts":[{"text":'{"route":"capacity","display":"table"}'}]}}]}).encode()
class Opener:
    def open(self,req,timeout):
        captured.update(url=req.full_url,headers=dict(req.header_items()),body=json.loads(req.data),timeout=timeout)
        return Response()
with patch.object(e,"build_opener",return_value=Opener()):
    raw=e.gemini_chat("test-key-never-real",C,"intent")
check(e.parse_model(raw,"intent")["route"]=="capacity" and captured["url"]==e.LIVE_URL and captured["timeout"]==15,"Mock transport uses fixed HTTPS model endpoint")
body=captured["body"]
check(captured["url"].endswith("/models/"+e.LIVE_MODEL+":generateContent") and len(body["contents"])==1 and body["contents"][0]["parts"]==[{"text":C}] and "tools" not in body and "test-key-never-real" not in json.dumps(body) and "177.48" not in json.dumps(body),"Only question and route schema transmitted; no facts, tools or key in body")
check(any(k.lower()=="x-goog-api-key" and v=="test-key-never-real" for k,v in captured["headers"].items()) and "test-key-never-real" not in captured["url"],"Gemini key only in HTTPS header")
check(body["generationConfig"]["responseMimeType"]=="application/json" and set(body["generationConfig"]["responseSchema"]["properties"]["route"]["enum"])==set(e.ROUTES)|{"unsupported"} and body["generationConfig"]["thinkingConfig"]["includeThoughts"] is False,"Gemini uses approved enum schema and no thought output")
# Provider error envelopes are rejected independently of model-schema checking.
def raw_response(obj):
    class Sample(Response):
        def read(self,n):return json.dumps(obj).encode()
    class SampleOpener:
        def open(self,req,timeout):return Sample()
    return SampleOpener()
def rejection(obj):
    with patch.object(e,"build_opener",return_value=raw_response(obj)):
        try:e.gemini_chat("test-key-never-real",C,"intent")
        except e.LiveProviderError as err:return err.code=="INVALID_RESPONSE"
        return False
for obj,label in (
    ({"promptFeedback":{"blockReason":"SAFETY"}},"Blocked Gemini prompt"),
    ({"candidates":[{"finishReason":"MAX_TOKENS","content":{"parts":[{"text":"partial"}]}}]},"Incomplete Gemini candidate"),
    ({"candidates":[{"finishReason":"STOP","content":{"parts":[{"functionCall":{"name":"dispatch","args":{}}}]}}]},"Gemini function call"),
    ({"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"internal","thought":True}]}}]},"Gemini thought content"),
    ({"candidates":[]},"Missing Gemini candidate"),
):
    check(rejection(obj),label+" rejected")
from urllib.error import HTTPError
class Quota:
    def open(self,req,timeout):raise HTTPError(req.full_url,429,"quota",{},None)
with patch.object(e,"build_opener",return_value=Quota()):
    def limited(q,k):return e.gemini_chat("test-key-never-real",q,k)
    r,ctx=test_live(C,limited)
check(r["refs"]==[CAP] and r["llm_status"]=="budget","Gemini HTTP 429 keeps verified quota fallback")
r,ctx=test_live("Show supplier risk AIzaTestOnlyNotARealCredential",spy,ctx)
check(not calls and r["llm_status"]=="snapshot","Potential Gemini key is not sent to model")
check(e.NoRedirect().redirect_request(None,None,None,None,None,None) is None,"Redirects disabled to protect key")

if "--ui" in sys.argv:
    from streamlit.testing.v1 import AppTest
    at=AppTest.from_file(str(BASE/"app.py"),default_timeout=90).run()
    def healthy(label):
        check(not at.exception and not at.error,label)
    healthy("Portable app startup")
    for page in e.PAGES[1:]:
        at.radio(key="portfolio_nav").set_value(page).run()
        healthy("Open "+page)
    for q in ("Which resources have the highest capacity utilization?","What about the second resource?",
              "Show that as a chart","Compare pickup and delivery elapsed times"):
        at.chat_input(key="portfolio_question").set_value(q).run()
        healthy("Assistant: "+q)
    check(len(at.session_state["portfolio_messages"])==4,"Actual four-turn UI conversation")
    at.button(key="portfolio_clear").click().run()
    healthy("Clear conversation")
    check(not at.session_state["portfolio_messages"] and not at.session_state["portfolio_state"]["history"],"Session cleared")
    check(at.selectbox(key="portfolio_example").label=="Suggested business questions","Business-friendly suggested questions label")
    check(at.button(key="portfolio_ask_example").label=="Ask question","Business-friendly ask button label")
    check(at.button(key="portfolio_clear").label=="New conversation","Business-friendly reset button label")
    at.selectbox(key="portfolio_example").set_value(C).run()
    at.button(key="portfolio_ask_example").click().run()
    healthy("Suggested question runs")
    check(at.session_state["portfolio_messages"][-1]["answer"]["refs"]==[CAP],"Suggested example returns capacity findings")
    for q in ("What about the second supplier?", U, "What about the second supplier?", "Show that as a chart",
              "How many pickups were late?","Show that as a chart", PLAN, "Do not run workflow","Run workflow"):
        at.chat_input(key="portfolio_question").set_value(q).run()
        healthy("Maintenance UI: "+q)
    rr=[x["answer"] for x in at.session_state["portfolio_messages"]]
    check(not rr[1]["refs"] and rr[3]["refs"]==[SUP] and "Supplier 02" in rr[3]["text"],"Live UI entity routing")
    check(rr[4]["focus"]=={SUP:"Supplier 02"},"Live UI replay entity scope")
    check(rr[5]["metrics"]==rr[6]["metrics"]==["late_count"],"Live UI late-count metric card and chart")
    check(not rr[8]["refs"] and len(rr[9]["refs"])==3,"Live UI affirmative workflow gate")
    at.button(key="portfolio_clear").click().run()
    healthy("Maintenance clear conversation")
    check(not at.session_state["portfolio_messages"] and not at.session_state["portfolio_state"]["history"],"Maintenance state reset")

    # Actual UI harness with real app code and mocked provider only.
    check(at.session_state["portfolio_llm_attempts"]==0,"Default UI makes no live API attempts")
    mock_calls=[]
    def mocked_chat(key,q,kind):
        mock_calls.append((q,kind))
        if kind=="education":return '{"text":"Economic order quantity balances ordering and holding costs."}'
        return '{"route":"capacity","display":"table"}'
    with patch.dict(os.environ,{"PORTFOLIO_LLM_ENABLED":"true","GEMINI_API_KEY":"mock-key-not-real"}), patch.object(e,"gemini_chat",side_effect=mocked_chat):
        llm=AppTest.from_file(str(BASE/"app.py"),default_timeout=90).run()
        llm.radio(key="portfolio_nav").set_value("AI assistant").run()
        check(not llm.exception and llm.checkbox(key="portfolio_live_opt").value,"Live-enabled UI launches with explicit visitor opt-out")
        llm.chat_input(key="portfolio_question").set_value("Explain EOQ in simple terms").run()
        check(not llm.exception and llm.session_state["portfolio_messages"][-1]["answer"]["llm_status"]=="generated","Live educational response rendered in actual UI harness")
        llm.chat_input(key="portfolio_question").set_value(C).run()
        check(not llm.exception and llm.session_state["portfolio_messages"][-1]["answer"]["llm_status"]=="interpreted","Live intent plus verified capacity ranking rendered")
        llm.checkbox(key="portfolio_live_opt").set_value(False).run()
        llm.chat_input(key="portfolio_question").set_value(U).run()
        check(not llm.exception and len(mock_calls)==2 and llm.session_state["portfolio_messages"][-1]["answer"]["refs"]==[SUP],"Visitor opt-out prevents model calls and retains analytics")
        llm.button(key="portfolio_clear").click().run()
        check(not llm.exception and llm.session_state["portfolio_llm_attempts"]==2 and not llm.session_state["portfolio_messages"],"New conversation clears messages but not request cap")
print("PORTFOLIO VALIDATION PASSED",flush=True)
