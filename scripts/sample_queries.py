"""Ask the sample questions against a running server and save the outputs to docs/sample_outputs.md.

Usage: python scripts/sample_queries.py [base_url]
"""
import json
import sys

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
QUESTIONS = [
    "What is our refund policy?",
    "What are our company policies on compliance?",
    "How many earned leaves does an intern get?",
    "What is the hotel limit for grade G7 in a Tier 2 city?",
    "What should I do if I lose my laptop?",
    "What does SOP-SEC-014 cover?",
    "What is the annual learning budget?",
    "What are the payment terms with Kaveri Logistics?",
    "When are supplier deliveries?",
    "What is the CEO's salary?",
    "What is our stock option policy?",
]

out = ["# Sample queries and outputs", "", f"Server: `{BASE}`", ""]
for q in sys.argv[2:] or QUESTIONS:
    r = httpx.post(f"{BASE}/ask", json={"query": q}, timeout=300)
    body = r.json()
    print(f"\nQ: {q}\nA: {body.get('answer', body)}\nSources: {body.get('sources')}")
    short = {k: body[k] for k in ("answer", "sources") if k in body} or body
    out += [f"### {q}", "", "```json", json.dumps(short, indent=2, ensure_ascii=False), "```", ""]
if not sys.argv[2:]:
    open("docs/sample_outputs.md", "w").write("\n".join(out))
