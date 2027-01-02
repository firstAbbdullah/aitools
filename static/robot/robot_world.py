"""روبوت المتاهة: the world the student's Python moves a robot in. The same file runs in the student's browser (Pyodide,
static/js/robot_worker.js) and in the tests (tests/test_robot_maze.py), so what a level accepts is checked the same way.

run(level, code, inputs) -> {"ok", "runs": [{"events", "status", "msg", "line"}], "msg"}
A level has one maze or more ("mazes"): the code must bring the robot to the flag in every one of them, so a level that
teaches «if» cannot be passed by a fixed list of moves. Events are what the page animates: lines run (with the
variables at that moment), moves, turns, prints, paints, and the maze itself when the student's code changes it.
"""
import ast
import io
import sys
import tokenize

DIRS = [(-1, 0), (0, 1), (1, 0), (0, -1)]  # north, east, south, west: turn_right() goes clockwise
DIR_NAMES = {"N": 0, "E": 1, "S": 2, "W": 3}
MAX_LINES = 4000      # lines run before the program is stopped as a loop that does not end
MAX_STEPS = 400       # robot moves in one run
MAX_PRINT = 200
COLORS = {"red", "yellow", "green", "blue", "orange", "purple", "white", "black", "pink", "brown", "gray"}
KEYS = {"Up", "Down", "Left", "Right", "space"}
ALLOWED_IMPORTS = {"random", "math"}
ALL_COMMANDS = ["move", "turn_right", "turn_left", "wall_ahead", "wall_right", "wall_left", "at_flag", "where",
                "pen_down", "pen_up", "paint", "on_key"]
CODE_FILE = "<code>"


class RobotError(Exception):
    """A mistake the page shows in Arabic, with its line."""


class Crash(RobotError):
    pass


class TooLong(RobotError):
    pass


# ---------------------------------------------------------------- the maze

def parse(rows):
    """A maze written as text: # wall, . open, S start, F flag (more than one F: any of them), o a cell to draw or
    paint. Returns the grid of 0/1 and the places marked."""
    grid, start, flags, marks = [], None, [], []
    for r, row in enumerate(rows):
        line = []
        for c, ch in enumerate(row):
            line.append(1 if ch == "#" else 0)
            if ch == "S":
                start = (r, c)
            elif ch == "F":
                flags.append((r, c))
            elif ch == "o":
                marks.append((r, c))
        grid.append(line)
    return grid, start, flags, marks


def _short(v, depth=0):
    """A variable's value as the page shows it (short, and only the kinds a student meets)."""
    if isinstance(v, bool) or v is None or isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return repr(v) if len(v) <= 40 else repr(v[:37] + "...")
    if isinstance(v, (list, tuple)) and depth < 2:
        inner = ", ".join(_short(x, depth + 1) for x in v[:8]) + (", ..." if len(v) > 8 else "")
        return f"[{inner}]" if isinstance(v, list) else f"({inner}{',' if len(v) == 1 else ''})"
    if isinstance(v, (list, tuple)):
        return "[...]" if isinstance(v, list) else "(...)"
    if callable(v):
        return "دالة"
    return type(v).__name__


