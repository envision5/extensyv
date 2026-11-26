"""Deterministic stand-ins for the meeting-format stations (LLM_PROVIDER=mock), in the style of offline.py.
They read what a model would read (the principal's mandate, the format inputs, earlier contributions) and return
the same schemas, so every format runs end to end without a model and the tests are deterministic."""
from __future__ import annotations

import re

from .format_context import FormatContext
from .format_schemas import (
    AgendaInput,
    AgendaItem,
    AgendaOutput,
    Blocker,
    BriefingReviewOutput,
    ClusterInput,
    ClusterOutput,
    Critique,
    CritiqueOutput,
    DecisionNeeded,
    DigestDecision,
    DigestInput,
    DigestOutput,
    DraftQuestion,
    FormatTask,
    GradeInput,
    GradeOutput,
    GradeSuggestion,
    Idea,
    IdeasOutput,
    ItemScore,
    PrepOutput,
    ProposedAction,
    QuizInput,
    QuizOutput,
    RetroOutput,
    ScoreOutput,
    ShortlistOption,
    StatusOutput,
    Theme,
    ThemeInput,
    ThemeOutput,
)
from .base import MandateView
from .offline import MONEY, TOPICS, _money, fmt_money, interpersonal_reason, profile

TOPIC_ORDER = ("cost", "speed", "optionality", "risk")
STOP = {"the", "a", "an", "and", "or", "of", "to", "for", "in", "on", "with", "before", "after", "then", "it", "is",
        "be", "we", "our", "this", "that", "by", "at", "as", "from", "into", "first", "more", "less"}


def topic_of(text: str) -> str | None:
    t = text.lower()
    return next((k for k, kws in TOPICS.items() if any(w in t for w in kws)), None)


def priorities(m: MandateView) -> list[str]:
    """The principal's explicit priority topics, most important first (deduplicated)."""
    out: list[str] = []
    for p in (m.preferences or {}).get("priorities", []):
        t = topic_of(str(p))
        if t and t not in out:
            out.append(t)
    return out


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 2}


def similar(a: str, b: str, threshold: float = 0.5) -> bool:
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return a.strip().lower() == b.strip().lower()
    return len(wa & wb) / len(wa | wb) >= threshold


def _short(text: str, n: int = 80) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


# ----------------------------------------------------------------------------------------------- brainstorm
IDEA_TEMPLATES = {
    "cost": ("Low-cost pilot", "Run a small pilot on {p} with a capped budget before committing more.",
             "keeps the spend small until the idea is proven"),
    "speed": ("Two-week quick fix", "Ship the smallest change that improves {p} within two weeks, then iterate.",
              "gets a result in front of people fast"),
    "optionality": ("Reversible first step", "Start {p} with a month-to-month, easy-to-undo step and review it "
                    "after one cycle.", "keeps options open while needs may change"),
    "risk": ("Risk review gate", "Tackle {p} only after a short risk and compliance review with a documented exit "
             "path.", "avoids commitments we cannot get out of"),
}
GENERIC_IDEA = ("Ask the people affected", "Interview the five people most affected by {p} before choosing a fix.",
                "the best fix depends on what they actually need")
CONFLICTS = {
    ("cost", "speed"): "Moving fast usually costs more; {name} wants the spend capped first.",
    ("risk", "speed"): "A two-week fix skips the review {name} needs before anything ships.",
    ("speed", "risk"): "A review gate slows delivery, which matters to {name}.",
    ("optionality", "risk"): "A heavy review gate makes it harder to change course later.",
    ("speed", "cost"): "A pilot is cheap but slow to show results.",
}


def offline_ideas(inp: FormatTask, ctx: FormatContext) -> IdeasOutput:
    m = ctx.mandate(inp.user_id)
    problem = _short(str(ctx.config.get("problem") or ctx.objective or ctx.title), 120).rstrip(".")
    topics = priorities(m)[:3]
    picks = [IDEA_TEMPLATES[t] + (t,) for t in topics]
    if len(picks) < 3:
        picks.append(GENERIC_IDEA + ("people",))
    for t in TOPIC_ORDER:
        if len(picks) >= 2:
            break
        if t not in topics:
            picks.append(IDEA_TEMPLATES[t] + (t,))
    return IdeasOutput(ideas=[Idea(label=label, detail=detail.format(p=problem), rationale=why, topic=topic)
                              for label, detail, why, topic in picks[:4]])


