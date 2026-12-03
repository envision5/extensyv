"""The prep assistant's model calls: the question plan, the conversation, and the plain-language readback. Each is one
structured call with an offline version, like every other station.
What the assistant must never do is enforced here, in code, not in the prompt:
- a question that recommends or favors an option is refused (`neutral`),
- an answer from the conversation is accepted only if it fits the question it claims to answer (`normalize`),
- when the model cannot produce a usable plan, the person gets the standard questions and is told so. Nothing is hidden.
"""
from __future__ import annotations
import json
import re
from typing import Any, Literal
from pydantic import BaseModel, Field
from ..agents.base import load_prompt
from ..services.errors import Invalid
QType = Literal["notes", "rank", "number", "text", "choice", "yes_no"]
QField = Literal["notes_extra", "priorities", "stakes_above", "term_limit", "red_lines", "rules", "notes"]
class Question(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    topic: str = Field(default="", max_length=80)
    text: str = Field(min_length=3, max_length=500)
    type: QType = "text"
    options: list[str] = Field(default_factory=list, max_length=12)
    field: QField = "notes"
    purpose: str = Field(default="", max_length=200)
    required: bool = True
    decision_id: str = ""
class QuestionPlan(BaseModel):
    questions: list[Question] = Field(min_length=1, max_length=12)
class ChatAnswer(BaseModel):
    question_id: str
    value: Any = None
class ChatTurn(BaseModel):
    reply: str = Field(max_length=2000)
    answer: ChatAnswer | None = None
    done: bool = False
class Readback(BaseModel):
    summary: str = Field(max_length=2000)
# ----------------------------------------------------------------------------------------------- neutrality
LEADING = re.compile(r"\b(recommend\w*|we suggest|i suggest|best (option|choice|deal)|better (option|choice|deal)|better than|"
                     r"you should (choose|pick|prefer|go with|select|take)|obviously|clearly the)\b", re.I)
def neutral(text: str) -> bool:
    return LEADING.search(text) is None
def check_plan(plan: QuestionPlan) -> None:
    """Raise Invalid when a plan could steer the person or does not hang together."""
    ids = [q.id for q in plan.questions]
    if len(ids) != len(set(ids)):
        raise Invalid("question ids must be unique")
    if plan.questions[0].type != "notes":
        raise Invalid("the first question must ask whether there is anything else to read")
    for q in plan.questions:
        if not neutral(q.text) or not neutral(q.purpose):
            raise Invalid(f"question {q.id} leans toward an option")
        if q.type == "rank" and len(q.options) < 2:
            raise Invalid(f"question {q.id} needs options to rank")
        if q.type == "choice" and len(q.options) < 2:
            raise Invalid(f"question {q.id} needs options to choose from")
    if not any(q.field in ("priorities", "red_lines") for q in plan.questions):
        raise Invalid("the plan never asks about priorities or red lines")
# ----------------------------------------------------------------------------------------------- the standard plan
def standard_plan(brief: dict[str, Any]) -> QuestionPlan:
    decisions = brief.get("decisions", [])
    options = [o for d in decisions for o in d.get("options", [])]
    has_amount = any(o.get("amount") for o in options)
    has_term = any(o.get("term_months") for o in options)
    topic = brief["extensyv"]["objective"] or brief["extensyv"]["title"]
    factors = (["cost"] if has_amount else []) + (["flexibility"] if has_term else []) + ["risk", "speed", "relationships"]
    qs = [Question(id="notes", topic="Before we start", type="notes", field="notes_extra", required=False,
                   text="Is there anything else I should read before we start: notes, e-mails or documents? Paste notes here, "
                        "or add a document and refresh the sources. You can also say there is nothing.",
                   purpose="Anything the person knows that is not in the Extensyv"),
          Question(id="priorities", topic="What matters", type="rank", options=factors[:5], field="priorities",
                   text=f"For \"{topic}\", put what matters to you in order, most important first.",
                   purpose="Priorities for the agent to argue")]
    if has_amount:
        qs.append(Question(id="stakes", topic="Your limit", type="number", field="stakes_above", required=False,
                           text="Above what yearly amount do you want to decide yourself, rather than let your agent argue for you?",
                           purpose="When the agent stops and asks"))
    if has_term:
        qs.append(Question(id="term", topic="Your limit", type="number", field="term_limit", required=False,
                           text="What is the longest term, in months, you would accept?", purpose="A red line on length"))
    qs.append(Question(id="never", topic="Lines you will not cross", type="text", field="red_lines", required=False,
                       text="Is there anything your agent must never agree to, whatever else is on offer? One per line, or say none.",
                       purpose="Red lines"))
    for d in decisions[:2]:
        qs.append(Question(id=f"know_{len(qs)}", topic=d["title"][:80], type="text", field="notes", required=False,
                           decision_id=d["id"], text=f"What do you know about \"{d['title']}\" that the documents do not show?",
                           purpose="Context only the person has"))
    qs.append(Question(id="rule", topic="A rule of your own", type="text", field="rules", required=False,
                       text="Is there a rule you want your agent to follow without exception, in your own words?",
                       purpose="Rules in words"))
    return QuestionPlan(questions=qs[:12])
async def make_plan(llm: Any, brief: dict[str, Any]) -> tuple[QuestionPlan, str, str]:
    """(plan, source, note). The assistant's own plan when valid; otherwise the standard one, and the note says why."""
    standard = standard_plan(brief)
    if getattr(llm, "provider", "mock") == "mock":
        return standard, "standard", ""
    user = json.dumps({**brief, "standard_plan": standard.model_dump()}, default=str, indent=2)
    try:
        plan = await llm.structured(station="prep_plan", system=load_prompt("prep_plan"), user=user, schema=QuestionPlan,
                                    offline=lambda: standard)
        check_plan(plan)
        return plan, "assistant", ""
    except Exception as e:  # noqa: BLE001 - the person is told, and gets questions that are always safe to ask
        return standard, "standard", f"The assistant could not tailor the questions ({type(e).__name__}), so these are the standard ones."
# ----------------------------------------------------------------------------------------------- answers
_NUMBER = re.compile(r"(\d[\d,.]*)\s*([kKmM](?![A-Za-z]))?")  # "12 months" is 12, "12m" is twelve million
def parse_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    m = _NUMBER.search(str(value or "").replace("$", "").replace("€", ""))
    if not m:
        return None
    digits = re.sub(r"[,\s]", "", m.group(1))
    try:
        n = float(digits)
    except ValueError:
        return None
    return n * {"k": 1_000, "m": 1_000_000}.get((m.group(2) or "").lower(), 1)
NONE_WORDS = {"none", "nothing", "no", "n/a", "nope", "nada", "ninguno", "ninguna"}
def normalize(q: Question, value: Any) -> Any:
    """The answer in the shape its question expects, or `Invalid`. None means the person skipped an optional question."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if q.required:
            raise Invalid("This question needs an answer")
        return None
    if q.type in ("text", "notes"):
        text = str(value).strip()[:2000]
        low = text.lower()
        if low in NONE_WORDS:
            return None
        if q.type == "notes" and len(low.split()) <= 8 and re.match(r"^(no|none|nothing|nope|nada|n/a)\b", low):
            return None  # "no notes, nothing else to read" answers the question "is there anything else to read?"
        return text
    if q.type == "number":
        n = parse_number(value)
        if n is None:
            raise Invalid("Give a number")
        return n
    if q.type == "yes_no":
        if isinstance(value, bool):
            return value
        v = str(value).strip().lower()
        if v in ("yes", "y", "true", "sí", "si"):
            return True
        if v in ("no", "n", "false"):
            return False
        raise Invalid("Answer yes or no")
    if q.type == "choice":
        if value not in q.options:
            raise Invalid("Pick one of the options")
        return value
    if q.type == "rank":
        items = value if isinstance(value, list) else re.split(r"[,>\n]| then ", str(value))
        picked: list[str] = []
        for item in items:
            name = str(item).strip().lower()
            hit = next((o for o in q.options if o.lower() == name or (name and o.lower().startswith(name))), None)
            if hit is None and name:
                hit = next((o for o in q.options if o.lower() in name), None)
            if hit and hit not in picked:
                picked.append(hit)
        if not picked:
            raise Invalid("Put the options in order: " + ", ".join(q.options))
        return picked + [o for o in q.options if o not in picked]
    raise Invalid("Unknown question type")
# ----------------------------------------------------------------------------------------------- the conversation
def offline_turn(plan: QuestionPlan, answers: dict[str, Any], message: str, current: Question | None) -> ChatTurn:
    """No model: the message is the answer to the current question, then the next question is asked."""
    answered = dict(answers)
    out: ChatAnswer | None = None
    note = ""
    if current is not None:
        try:
            value = normalize(current, message)
            out = ChatAnswer(question_id=current.id, value=value)
            answered[current.id] = value
        except Invalid as e:
            return ChatTurn(reply=f"I could not use that. {e.message}. {current.text}")
        note = "Thanks. "
    nxt = next((q for q in plan.questions if q.id not in answered), None)
    if nxt is None:
        return ChatTurn(reply=note + "That is everything I needed. I can draft your mandate now.", answer=out, done=True)
    return ChatTurn(reply=note + nxt.text + (f" ({', '.join(nxt.options)})" if nxt.type == "rank" else ""), answer=out)
async def chat_turn(llm: Any, brief: dict[str, Any], plan: QuestionPlan, answers: dict[str, Any], transcript: list[dict[str, str]],
                    message: str) -> ChatTurn:
    current = next((q for q in plan.questions if q.id not in answers), None)
    if getattr(llm, "provider", "mock") == "mock":
        return offline_turn(plan, answers, message, current)
    user = json.dumps({"extensyv": brief["extensyv"], "documents": brief.get("documents", []), "plan": plan.model_dump(),
                       "answers": answers, "current_question": current.model_dump() if current else None,
                       "transcript": transcript[-12:], "message": message}, default=str, indent=2)
    try:
        turn = await llm.structured(station="prep_chat", system=load_prompt("prep_chat"), user=user, schema=ChatTurn,
                                    offline=lambda: offline_turn(plan, answers, message, current))
    except Exception:  # noqa: BLE001 - say so and keep going with the plain flow
        turn = offline_turn(plan, answers, message, current)
        turn.reply = "(The assistant is not available, so I am following the standard questions.) " + turn.reply
        return turn
    if not neutral(turn.reply):
        turn = offline_turn(plan, answers, message, current)
    if turn.answer is not None:  # accept only what fits the question it claims to answer
        q = next((x for x in plan.questions if x.id == turn.answer.question_id), None)
        try:
            if q is None:
                raise Invalid("unknown question")
            turn.answer.value = normalize(q, turn.answer.value)
        except Invalid:
            turn.answer = None
    return turn
async def readback_summary(llm: Any, mandate: dict[str, Any]) -> str:
    local = offline_summary(mandate)
    if getattr(llm, "provider", "mock") == "mock":
        return local
    try:
        out = await llm.structured(station="prep_readback", system=load_prompt("prep_readback"),
                                   user=json.dumps({"mandate": mandate}, default=str), schema=Readback,
                                   offline=lambda: Readback(summary=local))
        return out.summary
    except Exception:  # noqa: BLE001 - the factual summary is built in code and is always correct
        return local
def offline_summary(m: dict[str, Any]) -> str:
    """A summary built from the fields alone, so the readback is exactly what was said."""
    lines = []
    if m.get("priorities"):
        lines.append("Your agent will argue for, in this order: " + ", ".join(m["priorities"]) + ".")
    for r in m.get("red_lines", []):
        lines.append(f"It will refuse anything that breaks this: {r}.")
    for r in m.get("rules", []):
        lines.append(f"It will follow this rule without exception: {r}.")
    if m.get("stakes_above"):
        lines.append(f"It will stop and ask you, instead of answering for you, above {m['stakes_above']:,.0f}.")
    if not lines:
        lines.append("Your agent has nothing specific to argue yet. It will ask you whenever a question comes up.")
    return " ".join(lines)