class World:
    def __init__(self, level: dict, maze_rows, inputs=()):
        grid, start, flags, marks = parse(maze_rows)
        self.level = level
        self.grid = grid
        self.r, self.c = start
        self.start = start
        self.d = DIR_NAMES.get(level.get("dir", "E"), 1)
        self.flags = flags
        self.marks = marks
        self.inputs = [str(x) for x in inputs]
        self.events: list[dict] = []
        self.out: list[str] = []
        self.trail: list[tuple] = []
        self.painted: dict = {}
        self.pen = False
        self.steps = 0
        self.lines = 0
        self.keys: dict = {}
        self.ns: dict = {}
        self._shown = None

    # what the page draws first
    def scene(self) -> dict:
        return {"grid": self.grid, "r": self.r, "c": self.c, "d": self.d, "flags": [list(f) for f in self.flags],
                "marks": [list(m) for m in self.marks]}

    def _ev(self, **e):
        self.events.append(e)

    def _maze_now(self):
        """The maze and the flag as the student's code has them (a level may give them `maze` and `flag` to change)."""
        g = self.ns.get("maze", self.grid) if self.level.get("maze_var") else self.grid
        f = self.ns.get("flag") if self.level.get("own_flag") else None
        return g, f

    def _sync(self):
        """After each command: tell the page if the student changed the maze or the flag."""
        if not self.level.get("maze_var"):
            return
        g, f = self._maze_now()
        snap = repr(g) + repr(f)
        if snap != self._shown:
            self._shown = snap
            ok = _valid_grid(g)
            if ok is True:
                self.grid = [list(row) for row in g]
                if f is not None and _is_cell(f):
                    self.flags = [tuple(f)]
                self._ev(t="maze", grid=self.grid, flags=[list(x) for x in self.flags])

    def _open(self, r, c) -> bool:
        g = self.grid
        return 0 <= r < len(g) and 0 <= c < len(g[r]) and not g[r][c]

    def _ahead(self, turn=0):
        dr, dc = DIRS[(self.d + turn) % 4]
        return self.r + dr, self.c + dc

    # ---- the commands the student calls
    def move(self, n=1):
        self._sync()
        if isinstance(n, bool) or not isinstance(n, int):
            if isinstance(n, str):
                raise RobotError(f"move تحتاج رقم، وأنت أعطيتها نص {n!r}. الرقم يكتب بدون علامات تنصيص، أو حوّله بـ int()")
            if isinstance(n, float):
                raise RobotError(f"move تحتاج عدد صحيح، وأنت أعطيتها {n!r}. استخدم int() أو round()")
            raise RobotError("move تحتاج عدد الخطوات رقم صحيح، مثل move(3)")
        if n < 0:
            raise RobotError("عدد الخطوات ما يكون سالب")
        for _ in range(n):
            r, c = self._ahead()
            if not self._open(r, c):
                self._ev(t="crash", r=r, c=c)
                raise Crash("الروبوت صدم في جدار")
            self.r, self.c = r, c
            self.steps += 1
            if self.steps > MAX_STEPS:
                raise TooLong("الروبوت مشى كثير. يمكن فيه حلقة ما تنتهي؟")
            self._ev(t="move", r=r, c=c)
            if self.pen:
                self._draw()

    def turn_right(self):
        self.d = (self.d + 1) % 4
        self._ev(t="turn", d=self.d)

    def turn_left(self):
        self.d = (self.d + 3) % 4
        self._ev(t="turn", d=self.d)

    def wall_ahead(self):
        self._sync()
        return not self._open(*self._ahead())

    def wall_right(self):
        self._sync()
        return not self._open(*self._ahead(1))

    def wall_left(self):
        self._sync()
        return not self._open(*self._ahead(3))

    def at_flag(self):
        self._sync()
        return (self.r, self.c) in self.flags

    def where(self):
        return (self.r, self.c)

    def _draw(self):
        cell = (self.r, self.c)
        if cell not in self.trail:
            self.trail.append(cell)
        self._ev(t="draw", r=self.r, c=self.c)

    def pen_down(self):
        self.pen = True
        self._draw()

    def pen_up(self):
        self.pen = False

    def paint(self, r, c, color="yellow"):
        for v in (r, c):
            if isinstance(v, bool) or not isinstance(v, int):
                raise RobotError("paint تحتاج رقم الصف ورقم العمود أعداد صحيحة، مثل paint(2, 3, \"yellow\")")
        if not (0 <= r < len(self.grid) and 0 <= c < len(self.grid[0])):
            raise RobotError(f"الخانة ({r}, {c}) برا المتاهة")
        if color not in COLORS:
            raise RobotError(f"اللون {color!r} مو معروف. جرّب واحد من: " + "، ".join(sorted(COLORS)))
        self.painted[(r, c)] = color
        self._ev(t="paint", r=r, c=c, color=color)

    def on_key(self, key, fn):
        if key not in KEYS:
            raise RobotError(f"المفتاح {key!r} مو معروف. المفاتيح: " + "، ".join(sorted(KEYS)))
        if not callable(fn):
            raise RobotError("on_key تحتاج اسم دالة بدون أقواس، مثل on_key(\"Up\", move)")
        self.keys[key] = fn

    # ---- print and input
    def print(self, *args, sep=" ", end="\n"):
        s = sep.join(str(a) for a in args)
        if len(self.out) < MAX_PRINT:
            self.out.append(s)
            self._ev(t="print", s=s)

    def input(self, prompt=""):
        if not self.inputs:
            raise RobotError("البرنامج يطلب إدخال، وما فيه قيمة. اكتبها في خانة «المدخلات»")
        v = self.inputs.pop(0)
        self.out.append(f"{prompt}{v}")
        self._ev(t="print", s=f"{prompt}{v}")
        return v