def offline_critique(inp: FormatTask, ctx: FormatContext) -> CritiqueOutput:
    m = ctx.mandate(inp.user_id)
    mine = priorities(m)
    top = mine[0] if mine else None
    items: list[Critique] = []
    for e in ctx.of_kind("ideas"):
        if e["user_id"] == inp.user_id:
            continue
        for idea in e["payload"].get("ideas", []):
            topic = idea.get("topic") or topic_of(f"{idea['label']} {idea.get('detail', '')}")
            if topic and topic in mine:
                items.append(Critique(idea_id=idea["id"], kind="support",
                                      text=f"Fits {m.name}'s {topic} priority."))
            elif top and (top, topic) in CONFLICTS:
                items.append(Critique(idea_id=idea["id"], kind="risk", text=CONFLICTS[(top, topic)].format(name=m.name)))
            elif topic == "people":
                items.append(Critique(idea_id=idea["id"], kind="build",
                                      text="Do it in the first week so the other ideas can use what we learn."))
    live = interpersonal_reason(m)
    return CritiqueOutput(items=items, needs_live_conversation=live is not None, live_conversation_reason=live or "")


def cluster_ideas(inp: ClusterInput) -> ClusterOutput:
    """Group similar ideas (same topic tag or similar labels), merge supporters and risks, rank by support."""
    groups: list[dict] = []
    for idea in inp.ideas:
        g = next((g for g in groups if (idea.get("topic") and idea.get("topic") == g["topic"])
                  or similar(idea["label"], g["label"])), None)
        if g is None:
            g = {"label": idea["label"], "detail": idea.get("detail", ""), "topic": idea.get("topic"),
                 "idea_ids": [], "supporters": [], "risks": []}
            groups.append(g)
        g["idea_ids"].append(idea["id"])
        if idea.get("user_id") and idea["user_id"] not in g["supporters"]:
            g["supporters"].append(idea["user_id"])
    by_idea = {i: g for g in groups for i in g["idea_ids"]}
    for c in inp.critiques:
        g = by_idea.get(c.get("idea_id"))
        if g is None:
            continue
        if c["kind"] in ("support", "build") and c.get("user_id") and c["user_id"] not in g["supporters"]:
            g["supporters"].append(c["user_id"])
        if c["kind"] == "risk" and c.get("text") and c["text"] not in g["risks"]:
            g["risks"].append(c["text"])
    order = {id(g): i for i, g in enumerate(groups)}
    ranked = sorted(groups, key=lambda g: (-len(g["supporters"]), len(g["risks"]), order[id(g)]))
    options = [ShortlistOption(id=f"idea-{n}", label=g["label"], detail=g["detail"], idea_ids=g["idea_ids"],
                               supporters=g["supporters"], risks=g["risks"])
               for n, g in enumerate(ranked[: inp.max_options], 1)]
    merged = len(inp.ideas) - len(groups)
    return ClusterOutput(options=options, summary=f"{len(inp.ideas)} ideas, {merged} duplicates merged, "
                                                   f"{len(options)} on the shortlist.")


# ----------------------------------------------------------------------------------------------- status
PREFIXES = {
    "blockers": re.compile(r"^\s*(?:blocker|blocked(?: by| on)?)\s*[:\-]?\s*", re.I),
    "asks": re.compile(r"^\s*(?:ask|help(?: needed)?|need help(?: with)?)\s*[:\-]\s*", re.I),
    "decisions": re.compile(r"^\s*(?:decide|decision(?: needed)?)\s*[:\-]\s*", re.I),
    "next": re.compile(r"^\s*(?:next|todo|to do|will)\s*[:\-]\s*", re.I),
    "done": re.compile(r"^\s*(?:done|shipped|finished|completed|\+)\s*[:\-]?\s*", re.I),
}
MENTION = re.compile(r"@([A-Za-z][\w.-]*)")


def _owner_from(text: str, ctx: FormatContext) -> str | None:
    for name in MENTION.findall(text):
        n = name.lower()
        for uid, full in ctx.names.items():
            if uid.lower() == n or full.lower().split()[0] == n or full.lower() == n:
                return uid
    return None


