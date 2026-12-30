"""Validation using the real packaged snapshot; no internet/model/data writes."""
import sys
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
print("PORTFOLIO VALIDATION PASSED",flush=True)
