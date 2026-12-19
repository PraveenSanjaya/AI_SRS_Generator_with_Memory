"""Deterministic MOCK language model.

Rule-based stand-in used for demos and automated tests. It is NOT an LLM: it
applies simple lexical heuristics and is labeled "mock" throughout the UI.
"""
import re

from app.ai.text import NUM_WORDS, UNITS, jaccard, looks_like_injection, numeric_facts, stems

CUE = re.compile(
    r"\b(shall|must|should|need(?:s)? to|needs?|want(?:s)?|has to|have to|required?|able to|allow(?:s)?|"
    r"make sure|ensure|prevent|support|let(?:s)?|set|make|cannot)\b",
    re.I,
)
SPEAKER = re.compile(r"^\s*[A-Z][\w.\- ]{0,30}(?:\([^)]{0,30}\))?:\s+")
CAN = re.compile(r"\bcan\b", re.I)
BULLET = re.compile(r"^\s*(?:[-*•]+|\d+[.)])\s+")
LEAD = re.compile(
    r"^(?:(?:we|they|i|the (?:team|client|owner|business|restaurant))\s+(?:also\s+|still\s+)?"
    r"(?:need|needs|want|wants|would like|should|must|shall)\s+(?:to\s+)?|"
    r"(?:the )?system\s+(?:shall|should|must|needs to|will)\s+|(?:also|and|so|actually|okay|ok)[, ]+)",
    re.I,
)
NFR_WORDS = re.compile(
    r"\b(fast|quick\w*|seconds?|milliseconds?|latency|performance|concurrent|uptime|availab\w+|secur\w+|"
    r"encrypt\w*|password|gdpr|privacy|backup|scalab\w+|reliab\w+|accessib\w+|responsive|load|slow)\b", re.I)
IFACE_WORDS = re.compile(r"\b(email|e-mail|sms|text message|notification|api|integrat\w+|calendar|webhook|third-party|stripe|payment gateway)\b", re.I)
DATA_WORDS = re.compile(r"\b(store|retain|retention|database|history|records?|audit log)\b", re.I)
CONSTRAINT_WORDS = re.compile(r"\b(budget|launch by|regulat\w+|legal|must use|only on|cannot exceed|compliance)\b", re.I)
VAGUE = re.compile(
    r"\b(fast|quick(?:ly)?|responsive|scalable|secure|reliable|easy|user-friendly|intuitive|real-?time|robust|efficient)\b", re.I)
DEADLINE = re.compile(
    r"\b(deadline|cut-?off|cancel\w*|expir\w*|time ?out|time limit|window|grace period|refund\w*)\b", re.I)
ACTORS = [
    (re.compile(r"\b(customers?|guests?|diners?)\b", re.I), "Customer"),
    (re.compile(r"\b(admins?|administrators?|managers?)\b", re.I), "Administrator"),
    (re.compile(r"\b(staff|hosts?|waiters?|employees?)\b", re.I), "Restaurant staff"),
    (re.compile(r"\bowners?\b", re.I), "Owner"),
]
NUM_PHRASE = re.compile(rf"(?:\d+(?:\.\d+)?|{'|'.join(NUM_WORDS)})\s*[- ]?\s*{UNITS}(?![a-z])", re.I)
AUTH_WORDS = re.compile(r"\b(auth\w*|log ?in|password|permission\w*|role\w*|secur\w+|access control)\b", re.I)
AVAIL_WORDS = re.compile(r"\b(uptime|availab\w+|downtime|outage)\b", re.I)


