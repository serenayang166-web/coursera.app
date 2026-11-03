"""Claude API integration (optional). Used for PDF extraction and narrative insights.

Set ANTHROPIC_API_KEY to enable. ANTHROPIC_MODEL overrides the model (default claude-sonnet-5-5).
Without a key the app falls back to text extraction + manual review, and rule-based insights.
"""
import base64
import json
import os
import re
import urllib.error
import urllib.request

API_URL = "https://api.anthropic.com/v1/messages"


def enabled():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def model():
    return os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")


class AiError(Exception):
    pass


def call(content, system, max_tokens=4000, timeout=120):
    body = json.dumps({"model": model(), "max_tokens": max_tokens, "system": system,
                       "messages": [{"role": "user", "content": content}]}).encode()
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise AiError("AI service returned %s: %s" % (e.code, detail))
    except Exception as e:  # network, timeout
        raise AiError("AI service unreachable: %s" % e)
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


def parse_json(text):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    raw = m.group(1) if m else text
    start = min([i for i in (raw.find("{"), raw.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise AiError("AI response did not contain JSON.")
    try:
        return json.loads(raw[start:raw.rfind("}" if raw[start] == "{" else "]") + 1])
    except ValueError:
        raise AiError("AI response JSON could not be parsed.")


PDF_SYSTEM = """You read Coursera "Specialization Overview Dashboard" PDFs.
Return ONLY JSON: {"last_updated": "YYYY-MM-DD" or null, "unique_visitors": int|null, "enrolled_in_specialization": int|null,
"completed_1plus_courses": int|null, "completed_specialization": int|null}.
These are the four headline tiles at the top of the dashboard: "Unique Visitors", "Enrolled In Specialization",
"Completed 1+ Courses" and "Completed Specialization". "last_updated" is the dashboard's "Last updated" date.
Use plain integers without separators. Use null for anything not present - never guess or compute values."""


def extract_pdf(data: bytes):
    content = [{"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                "data": base64.standard_b64encode(data).decode()}},
               {"type": "text", "text": "Extract the four headline metrics and the last-updated date as JSON."}]
    return parse_json(call(content, PDF_SYSTEM, max_tokens=600))


INSIGHT_SYSTEM = """You are a learning analytics adviser for a university's Cyber Skills Academy on Coursera.
You receive computed statistics (cumulative and recent weekly figures, rates in percent, domain benchmarks).
Write 5-8 concise, specific, actionable insights for an internal team and management. Use only the numbers given;
do not invent figures. Return ONLY JSON: {"summary": str, "insights": [{"type": "positive"|"negative"|"watch"|"action",
"title": str (max 80 chars), "detail": str (max 260 chars)}]}. Use Australian English. No markdown."""


def insights(stats: dict):
    return parse_json(call([{"type": "text", "text": json.dumps(stats)}], INSIGHT_SYSTEM, max_tokens=2000))