def parse_update(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {k: [] for k in PREFIXES}
    for raw in re.split(r"[\n;]+", text):
        line = raw.strip(" -*•\t")
        if not line:
            continue
        for key, rx in PREFIXES.items():
            if rx.match(raw.strip()) or rx.match(line):
                body = rx.sub("", line, count=1).strip() or line
                out[key].append(body)
                break
        else:
            out["done"].append(line)
    return out


def offline_status(inp: FormatTask, ctx: FormatContext) -> StatusOutput:
    m = ctx.mandate(inp.user_id)
    data = ctx.inputs.get(inp.user_id, {})
    text = "\n".join(u["text"] for u in data.get("updates", []))
    parsed = parse_update(text) if text else {k: [] for k in PREFIXES}
    blockers = [Blocker(text=b, owner_id=_owner_from(b, ctx) or inp.user_id) for b in parsed["blockers"]]
    for u in data.get("updates", []):
        blockers += [Blocker(text=b, owner_id=_owner_from(b, ctx) or inp.user_id) for b in u.get("blockers", [])]
    for item in data.get("open_items", []):
        if item.get("overdue"):
            blockers.append(Blocker(text=f"Overdue action item: {item['title']}", owner_id=inp.user_id))
    decisions = []
    for d in parsed["decisions"]:
        title = d.rstrip("?.")
        opts = [o.strip(" ?.") for o in re.split(r"\s+or\s+|\s*/\s*", title) if o.strip(" ?.")]
        decisions.append(DecisionNeeded(title=_short(f"Decide: {title}?", 200),
                                        options=opts if len(opts) > 1 else ["Yes", "No"]))
    actions = [ProposedAction(title=_short(n, 300), detail=f"From {m.name}'s update.", owner_id=inp.user_id,
                              due_in_days=7) for n in parsed["next"]]
    open_items = data.get("open_items", [])
    activity = data.get("activity", {})
    if text:
        summary = f"{m.name}: " + (_short(parsed["done"][0], 140) if parsed["done"] else "update posted") + "."
    else:
        summary = f"{m.name} has not posted an update."
    summary += f" {len(open_items)} open action item(s); {activity.get('events', 0)} recorded action(s) in the last " \
               f"{activity.get('days', 7)} days."
    done = parsed["done"][:5] + [f"Closed: {t}" for t in data.get("recently_done", [])[:3]]
    next_ = parsed["next"][:5] + [f"Open: {i['title']}" for i in open_items[:3] if not i.get("overdue")]
    return StatusOutput(summary=summary, done=done, next=next_, blockers=blockers[:8], asks=parsed["asks"][:5],
                        decisions_needed=decisions[:5], proposed_actions=actions[:5])


def offline_digest(inp: DigestInput, ctx: FormatContext) -> DigestOutput:
    highlights, blockers, decisions, actions = [], [], [], []
    for u in inp.updates:
        highlights += [f"{u['name']}: {d}" for d in u.get("done", [])[:2]]
        blockers += [Blocker.model_validate(b) for b in u.get("blockers", [])]
        for d in u.get("decisions_needed", []):
            decisions.append(DigestDecision(id=f"dn-{len(decisions) + 1}", title=d["title"], options=d["options"],
                                            raised_by=u["user_id"]))
        for a in u.get("proposed_actions", []):
            if not any(similar(a["title"], x.title, 0.8) for x in actions):
                actions.append(ProposedAction.model_validate(a))
    posted = sum(1 for u in inp.updates if u.get("posted"))
    return DigestOutput(summary=f"{posted} of {len(inp.updates)} people posted an update; {len(blockers)} blocker(s), "
                                f"{len(decisions)} decision(s) needed.",
                        highlights=highlights[:12], blockers=blockers, decisions_needed=decisions, action_items=actions)


# ----------------------------------------------------------------------------------------------- prioritization
def offline_scores(inp: FormatTask, ctx: FormatContext) -> ScoreOutput:
    m = ctx.mandate(inp.user_id)
    prof = profile(m)
    mine = priorities(m)
    items = ctx.config.get("items", [])
    costs = [float(i["cost"]) for i in items if i.get("cost") is not None]
    lo, hi = (min(costs), max(costs)) if costs else (0.0, 0.0)
    out = []
    for item in items:
        text = f"{item['label']} {item.get('detail', '')}".lower()
        s, why = 3.0, []
        if item.get("cost") is not None and hi > lo:
            cost_n = (float(item["cost"]) - lo) / (hi - lo)
            s += (0.5 - cost_n) * 4 * prof.weights["cost"]
            if prof.weights["cost"] >= 0.6:
                why.append("cheapest" if cost_n == 0 else "most expensive" if cost_n == 1 else "mid-priced")
        for pos, t in enumerate(mine):
            if any(k in text for k in TOPICS[t]):
                s += 1.5 if pos == 0 else 0.75
                why.append(f"serves the {t} priority")
        if prof.max_amount is not None and item.get("cost") is not None and float(item["cost"]) > prof.max_amount:
            s = 1
            why.append(f"above {m.name}'s {fmt_money(prof.max_amount)} limit")
        score = max(1, min(5, int(round(s))))
        reason = f"{m.name}'s agent: " + ("; ".join(why) if why else "no strong link to the stated priorities") + "."
        out.append(ItemScore(item_id=item["id"], score=score, reason=reason))
    return ScoreOutput(scores=out)


# ----------------------------------------------------------------------------------------------- alignment
BRIEFING_CHECKS = {
    "cost": (("$", "budget", "cost", "spend", "price"), "What is the budget, and who approves overruns?"),
    "optionality": (("review", "exit", "revers", "pilot", "undo", "roll back", "rollback"),
                    "What is the review point or exit if this does not work?"),
    "risk": (("legal", "risk", "compliance", "contract", "security"),
             "Who has reviewed the legal and compliance risk?"),
    "speed": (("deadline", "week", "month", "date", "by q", "launch"), "What is the deadline, and what if it slips?"),
}
TERM = re.compile(r"(\d+(?:\.\d+)?)\s*-?\s*months?", re.I)


def offline_briefing(inp: FormatTask, ctx: FormatContext) -> BriefingReviewOutput:
    m = ctx.mandate(inp.user_id)
    prof = profile(m)
    briefing = str(ctx.config.get("briefing", ""))
    low = briefing.lower()
    questions = [q for t in priorities(m) for kws, q in [BRIEFING_CHECKS[t]] if not any(k in low for k in kws)]
    concerns = []
    for hit in TERM.finditer(briefing):
        if prof.max_term is not None and float(hit.group(1)) > prof.max_term:
            concerns.append(f"The briefing's {hit.group(1)}-month commitment is longer than {m.name}'s "
                            f"{prof.max_term:g}-month limit.")
            break
    for hit in MONEY.finditer(briefing):
        amount = _money(hit.group(1), hit.group(2))
        if prof.max_amount is not None and amount > prof.max_amount:
            concerns.append(f"{fmt_money(amount)} is above {m.name}'s {fmt_money(prof.max_amount)} limit.")
            break
    first = re.split(r"(?<=[.!?])\s+", briefing.strip())[0] if briefing.strip() else ctx.title
    live = interpersonal_reason(m)
    return BriefingReviewOutput(understanding=f"{m.name}'s agent read the briefing as: {_short(first, 160)}",
                                questions=questions, concerns=concerns, needs_live_conversation=live is not None,
                                live_conversation_reason=live or "")


# ----------------------------------------------------------------------------------------------- retro
RETRO_TEMPLATES = {
    "cost": ("Spend stayed visible", "Costs were reviewed too late", "Review spend every week"),
    "speed": ("We shipped on time", "Hand-offs slowed us down", "Cut one approval step from hand-offs"),
    "optionality": ("We kept the plan flexible", "Late scope changes caused rework", "Freeze scope two weeks before a release"),
    "risk": ("No compliance surprises", "Contract review started late", "Start contract review at kickoff"),
}
RETRO_PREFIX = {"went_well": re.compile(r"^\s*(?:\+|well\s*:|went well\s*:|good\s*:)\s*", re.I),
                "went_badly": re.compile(r"^\s*(?:-|badly\s*:|went badly\s*:|bad\s*:)\s*", re.I),
                "change": re.compile(r"^\s*(?:>|change\s*:|try\s*:|improve\s*:)\s*", re.I)}


def offline_retro(inp: FormatTask, ctx: FormatContext) -> RetroOutput:
    m = ctx.mandate(inp.user_id)
    cols: dict[str, list[str]] = {k: [] for k in RETRO_PREFIX}
    for u in ctx.inputs.get(inp.user_id, {}).get("updates", []):
        for raw in re.split(r"[\n;]+", u["text"]):
            for key, rx in RETRO_PREFIX.items():
                if rx.match(raw):
                    body = rx.sub("", raw, count=1).strip()
                    if body:
                        cols[key].append(body)
                    break
    if not any(cols.values()):
        for t in priorities(m)[:2] or ["speed"]:
            well, bad, change = RETRO_TEMPLATES[t]
            cols["went_well"].append(well)
            cols["went_badly"].append(bad)
            cols["change"].append(change)
    return RetroOutput(**cols)


def offline_themes(inp: ThemeInput, ctx: FormatContext) -> ThemeOutput:
    themes: list[Theme] = []
    for it in inp.items:
        t = next((t for t in themes if similar(t.label, it["text"])), None)
        if t is None:
            t = Theme(label=it["text"])
            themes.append(t)
        if it["text"] not in t.items:
            t.items.append(it["text"])
        if it.get("user_id") and it["user_id"] not in t.supporters:
            t.supporters.append(it["user_id"])
    themes.sort(key=lambda t: -len(t.supporters))
    return ThemeOutput(themes=themes)


# ----------------------------------------------------------------------------------------------- conversation prep
SHARED_TOPICS = {"cost": "Budget and cost", "speed": "Timeline and pace", "optionality": "Flexibility and review points",
                 "risk": "Risks and safeguards"}
GROUND_RULES = {
    "conflict": ["Each person describes the situation uninterrupted before anyone responds.",
                 "Talk about specific events and their effect, not about intentions."],
    "feedback": ["Use specific, recent examples.", "The person receiving feedback summarises what they heard."],
    "1:1": ["The report sets the first topic.", "End with written next steps."],
}


def offline_prep(inp: FormatTask, ctx: FormatContext) -> PrepOutput:
    m = ctx.mandate(inp.user_id)
    prefs = m.preferences or {}
    topic = _short(str(ctx.config.get("topic") or ctx.objective or ctx.title), 120)
    points = [f"What matters most to you here: {p}." for p in prefs.get("priorities", [])[:3]]
    points += [f"Your line not to cross: {r}." for r in prefs.get("red_lines", [])[:2]]
    if prefs.get("notes"):
        points.append(f"Context you gave: {_short(str(prefs['notes']), 200)}")
    points.append(f"Ask the other person what a good outcome on \"{topic}\" looks like for them.")
    mine = priorities(m)
    shared = [SHARED_TOPICS[t] for t in mine[:3]] or ["Expectations and next steps"]
    return PrepOutput(talking_points=points, shared_topics=shared,
                      desired_outcome=f"A clear next step on {topic}" + (f" that respects your {mine[0]} priority."
                                                                         if mine else "."),
                      needs_live_conversation=True,
                      live_conversation_reason="1:1s, feedback and conflicts need people talking, not agents.")


def offline_agenda(inp: AgendaInput, ctx: FormatContext) -> AgendaOutput:
    topics: list[str] = []
    for t in inp.topics:
        if t not in topics:
            topics.append(t)
    items = [AgendaItem(topic=f"Purpose: {_short(inp.topic, 100)}", minutes=3)]
    items += [AgendaItem(topic=t, minutes=5) for t in topics[:4]]
    items.append(AgendaItem(topic="Agree next steps and owners", minutes=4))
    total = sum(i.minutes for i in items)
    return AgendaOutput(agenda=items, suggested_minutes=max(15, min(30, total)),
                        ground_rules=GROUND_RULES.get(inp.kind, GROUND_RULES["1:1"]))


__all__ = ["cluster_ideas", "offline_agenda", "offline_briefing", "offline_critique", "offline_digest", "offline_ideas",
           "offline_prep", "offline_retro", "offline_scores", "offline_status", "offline_themes", "parse_update",
           "priorities", "similar", "topic_of"]

# ----------------------------------------------------------------------------------------------- learning
STUDY_CHECKS = {
    "cost": (("cost", "price", "budget", "fee"), "Does the material say what it costs to apply this?"),
    "speed": (("deadline", "timeline", "days", "weeks", "by when"), "How soon are people expected to apply this?"),
    "optionality": (("optional", "alternative", "flexib", "choose"), "Where may people choose a different approach?"),
    "risk": (("risk", "compliance", "policy", "safety", "legal"), "Which risks or policies in the material apply to my work?"),
}
SENTENCES = re.compile(r"(?<=[.!?])\s+")
LESSON_TERM = re.compile(r"[A-Za-z][A-Za-z-]{5,}")
def material_of(ctx: FormatContext) -> list[dict]:
    mods = ctx.config.get("modules")
    return [m for m in mods if isinstance(m, dict)] if isinstance(mods, list) else []
def offline_study(inp: FormatTask, ctx: FormatContext) -> BriefingReviewOutput:
    """Read the lessons against the principal's priorities: what would they need answered before they can use this?"""
    m = ctx.mandate(inp.user_id)
    mods = material_of(ctx)
    text = " ".join(f"{x.get('title', '')} {x.get('body', '')}" for x in mods)
    low = text.lower()
    questions = [q for t in priorities(m) for kws, q in [STUDY_CHECKS[t]] if not any(k in low for k in kws)]
    first = next((s for x in mods for s in SENTENCES.split(str(x.get("body", "")).strip()) if s), ctx.title)
    return BriefingReviewOutput(understanding=f"{m.name}'s agent read the material as: {_short(first, 160)}",
                                questions=questions, concerns=[])
def _key_term(sentence: str) -> str | None:
    cands = [w for w in LESSON_TERM.findall(sentence) if w.lower() not in STOP]
    return max(cands, key=len) if cands else None
def offline_quiz(inp: QuizInput, ctx: FormatContext) -> QuizOutput:
    """Questions made only from sentences in the lessons: a fill-in-the-blank with the lesson's own terms as options,
    or a true statement to confirm. Never invented facts."""
    per_module: list[list[tuple[str, str]]] = []
    for m in inp.modules:
        sents = [s.strip() for s in SENTENCES.split(str(m.get("body", "")).strip())]
        per_module.append([(str(m.get("id")), s) for s in sents if 6 <= len(s.split()) <= 30])
    pool: list[tuple[str, str]] = []
    for i in range(max((len(p) for p in per_module), default=0)):  # one sentence from each module in turn
        pool += [p[i] for p in per_module if i < len(p)]
    all_terms = list(dict.fromkeys(t for _, s in pool if (t := _key_term(s))))
    out: list[DraftQuestion] = []
    for module_id, sent in pool:
        if len(out) >= inp.count:
            break
        term = _key_term(sent)
        if not term:
            continue
        blank = sent.replace(term, "_____", 1)
        if any(similar(blank, e, 0.8) for e in inp.existing) or any(similar(blank, q.prompt, 0.8) for q in out):
            continue
        others = [t for t in all_terms if t.lower() != term.lower()][:3]
        if len(others) >= 2:
            options = [term] + others
            k = len(sent) % len(options)  # rotate so the answer is not always first
            options = options[k:] + options[:k]
            out.append(DraftQuestion(type="single", prompt=f"Fill in the blank: {blank}", options=options, correct=[term],
                                     explanation=f"The lesson says: {sent}", module_id=module_id))
        else:
            out.append(DraftQuestion(type="true_false", prompt=f"True or false: {sent}", answer=True,
                                     explanation="This sentence comes from the lesson.", module_id=module_id))
    if not out and inp.modules:
        m = inp.modules[0]
        out.append(DraftQuestion(type="short", prompt=f"In your own words, explain the main idea of \"{m.get('title', '')}\".",
                                 rubric="Covers the main points of the lesson.", model_answer=_short(str(m.get("body", "")), 400),
                                 module_id=str(m.get("id"))))
    return QuizOutput(questions=out[: max(1, inp.count)])
def offline_grade(inp: GradeInput, ctx: FormatContext) -> GradeOutput:
    """Points from how many of the key terms in the model answer the learner used. Only a suggestion. With no model answer
    or rubric to compare against, no suggestion is made: a grader decides."""
    out: list[GradeSuggestion] = []
    for it in inp.items:
        answer = str(it.get("answer", ""))
        key = words(str(it.get("model_answer") or "")) or words(str(it.get("rubric") or ""))
        top = float(it.get("max_points", 1))
        if not answer.strip():
            out.append(GradeSuggestion(question_id=str(it["question_id"]), points=0, reason="No answer was given."))
        elif key:
            hit = len(key & words(answer))
            pts = min(top, round(hit / len(key) * top * 2) / 2)
            out.append(GradeSuggestion(question_id=str(it["question_id"]), points=pts,
                                       reason=f"The answer uses {hit} of {len(key)} key terms from the model answer."))
    return GradeOutput(suggestions=out)