def _sentences(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        line = BULLET.sub("", SPEAKER.sub("", line.strip()))
        for s in re.split(r"(?<=[.!?])\s+", line):
            s = s.strip()
            if s:
                out.append(s)
    return out


def _classify(s: str) -> str:
    if CONSTRAINT_WORDS.search(s):
        return "constraint"
    if NFR_WORDS.search(s):
        return "non_functional"
    if IFACE_WORDS.search(s):
        return "interface"
    if DATA_WORDS.search(s):
        return "data"
    return "functional"


def _title(s: str) -> str:
    t = LEAD.sub("", s.strip().rstrip(".!")).strip()
    t = t[:1].upper() + t[1:]
    if len(t) > 110:
        t = t[:110].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
    return t.rstrip(" ,;:") or s[:110]


class MockLLM:
    name = "mock"
    model = "mock-rules-v1"

    def complete_json(self, task: str, instructions: str, payload: dict) -> dict:
        handler = getattr(self, f"_{task}", None)
        if handler is None:
            raise ValueError(f"mock has no handler for {task}")
        return handler(payload)

    # -- workflow 2 -------------------------------------------------------------------
    def _extract_requirements(self, p: dict) -> dict:
        reqs: list[dict] = []
        seen: set[str] = set()
        blob = " ".join(p.get("project_requirement_text", []))
        for ch in p["chunks"]:
            for s in _sentences(ch["text"]):
                if looks_like_injection(s) or s.endswith("?") or len(s.split()) < 5:
                    continue
                if not CUE.search(s) and not (CAN.search(s) and any(rx.search(s) for rx, _ in ACTORS)):
                    continue
                title = _title(s)
                key = title.lower()
                if key in seen:
                    continue
                seen.add(key)
                blob += " " + s
                actors = [name for rx, name in ACTORS if rx.search(s)]
                prio = "high" if re.search(r"\b(must|critical|essential|mandatory|prevent|never)\b", s, re.I) else (
                    "low" if re.search(r"nice to have|optional|maybe|eventually", s, re.I) else "medium")
                reqs.append({
                    "title": title, "description": s if s.endswith((".", "!")) else s + ".",
                    "type": _classify(s), "priority": prio, "actors": actors,
                    "acceptance_criteria": [f"Behaviour matches the stated value: {m.group(0)}" for m in NUM_PHRASE.finditer(s)],
                    "assumptions": [], "origin": "source_statement",
                    "evidence": [{"chunk_id": ch["chunk_id"], "quote": s}],
                })
        names = {a for r in reqs for a in r["actors"]}
        if reqs and "Administrator" in names and not AUTH_WORDS.search(blob):
            reqs.append({
                "title": "Restrict administrative functions to authenticated administrators",
                "description": "Administrative functions should only be available to authenticated administrators.",
                "type": "non_functional", "priority": "medium", "actors": ["Administrator"],
                "acceptance_criteria": [],
                "assumptions": ["AI suggestion: inferred because administrators and customers are distinct actors; "
                                "no source states an access-control rule."],
                "origin": "ai_suggestion", "evidence": [],
            })
        return {"requirements": reqs}

    # -- workflow 4 -------------------------------------------------------------------
    def _generate_questions(self, p: dict) -> dict:
        qs: list[dict] = []
        blob = " ".join(f"{r['title']} {r['description']}" for r in p["requirements"] if r.get("origin") != "ai_suggestion")
        for r in p["requirements"]:
            text = f"{r['title']} {r['description']}"
            has_num = bool(numeric_facts(text)) or bool(re.search(r"\d", text))
            if DEADLINE.search(text) and not has_num:
                qs.append({"question": f"What is the exact time limit or deadline for “{r['title']}”?",
                           "why_it_matters": "The sources mention a limit but give no value, so the requirement "
                                             "cannot be built or tested unambiguously.",
                           "critical": True, "dedupe_key": f"deadline:{r['ref']}", "requirement_ref": r["ref"]})
            m = VAGUE.search(text)
            if m and not has_num and r["type"] in ("non_functional", "functional"):
                qs.append({"question": f"What measurable target defines “{m.group(0).lower()}” for “{r['title']}”?",
                           "why_it_matters": "A qualitative word is not verifiable; a number (e.g. seconds, percent) "
                                             "is needed for acceptance criteria.",
                           "critical": False, "dedupe_key": f"measure:{r['ref']}", "requirement_ref": r["ref"]})
        if p["requirements"]:
            if not AUTH_WORDS.search(blob):
                qs.append({"question": "How should users sign in, and which roles may perform which actions?",
                           "why_it_matters": "No requirement covers authentication or access control.",
                           "critical": False, "dedupe_key": "missing:security", "requirement_ref": None})
            if not AVAIL_WORDS.search(blob):
                qs.append({"question": "What availability target (e.g. uptime %) does the system need?",
                           "why_it_matters": "No non-functional requirement states availability.",
                           "critical": False, "dedupe_key": "missing:availability", "requirement_ref": None})
        return {"questions": qs}

    # -- workflow 5 -------------------------------------------------------------------
    def _process_answer(self, p: dict) -> dict:
        answer = p["answer"].strip()
        if len(answer) < 3 or answer.lower().rstrip(".") in ("dunno", "unknown", "tbd", "not sure", "idk"):
            return {"decision": None, "requirement_updates": [], "follow_up_needed": True}
        req = p.get("requirement")
        topic = req["title"] if req else re.sub(r"[“”\"?]", "", p["question"])[:120]
        out: dict = {
            "decision": {"category": "constraint" if numeric_facts(answer) else "decision",
                         "topic": topic, "statement": f"{topic}: {answer.rstrip('.')}."},
            "requirement_updates": [], "follow_up_needed": False,
        }
        if req:
            out["requirement_updates"].append(
                {"requirement_ref": req["ref"], "add_acceptance_criteria": [f"Per clarification: {answer.rstrip('.')}."]})
        return out

    # -- workflow 3 -------------------------------------------------------------------
    def _classify_pair(self, p: dict) -> dict:
        a, b = p["a"]["text"], p["b"]["text"]
        sa, sb = stems(a), stems(b)
        shared = sa & sb
        fa, fb = numeric_facts(a), numeric_facts(b)
        if len(shared) >= 2:
            for v, u in fa:
                if any(u2 == u and v2 != v for v2, u2 in fb):
                    return {"relation": "contradiction",
                            "rationale": f"Both describe the same topic ({', '.join(sorted(shared)[:3])}) with different values."}
            if jaccard(sa, sb) >= 0.6:
                return {"relation": "duplicate", "rationale": "Nearly identical wording and values."}
        return {"relation": "unrelated", "rationale": "No shared topic with conflicting values."}

    # -- workflow 6 -------------------------------------------------------------------
    def _summarize_memory(self, p: dict) -> dict:
        reqs = p["requirements"]
        return {
            "scope": [f"[{r['ref']}] {r['title']}" for r in reqs if r["type"] == "functional"],
            "actors": sorted({a for r in reqs for a in r["actors"]}),
            "constraints": [f"[{d['ref']}] {d['statement']}" for d in p["decisions"] if d["category"] == "constraint"]
            + [f"[{r['ref']}] {r['title']}" for r in reqs if r["type"] in ("constraint", "non_functional")],
            "decisions": [f"[{d['ref']}] {d['statement']}" for d in p["decisions"] if d["category"] != "constraint"],
            "open_issues": list(p.get("open_questions", [])),
        }

    # -- workflow 7 -------------------------------------------------------------------
    def _generate_srs_narrative(self, p: dict) -> dict:
        proj = p["project"]
        actors = ", ".join(p["actors"]) or "the stakeholders identified in the sources"
        goals = proj.get("goals") or proj.get("description") or "the goals recorded for this project"
        return {
            "purpose": f"This document specifies the requirements for {proj['name']}. It is generated from approved "
                       f"project information and is intended for stakeholders, designers and testers.",
            "scope": f"{proj['name']} aims to: {goals}. The scope is limited to the approved requirements listed below.",
            "perspective": f"The product is used by {actors}. Operating environment details not stated in the sources "
                           f"are listed under open questions.",
            "definitions": [
                {"term": "SRS", "definition": "Software Requirements Specification"},
                {"term": "FR / NFR", "definition": "Functional / Non-functional requirement"},
                {"term": "Approved", "definition": "Reviewed and approved by an authorised project member"},
            ],
        }

    # -- workflow 8 -------------------------------------------------------------------
    def _draft_issue(self, p: dict) -> dict:
        r = p["requirement"]
        lines = [f"**Requirement {r['ref']}** ({r['type'].replace('_', ' ')}, priority {r['priority']})", "", r["description"], ""]
        if r["acceptance_criteria"]:
            lines += ["### Acceptance criteria"] + [f"- [ ] {c}" for c in r["acceptance_criteria"]] + [""]
        if p["evidence"]:
            lines += ["### Source evidence"] + [f"- {e['source_title']} ({e['location']}): “{e['quote']}”" for e in p["evidence"]]
        return {"title": f"[{r['ref']}] {r['title']}"[:240], "body": "\n".join(lines),
                "labels": ["requirement", r["type"].replace("_", "-"), f"priority-{r['priority']}"]}

    # -- conversational AI (mock grounded response) -----------------------------------
    def _chat_turn(self, p: dict) -> dict:
        req_text = (p.get("request") or "").strip()
        ql = req_text.lower()
        decs = p.get("approved_decisions", [])
        reqs = p.get("approved_requirements", [])
        qs = p.get("open_questions", [])
        conflicts = p.get("open_conflicts", [])
        evidence = p.get("evidence", [])
        citations = [
            {"source_title": e["source"], "location": e["location"], "quote": e["text"][:220]}
            for e in evidence[:3]
        ]
        parts: list[str] = []
        if "conflict" in ql:
            if conflicts:
                parts.append(f"There are {len(conflicts)} open conflict(s): " + "; ".join(c["summary"] for c in conflicts[:3]))
            else:
                parts.append("There are no open conflicts in this project right now.")
        elif "question" in ql or "clarif" in ql or "missing" in ql:
            if qs:
                parts.append(f"There are {len(qs)} open clarification question(s): " + "; ".join(q["question"] for q in qs[:3]))
            else:
                parts.append("All clarification questions have been answered.")
        elif "decision" in ql or "memory" in ql or "rule" in ql:
            if decs:
                parts.append("Approved project decisions: " + "; ".join(f"[{d['ref']}] {d['statement']}" for d in decs[:4]))
            else:
                parts.append("No approved decisions are recorded yet.")
        elif "requirement" in ql and not evidence:
            if reqs:
                parts.append(f"There are {len(reqs)} approved requirement(s): " + "; ".join(f"[{r['ref']}] {r['title']}" for r in reqs[:5]))
            else:
                parts.append("No requirements are approved yet. Add a source or use 'add requirement: ...' to draft one.")
        else:
            if evidence:
                parts.append(f"Based on your project sources ({evidence[0]['source']}, {evidence[0]['location']}): {evidence[0]['text'][:280]}")
            if decs:
                parts.append("Relevant approved memory: " + "; ".join(f"[{d['ref']}] {d['statement']}" for d in decs[:2]))
            elif reqs:
                parts.append("Approved requirements: " + "; ".join(f"[{r['ref']}] {r['title']}" for r in reqs[:3]))
            if not parts:
                parts.append(
                    "I don't have matching source passages or approved memory for that yet. "
                    "Upload/paste project notes under Sources, or type 'add requirement: <text>' or 'decision: <text>'."
                )

        followups: list[str] = []
        if conflicts:
            followups.append("What conflicts are open?")
        if qs:
            followups.append("What clarification questions are open?")
        if decs:
            followups.append("Summarize approved decisions")
        if not followups:
            followups = ["Summarize approved requirements", "Add requirement: Users can export reports as CSV"]
        return {"reply": "\n\n".join(parts), "citations": citations, "suggested_followups": followups[:3]}