def _is_cell(f):
    return isinstance(f, (tuple, list)) and len(f) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in f)


def _valid_grid(g):
    """A maze the student wrote: rows of 0 and 1, all the same length, walled all round."""
    if not isinstance(g, list) or not (3 <= len(g) <= 14) or not all(isinstance(row, list) for row in g):
        return "المتاهة لازم تكون قائمة فيها من 3 إلى 14 قائمة (صفوف)"
    w = len(g[0])
    if not (3 <= w <= 16) or any(len(row) != w for row in g):
        return "كل صفوف المتاهة لازم تكون بنفس الطول (من 3 إلى 16 خانة)"
    if any(v not in (0, 1) or isinstance(v, bool) for row in g for v in row):
        return "خانات المتاهة تكون 0 (مفتوحة) أو 1 (جدار) بس"
    edge = g[0] + g[-1] + [row[0] for row in g] + [row[-1] for row in g]
    if not all(edge):
        return "أطراف المتاهة لازم تكون كلها جدران (1)"
    return True


# ---------------------------------------------------------------- running the student's code

_AR_SYNTAX = [
    ("expected ':'", "نسيت النقطتين «:» في آخر السطر"),
    ("expected an indented block", "السطر اللي بعد النقطتين «:» لازم يبدأ بمسافة بادئة (4 مسافات)"),
    ("unexpected indent", "فيه مسافة بادئة زيادة في أول السطر"),
    ("unindent does not match", "المسافات في أول السطر ما تطابق الأسطر اللي فوقه"),
    ("unterminated string", "نسيت تقفل علامة التنصيص \""),
    ("was never closed", "فتحت قوس وما قفلته"),
    ("unmatched", "فيه قوس مقفول زيادة"),
    ("invalid decimal literal", "فيه رقم ملصوق بحروف. تأكد من الكتابة"),
    ("Did you mean '=='", "للمقارنة استخدم == (علامتين يساوي)، و= وحدة للتخزين"),
    ("cannot assign to", "ما ينفع تخزن قيمة هنا. للمقارنة استخدم =="),
    ("invalid character", "فيه حرف غريب في الكود. يمكن فاصلة عربية «،» أو علامة تنصيص عربية؟ اكتبها بالإنجليزي"),
    ("unexpected EOF", "الكود ناقص في آخره"),
]


def _arabic_syntax(e: SyntaxError) -> str:
    text = str(e.msg or "")
    for key, ar in _AR_SYNTAX:
        if key in text:
            return ar
    return "فيه خطأ في كتابة السطر. راجع الأقواس والنقطتين والمسافات"


def _line_of(tb) -> int:
    line = 0
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == CODE_FILE:
            line = tb.tb_lineno
        tb = tb.tb_next
    return line


