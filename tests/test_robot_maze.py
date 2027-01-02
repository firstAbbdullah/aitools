"""روبوت المتاهة: every level can be passed with the lesson's idea, and the shortcuts a level forbids are caught.
The engine is the same file the student's browser runs (static/robot/robot_world.py)."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "static" / "robot"
spec = importlib.util.spec_from_file_location("robot_world", ROOT / "robot_world.py")
rw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rw)
LEVELS = {lv["id"]: lv for g in json.loads((ROOT / "levels.json").read_text(encoding="utf-8"))["grades"] for lv in g["levels"]}

SOLUTIONS = {
    "m1-1": "move()\nmove()\nturn_right()\nmove()\nmove()\nturn_left()\nmove()\nmove()\n",
    "m1-2": "# لليمين خطوة\nmove()\nturn_right()\nmove(2)\nturn_left()\nmove(3)\n",
    "m1-3": "steps = 4\nmove(steps)\nturn_right()\nmove(steps)\n",
    "m1-4": "steps = int(input(\"كم خطوة؟ \"))\nmove(steps)\n",
    "m1-5": "steps = \"3\"\nmove(int(steps))\n",
    "m1-6": "steps = 3\nmove(steps * 2 - 1)\n",
    "m1-7": "pen_down()\nmove(2)\nturn_right()\nmove(2)\nturn_right()\nmove(2)\nturn_right()\nmove(2)\n",
    "m1-8": "n = int(input())\nmove(n)\nturn_right()\nmove(n * 2)\n",
    "m2-1": "print(wall_ahead())\nmove()\nprint(wall_ahead())\n",
    "m2-2": "move()\nif wall_ahead():\n    turn_right()\nmove()\n",
    "m2-3": "move()\nif not wall_right():\n    turn_right()\n    move()\nelse:\n    move()\n",
    "m2-4": "move()\nif not wall_ahead():\n    move()\nelif not wall_right():\n    turn_right()\n    move()\nelse:\n    turn_left()\n    move()\n",
    "m2-5": "if wall_ahead():\n    if wall_right():\n        turn_left()\n    else:\n        turn_right()\nmove()\n",
    "m2-6": "for i in range(6):\n    move()\n",
    "m2-7": "while True:\n    move()\n    if at_flag():\n        break\n",
    "m2-8": "for i in range(3):\n    for j in range(2):\n        move()\n    turn_right()\n    for j in range(2):\n        move()\n    turn_left()\n",
    "m2-9": "def turn_left():\n    for i in range(3):\n        turn_right()\n\nmove(2)\nturn_left()\nmove(2)\nturn_right()\nmove(2)\nturn_left()\nmove(2)\n",
    "m2-10": "def go(n):\n    move(n)\n    return n\n\ntotal = go(3)\nturn_right()\ntotal = total + go(2)\nprint(total)\n",
    "m3-1": ("path = [\"move\", \"move\", \"move\", \"right\", \"move\", \"move\", \"left\", \"move\", \"move\"]\nfor step in path:\n"
             "    if step == \"move\":\n        move()\n    elif step == \"right\":\n        turn_right()\n    else:\n        turn_left()\n"),
    "m3-2": "path = [\"move\", \"move\"]\npath.append(\"move\")\npath.append(\"move\")\nprint(len(path))\nfor step in path:\n    move()\n",
    "m3-3": "print(maze[1][3])\nmaze[1][3] = 0\nmove(5)\n",
    "m3-4": "goal = (1, 6)\nwhile where() != goal:\n    move()\n",
    "m3-5": ("import random\nd = random.choice([\"right\", \"left\"])\nif d == \"right\":\n    turn_right()\nelse:\n    turn_left()\n"
             "while not at_flag():\n    move()\n"),
    "m3-6": "import math\nd = math.dist(where(), flag)\nprint(d)\nmove(int(d))\n",
    "m3-7": "for c in range(1, 6):\n    paint(2, c, \"yellow\")\npaint(4, 3, \"red\")\n",
    "m3-8": "on_key(\"Up\", move)\non_key(\"Right\", turn_right)\non_key(\"Left\", turn_left)\n",
    "m3-9": None,  # its starter, with the moves after it
}


def run(lid, code, inputs=None):
    lv = LEVELS[lid]
    return rw.run(lv, code, lv.get("inputs", []) if inputs is None else inputs)


def test_every_level_has_a_solution():
    assert set(SOLUTIONS) == set(LEVELS)


@pytest.mark.parametrize("lid", sorted(LEVELS))
def test_each_level_can_be_passed(lid):
    code = SOLUTIONS[lid]
    if lid == "m3-9":
        code = LEVELS[lid]["starter"] + "move(2)\nturn_right()\nmove(2)\nturn_left()\nmove(2)\nturn_left()\nmove(2)\n"
    res = run(lid, code)
    if lid == "m3-8":  # the keys move it, after the program has set them
        assert res["runs"][0]["status"] == "keys", res
        for k in ["Up", "Up", "Right", "Up", "Up", "Left", "Up"]:
            assert not rw.key(k)["ok"]
        assert rw.key("Up")["ok"]
        return
    assert res["ok"], (lid, [(r["status"], r["msg"], r["line"]) for r in res["runs"]])


def test_random_picks_either_flag():
    for _ in range(12):
        assert run("m3-5", SOLUTIONS["m3-5"])["ok"]


def test_fixed_moves_do_not_pass_a_level_with_many_mazes():
    res = run("m2-2", "move()\nif True:\n    turn_right()\nmove()\n")
    assert not res["ok"] and res["runs"][0]["ok"] and res["runs"][1]["status"] == "crash"
    assert "المتاهة رقم 2" in res["msg"]


@pytest.mark.parametrize("lid,code,words", [
    ("m2-6", "move(6)\n", "حلقة for"),
    ("m2-6", "for i in range(3):\n    move()\nmove()\nmove()\nmove()\n", "مرة وحدة"),
    ("m1-2", "move()\nturn_right()\nmove(2)\nturn_left()\nmove(3)\n", "تعليق"),
    ("m1-4", "move(5)\n", "input()"),
    ("m1-7", "pen_down()\nmove(2)\nturn_right()\nmove(2)\n", "الرسم ما طابق"),
    ("m2-1", "move()\nprint(wall_ahead())\n", "المطلوب: False / True"),
    ("m3-3", "maze[1][3] = 0\nmaze[1][4] = 1\nmaze[1][4] = 0\nmaze[1][2] = 1\nmaze[1][2] = 0\nmove(5)\n", None),
    ("m2-9", "turn_left()\n", "مو متاح"),
])
def test_what_a_level_refuses(lid, code, words):
    res = run(lid, code)
    if words is None:
        assert res["ok"]
        return
    text = res["runs"][-1]["msg"]
    assert not res["ok"] and words in text, text


@pytest.mark.parametrize("code,words,line", [
    ("for i in range(3)\n    move()\n", "النقطتين", 1),
    ("for i in range(3):\nmove()\n", "مسافة بادئة", 2),
    ("move(\"3\")\n", "نص", 1),
    ("Move()\n", "قصدك move", 1),
    ("steps = 2\nmove(stepz)\n", "stepz", 2),
    ("move(9)\n", "صدم", 1),
    ("while True:\n    turn_right()\n", "حلقة ما تنتهي", 0),
    ("import os\n", "import random", 1),
    ("open('x')\n", "open", 1),
])
def test_mistakes_are_told_in_arabic(code, words, line):
    r = run("m2-6", code)["runs"][0]
    assert not r["ok"] and words in r["msg"], r["msg"]
    if line:
        assert r["line"] == line


def test_the_steps_show_the_lines_and_the_variables():
    r = run("m1-3", SOLUTIONS["m1-3"])["runs"][0]
    lines = [e for e in r["events"] if e["t"] == "line"]
    assert [e["n"] for e in lines] == [1, 2, 3, 4]
    assert lines[1]["vars"] == {"steps": "4"} and "move" not in lines[1]["vars"]
    assert [e["t"] for e in r["events"]].count("move") == 8
    assert (r["scene"]["r"], r["scene"]["c"], r["scene"]["d"]) == (1, 1, 1)  # the board starts where the robot started


def test_the_students_maze_must_be_a_real_one():
    lv = LEVELS["m3-9"]
    res = run("m3-9", "maze = [[1, 1, 1], [1, 0, 1], [1, 1, 1]]\nflag = (1, 1)\n")
    assert not res["ok"] and "جدران" in res["runs"][0]["msg"]
    bad = lv["starter"].replace("[1, 1, 1, 1, 1, 1, 1],\n]", "[1, 1, 1, 1, 1, 1],\n]")
    assert "نفس الطول" in run("m3-9", bad + "move(2)\n")["runs"][0]["msg"]


def test_the_page_and_the_library_are_served(guest):
    client = guest
    r = client.get("/robot")
    assert r.status_code == 200 and "روبوت المتاهة" in r.text
    assert client.get("/static/robot/levels.json").status_code == 200
    assert client.get("/static/robot/robot_world.py").status_code == 200
    w = client.get("/static/vendor/pyodide/pyodide.asm.wasm")
    assert w.status_code == 200 and w.headers["content-type"] == "application/wasm"
    assert "'wasm-unsafe-eval'" in r.headers["content-security-policy"]
