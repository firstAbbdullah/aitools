import io

import curriculum_planner
import planner_exporters


def test_lessons_go_on_the_teaching_days_only():
    grid, overflow = curriculum_planner.distribute(["أ", "ب", "ج"], 2, 1, [0, 2])
    assert grid == [["أ", "", "ب", "", ""], ["ج", "", "", "", ""]] and overflow == 0
    grid, _ = curriculum_planner.distribute(["أ", "ب"], 2, 5, "1,3")  # «أسبوع كامل» = every teaching day of a week
    assert grid == [["", "أ", "", "أ", ""], ["", "ب", "", "ب", ""]]
    assert curriculum_planner.parse_days("x,9") == [0, 1, 2, 3, 4]
    assert curriculum_planner.parse_days([4, "1", 1]) == [1, 4]


def test_exports_show_only_the_teaching_days():
    from openpyxl import load_workbook
    payload = {"header": {"subject": "العلوم", "start_date": "2026-08-23", "weeks": 16, "calendar": "gregorian", "days": [0, 2]},
               "grid": [[f"درس {w}-{d}" for d in range(5)] for w in range(16)]}
    plan = curriculum_planner.sanitize_plan(payload)
    assert plan["days"] == [0, 2]
    ws = load_workbook(io.BytesIO(planner_exporters.to_excel(plan))).active
    assert ws.max_column == 3
    texts = {str(c.value) for row in ws.iter_rows() for c in row if c.value}
    assert "درس 0-0" in texts and "درس 0-2" in texts and "درس 0-1" not in texts
    assert any(t.startswith("إجازة الخريف") for t in texts)  # the skipped holiday week shows as one band
    assert planner_exporters.to_pdf(plan).startswith(b"%PDF")
    assert curriculum_planner.sanitize_plan({**payload, "header": {**payload["header"], "days": None}})["days"] == [0, 1, 2, 3, 4]