def _arabic_error(e: BaseException, allowed: list) -> str:
    if isinstance(e, RobotError):
        return str(e)
    if isinstance(e, NameError):
        name = getattr(e, "name", None) or (str(e).split("'")[1] if "'" in str(e) else "")
        if name in ALL_COMMANDS:
            return f"الأمر {name}() مو متاح في هذي المرحلة"
        for known in allowed + ["print", "input", "range", "len", "int", "str", "True", "False", "None"]:
            if name.lower() == known.lower():
                return f"قصدك {known}؟ بايثون تفرق بين الحروف الكبيرة والصغيرة"
        return f"الاسم {name} ما له تعريف. تأكد إنك كتبته صح، أو إنك أعطيته قيمة قبل ما تستخدمه"
    if isinstance(e, ZeroDivisionError):
        return "ما ينفع تقسم على صفر"
    if isinstance(e, ValueError) and "invalid literal for int()" in str(e):
        bad = str(e).split(":", 1)[-1].strip()
        return f"ما قدرت أحول {bad} إلى رقم صحيح"
    if isinstance(e, IndexError):
        return "رقم الخانة أكبر من طول القائمة (الترقيم يبدأ من 0)"
    if isinstance(e, TypeError):
        msg = str(e)
        if "can only concatenate str" in msg or "unsupported operand" in msg:
            return "ما ينفع تجمع نص مع رقم. حوّل النص برقم بـ int() أو الرقم لنص بـ str()"
        if "takes" in msg and "positional argument" in msg:
            fn = msg.split("(")[0]
            return f"عدد القيم اللي بين القوسين في {fn}() ما يناسبها"
        if "not callable" in msg:
            return "فيه شي مو دالة وأنت حاط بعده أقواس ()"
        if "object is not iterable" in msg:
            return "for تحتاج شي تمشي عليه، مثل range(4) أو قائمة"
        return "فيه خطأ في نوع البيانات: " + msg
    if isinstance(e, RecursionError):
        return "الدالة تنادي نفسها بدون ما تتوقف"
    if isinstance(e, ImportError):
        return "هذي المرحلة تسمح بـ import random و import math بس"
    return f"{type(e).__name__}: {e}"


def _import(allowed):
    real = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__

    def imp(name, globals=None, locals=None, fromlist=(), level=0):
        if name.split(".")[0] not in allowed:
            raise ImportError(name)
        return real(name, globals, locals, fromlist, level)
    return imp


def _builtins(world: World, level: dict):
    import builtins
    b = {k: getattr(builtins, k) for k in dir(builtins) if not k.startswith("_")}
    for k in ("open", "exec", "eval", "compile", "exit", "quit", "help", "breakpoint", "globals", "locals", "vars",
              "memoryview", "__import__", "input", "print"):
        b.pop(k, None)
    b["print"] = world.print
    b["input"] = world.input
    b["__import__"] = _import(ALLOWED_IMPORTS if level.get("imports") else set())
    b["__build_class__"] = builtins.__build_class__
    b["__name__"] = "__main__"
    return b


def _namespace(world: World, level: dict) -> dict:
    ns = {"__builtins__": _builtins(world, level), "__name__": "__main__"}
    for name in level.get("commands", []):
        ns[name] = getattr(world, name)
    if level.get("maze_var"):
        ns["maze"] = [list(row) for row in world.grid]
    if level.get("flag_var"):
        ns["flag"] = world.flags[0] if world.flags else None
    world.ns = ns
    return ns


def _tracer(world: World, hidden: set):
    def local(frame, event, arg):
        if event == "line" and frame.f_code.co_filename == CODE_FILE:
            world.lines += 1
            if world.lines > MAX_LINES:
                raise TooLong("البرنامج طوّل كثير. يمكن فيه حلقة ما تنتهي؟")
            names = {}
            scope = dict(frame.f_globals)
            if frame.f_locals is not frame.f_globals:
                scope.update(frame.f_locals)
            for k, v in scope.items():
                if k.startswith("__") or k in hidden or type(v).__name__ == "module":
                    continue
                if callable(v) and not isinstance(v, (list, tuple)):
                    continue
                names[k] = _short(v)
                if len(names) >= 10:
                    break
            world._ev(t="line", n=frame.f_lineno, vars=names)
        return local

    def glob(frame, event, arg):
        if frame.f_code.co_filename == CODE_FILE:
            return local
        return None
    return glob


