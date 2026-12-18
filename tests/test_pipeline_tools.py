"""The platform's tools as pipeline steps: run on one file one after another, saved under each tool's name,
refused when the file kind does not fit or the tool is switched off.

Run: python -m pytest tests/test_pipeline_tools.py -q"""
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="pl_tools_"))

import pytest  # noqa: E402

import pipelines as P  # noqa: E402
import samples  # noqa: E402
import storage  # noqa: E402


class Ctx:
    profile = {"full_name": "أ. سالم", "organization": "مدرسة الأفق"}

    def __init__(self):
        self.saved = []

    def logo(self):
        return None

    def save(self, fmt, filename, content, payload, recipe, facts, tool=None):
        self.saved.append({"tool": tool and tool[0], "name": filename, "fmt": fmt, "content": content})
        return {"id": len(self.saved), "name": filename, "fmt": fmt, "size": len(content)}


def run(definition, filename, data):
    pipe = P.validate(definition)
    ctx = Ctx()
    state = P.start(1, {"id": 1, "name": pipe["name"], "definition": pipe}, filename, data)
    for _ in range(50):
        if state["done"]:
            break
        state = P.advance(state["token"], 1, ctx)
    return state, ctx


def test_several_tools_work_on_the_same_lesson():
    lesson = samples.lesson_pdf()
    state, ctx = run({"name": "درس كامل", "source": "pdf", "steps": [
        {"type": "tool_lesson", "options": {"fmt": "pptx"}}, {"type": "tool_lesson", "options": {"fmt": "pdf"}},
        {"type": "tool_activities", "options": {"fmt": "xlsx"}}, {"type": "pdf_save"}]}, "دورة الماء.pdf", lesson)
    assert [s["status"] for s in state["steps"]] == ["ok"] * 4
    assert [(f["tool"], f["name"].rsplit(".", 1)[1]) for f in ctx.saved] == [
        ("lesson_builder", "pptx"), ("lesson_builder", "pdf"), ("class_activities", "xlsx"), (None, "pdf")]
    assert ctx.saved[0]["content"][:2] == b"PK" and ctx.saved[1]["content"][:4] == b"%PDF"
    assert ctx.saved[3]["content"] == lesson  # the tools hand on the PDF they received
    assert ctx.saved[1]["name"] == "دورة الماء - بنك الأسئلة.pdf"
    assert dict(state["steps"][0]["facts"])["الشرائح"]


def test_curriculum_from_contents_and_schedule_from_a_cleaned_table():
    state, ctx = run({"name": "خطة", "source": "pdf", "steps": [{"type": "tool_curriculum", "options": {"weeks": "12"}}]},
                     "فهرس.pdf", samples.contents_pdf())
    assert state["steps"][0]["status"] == "ok" and dict(state["steps"][0]["facts"])["الأسابيع"] == "12"
    assert ctx.saved[0]["tool"] == "curriculum_planner"
    state, ctx = run({"name": "جداول", "source": "table", "steps": [{"type": "table_clean"}, {"type": "tool_schedule"}]},
                     "الجدول.xlsx", samples.trainers_xlsx())
    assert [s["status"] for s in state["steps"]] == ["ok", "ok"]
    assert ctx.saved[0]["tool"] == "trainer_schedule" and ctx.saved[0]["content"][:4] == b"%PDF"


def test_a_tool_never_receives_a_kind_it_cannot_read():
    for steps, source in (([{"type": "tool_lesson"}], "table"), ([{"type": "pdf_text"}, {"type": "tool_activities"}], "pdf")):
        with pytest.raises(P.PipelineError, match="تحتاج"):
            P.validate({"name": "x", "source": source, "steps": steps})
    assert P.validate({"name": "x", "source": "pdf", "steps": [{"type": "tool_schedule"}]})  # a schedule may be a PDF


def test_options_are_limited_to_known_choices():
    step = P.clean_step({"type": "tool_lesson", "options": {"fmt": "wordwall", "level": "<b>"}})
    assert step["options"] == {"fmt": "pptx", "level": "intermediate"}


def test_a_switched_off_tool_is_hidden_and_refused(monkeypatch):
    settings = {**storage.load_settings(), "disabled_tools": ["lesson_builder"]}
    monkeypatch.setattr(storage, "load_settings", lambda: settings)
    assert "tool_lesson" not in P.catalogue()["steps"] and "tool_activities" in P.catalogue()["steps"]
    with pytest.raises(P.PipelineError, match="متوقفة"):
        P.validate({"name": "x", "source": "pdf", "steps": [{"type": "tool_lesson"}]})


def test_a_failing_tool_stops_the_run_with_a_clear_message():
    state, ctx = run({"name": "x", "source": "pdf", "steps": [{"type": "tool_schedule"}, {"type": "pdf_save"}]},
                     "درس.pdf", samples.scanned_pdf())
    assert [s["status"] for s in state["steps"]] == ["bad", "skip"]
    assert state["steps"][0]["message"] and not ctx.saved
