"""حصة الانتظار: a whole class for a teacher covering someone else's, with no roster: teams, a quiz, true or false,
a touch race and the winners, timed to the period. This module gives the questions of a grade's subject."""
import bank_catalog
import shared_bank

MAX_QUESTIONS = 400  # each bank: more than a class can play


def flat(data: dict) -> list[dict]:
    """The questions a class can play with on the screen: multiple choice with the right choice set and at least two
    choices, and true or false with its answer. Essays, and questions with no answer, are left out."""
    out = []
    for term in (data.get("terms") or {}).values():
        for unit in term.get("units") or []:
            for lesson in unit.get("lessons") or []:
                for q in lesson.get("questions") or []:
                    if q.get("kind") == "mcq":
                        choices = q.get("choices") or []
                        a = q.get("answer")
                        if isinstance(a, int) and not isinstance(a, bool) and 0 <= a < len(choices) and choices[a] \
                                and sum(1 for c in choices if c) >= 2:
                            out.append({"kind": "mcq", "text": q["text"], "choices": choices, "answer": a, "level": q.get("level", "")})
                    elif q.get("kind") == "tf" and isinstance(q.get("answer"), bool):
                        out.append({"kind": "tf", "text": q["text"], "answer": q["answer"], "level": q.get("level", "")})
                    if len(out) >= MAX_QUESTIONS:
                        return out
    return out


def questions(catalog: str, user: dict | None) -> dict:
    """«بنك منجزي» of the grade's subject, and the teacher's school bank of it when they have a school."""
    if not bank_catalog.valid(catalog):
        raise ValueError("اختر الصف والمادة.")
    out = {"label": bank_catalog.label(catalog), "public": flat(shared_bank.public(catalog)), "school": []}
    if user and user.get("school_id"):
        out["school"] = flat(shared_bank.school(user["school_id"], catalog))
    return out