def _exec(world: World, code_obj, ns: dict) -> tuple:
    """Run it; returns (status, message, line)."""
    hidden = set(ns) - {"maze", "flag"}  # the commands; a level's maze and flag stay on show
    old = sys.gettrace()
    sys.settrace(_tracer(world, hidden))
    try:
        exec(code_obj, ns)
        world._sync()
        return "done", "", 0
    except KeyboardInterrupt:
        raise
    except BaseException as e:  # the student's own code: anything it raises is shown to them, in Arabic
        status = "crash" if isinstance(e, Crash) else "long" if isinstance(e, TooLong) else "error"
        return status, _arabic_error(e, world.level.get("commands", [])), _line_of(e.__traceback__)
    finally:
        sys.settrace(old)


def press(world: World, key: str) -> dict:
    """One key the student pressed, after their program set on_key: runs its function."""
    before = len(world.events)
    fn = world.keys.get(key)
    if fn is None:
        return {"events": [], "status": "done", "msg": "", "line": 0, "ok": world.at_flag()}
    world.lines = 0
    old = sys.gettrace()
    sys.settrace(_tracer(world, set(world.ns)))
    try:
        fn()
        status, msg, line = "done", "", 0
    except BaseException as e:
        status, msg, line = "error", _arabic_error(e, world.level.get("commands", [])), _line_of(e.__traceback__)
    finally:
        sys.settrace(old)
    return {"events": world.events[before:], "status": status, "msg": msg, "line": line,
            "ok": status == "done" and (world.r, world.c) in world.flags}


# ---------------------------------------------------------------- what a level asks for

REQ = {
    "for": ("حلقة for", lambda t, s: _has(t, ast.For)),
    "while": ("حلقة while", lambda t, s: _has(t, ast.While)),
    "if": ("جملة if", lambda t, s: _has(t, ast.If)),
    "else": ("else", lambda t, s: any(isinstance(n, ast.If) and n.orelse and not (len(n.orelse) == 1 and isinstance(n.orelse[0], ast.If))
                                     for n in ast.walk(t))),
    "elif": ("elif", lambda t, s: any(isinstance(n, ast.If) and len(n.orelse) == 1 and isinstance(n.orelse[0], ast.If)
                                     and "elif" in s for n in ast.walk(t))),
    "nested_if": ("شرط داخل شرط (if داخل if)", lambda t, s: any(isinstance(n, ast.If) and any(_has(b, ast.If) for b in n.body)
                                                              for n in ast.walk(t))),
    "nested_for": ("حلقة داخل حلقة", lambda t, s: any(isinstance(n, (ast.For, ast.While)) and any(_has(b, (ast.For, ast.While)) for b in n.body)
                                                      for n in ast.walk(t))),
    "break": ("عبارة الإيقاف break", lambda t, s: _has(t, ast.Break)),
    "def": ("دالة تكتبها بنفسك بـ def", lambda t, s: _has(t, ast.FunctionDef)),
    "def_args": ("دالة فيها معامل، مثل def go(n):", lambda t, s: any(isinstance(n, ast.FunctionDef) and n.args.args for n in ast.walk(t))),
    "return": ("عبارة الإرجاع return", lambda t, s: any(isinstance(n, ast.Return) and n.value is not None for n in ast.walk(t))),
    "list": ("قائمة بين قوسين مربعين [ ]", lambda t, s: _has(t, ast.List)),
    "tuple": ("صف بيانات بين قوسين ( , )", lambda t, s: any(isinstance(n, ast.Tuple) and isinstance(getattr(n, "ctx", None), ast.Load) for n in ast.walk(t))),
    "append": ("append() عشان تضيف للقائمة", lambda t, s: _calls_attr(t, "append")),
    "len": ("len() عشان تعرف طول القائمة", lambda t, s: _calls(t, "len")),
    "sub2": ("تغيير خانة في المتاهة، مثل maze[1][3] = 0", lambda t, s: any(
        isinstance(n, ast.Assign) and any(isinstance(x, ast.Subscript) and isinstance(x.value, ast.Subscript) for x in n.targets)
        for n in ast.walk(t))),
    "input": ("input() عشان تاخذ الرقم من المدخلات", lambda t, s: _calls(t, "input")),
    "int": ("int() عشان تحول النص لرقم", lambda t, s: _calls(t, "int")),
    "var_arg": ("متغير بين قوسين move، مثل move(steps)", lambda t, s: any(
        _is_call(n, "move") and n.args and isinstance(n.args[0], ast.Name) for n in ast.walk(t))),
    "arith": ("عملية حسابية داخل move، مثل move(steps * 2)", lambda t, s: any(
        _is_call(n, "move") and n.args and isinstance(n.args[0], ast.BinOp) for n in ast.walk(t))),
    "comment": ("تعليق يبدأ بـ #", lambda t, s: _has_comment(s)),
    "print": ("print()", lambda t, s: _calls(t, "print")),
    "import_random": ("import random", lambda t, s: _imports(t, "random")),
    "import_math": ("import math", lambda t, s: _imports(t, "math")),
    "choice": ("random.choice()", lambda t, s: _calls_attr(t, "choice")),
    "dist": ("math.dist()", lambda t, s: _calls_attr(t, "dist")),
    "where": ("where() عشان تعرف مكان الروبوت", lambda t, s: _calls(t, "where")),
    "on_key": ("on_key() لمفتاحين على الأقل", lambda t, s: sum(1 for n in ast.walk(t) if _is_call(n, "on_key")) >= 2),
    "paint": ("paint()", lambda t, s: _calls(t, "paint")),
    "bool_op": ("and أو or أو not", lambda t, s: _has(t, (ast.BoolOp, ast.Not)) or any(isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not) for n in ast.walk(t))),
}


def _has(t, kind) -> bool:
    return any(isinstance(n, kind) for n in ast.walk(t))


def _is_call(n, name) -> bool:
    return isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name


def _calls(t, name) -> bool:
    return any(_is_call(n, name) for n in ast.walk(t))


def _calls_attr(t, attr) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr for n in ast.walk(t))


def _imports(t, mod) -> bool:
    return any((isinstance(n, ast.Import) and any(a.name == mod for a in n.names)) or
               (isinstance(n, ast.ImportFrom) and n.module == mod) for n in ast.walk(t))


def _has_comment(src: str) -> bool:
    try:
        return any(tok.type == tokenize.COMMENT for tok in tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return "#" in src


def _moves_in(tree) -> int:
    return sum(1 for n in ast.walk(tree) if _is_call(n, "move"))


def _goal(world: World, level: dict, tree) -> tuple:
    """Whether the run did what the level asks: (ok, message)."""
    goal = level.get("goal", "flag")
    if level.get("own_flag"):
        g, f = world._maze_now()
        bad = _valid_grid(g)
        if bad is not True:
            return False, bad
        if not _is_cell(f) or not (0 <= f[0] < len(g) and 0 <= f[1] < len(g[0])) or g[f[0]][f[1]]:
            return False, "حط العلم flag في خانة مفتوحة، مثل flag = (3, 4)"
        if g[1][1]:
            return False, "الروبوت يبدأ من الخانة (1, 1)، فلازم تكون مفتوحة (0)"
        walls = sum(v for row in g[1:-1] for v in row[1:-1])
        if walls < level.get("min_walls", 6):
            return False, f"صعّبها شوي: حط {level.get('min_walls', 6)} جدران على الأقل داخل المتاهة"
        if world.steps < level.get("min_steps", 6):
            return False, f"خل الطريق أطول: الروبوت لازم يمشي {level.get('min_steps', 6)} خطوات على الأقل"
    if goal in ("flag", "keys") and (world.r, world.c) not in world.flags:
        return False, "الروبوت ما وصل للعلم"
    if goal == "trail":
        want = set(world.marks) | {world.start}  # the robot stands on the first cell it draws
        got = set(world.trail)
        if got != want:
            extra = len(got - want)
            return False, "الرسم ما طابق الخانات المعلّمة" + (f" (رسمت {extra} خانة زيادة)" if extra else "")
    if goal == "paint":
        want = {tuple(k): v for k, v in ((tuple(p[:2]), p[2]) for p in level.get("paint", []))}
        if world.painted != want:
            return False, "التلوين ما طابق الخانات المطلوبة"
    want_out = level.get("output")
    if want_out is not None and world.out[:len(want_out)] != list(want_out):
        return False, "اللي طبعته: " + (" / ".join(world.out) or "ولا شي") + ". والمطلوب: " + " / ".join(want_out)
    for key in level.get("require", []):
        label, test = REQ[key]
        if not test(tree, world.code):
            return False, f"بقي شي: المرحلة تبيك تستخدم {label}"
    most = level.get("max_moves")
    if most is not None and _moves_in(tree) > most:
        return False, f"كتبت move() {_moves_in(tree)} مرات. المرحلة تبيها {'مرة وحدة' if most == 1 else f'{most} مرات'} بس، وخل التكرار يسوي الباقي"
    changes = level.get("max_changes")
    if changes is not None:
        orig, _, _, _ = parse(level["mazes"][0])
        n = sum(1 for r, row in enumerate(world.grid) for c, v in enumerate(row) if orig[r][c] != v)
        if n > changes:
            return False, f"غيرت {n} خانات في المتاهة. المطلوب تفتح خانة وحدة بس"
    return True, ""


def compile_code(code: str):
    return compile(code, CODE_FILE, "exec"), ast.parse(code)


def one(level: dict, code: str, maze_rows, inputs=()) -> tuple:
    """A run in one maze: (world, the result the page gets)."""
    world = World(level, maze_rows, inputs)
    world.code = code
    first = world.scene()  # drawn before the code runs; the events then play from it
    first["grid"] = [list(r) for r in first["grid"]]
    try:
        code_obj, tree = compile_code(code)
    except SyntaxError as e:
        return world, {"scene": first, "events": [], "status": "syntax", "msg": _arabic_syntax(e), "line": e.lineno or 0,
                       "ok": False}
    ns = _namespace(world, level)
    world._shown = repr(ns.get("maze")) + repr(None)
    status, msg, line = _exec(world, code_obj, ns)
    ok = False
    if status == "done":
        ok, msg = _goal(world, level, tree)
        if level.get("goal") == "keys" and world.keys and not ok and msg == "الروبوت ما وصل للعلم":
            msg = "الحين حرك الروبوت بالأسهم في لوحة المفاتيح"
            status = "keys"
    return world, {"scene": first, "events": world.events, "status": status, "msg": msg, "line": line, "ok": ok,
                   "out": world.out}


_current = {}


def run(level: dict, code: str, inputs=()) -> dict:
    """Every maze of the level, one after the other, stopping at the first that fails."""
    runs = []
    for i, maze in enumerate(level["mazes"]):
        world, res = one(level, code, maze, inputs)
        res["maze"] = i
        runs.append(res)
        _current["world"] = world
        if not res["ok"]:
            break
    ok = all(r["ok"] for r in runs) and len(runs) == len(level["mazes"])
    msg = ""
    if not ok and len(runs) > 1:
        msg = f"نجح في المتاهة الأولى، بس في المتاهة رقم {len(runs)} ما نجح. الكود لازم يشتغل في كل المتاهات"
    return {"ok": ok, "runs": runs, "msg": msg}


def key(name: str) -> dict:
    world = _current.get("world")
    if world is None:
        return {"events": [], "status": "done", "msg": "", "line": 0, "ok": False}
    return press(world, name)
