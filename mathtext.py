"""Math in a question's text: what is between two «$» is an expression, written as a teacher types it on one line,
and drawn as a real equation in Word (and so in the PDF made from it) and on the page (static/js/math_text.js).

Inside an expression:
    a/b      a fraction (bar between numerator and denominator); (x+1)/(x-1): the brackets group and are not drawn
    x^2      a power; x^(n+1) for more than one character
    x_1      a subscript
    √x √(x+1)  a square root; ∛(…) a cube root
    *        written as ×
Everything else (digits, letters, + − = < > ≤ ≥ π ° …) is written as it is. A lone «$» is left as text.
"""
import re

_PAIR = re.compile(r"\$([^$\n]{1,400})\$")
ROOTS = {"√": None, "∛": "3", "∜": "4"}
_OPS = {"*": "×", "-": "−"}
_TOKEN = re.compile(r"\s+|[A-Za-z]+|\d+(?:[.,٫]\d+)?|[٠-٩]+(?:[٫.,][٠-٩]+)?|.", re.S)


def split(text: str) -> list[tuple[str, str]]:
    """The text in pieces: ("text", s) and ("math", expression)."""
    out, at = [], 0
    for m in _PAIR.finditer(text or ""):
        if not m.group(1).strip():
            continue
        if m.start() > at:
            out.append(("text", text[at:m.start()]))
        out.append(("math", m.group(1).strip()))
        at = m.end()
    if at < len(text or ""):
        out.append(("text", text[at:]))
    return out


def has_math(text: str) -> bool:
    return any(k == "math" for k, _ in split(text))


# ---------- parsing: a list of nodes; a node is a str, ("frac", a, b), ("sup", base, e), ("sub", base, e),
# ("root", index|None, body) or ("group", nodes) (brackets drawn)

def _tokens(expr: str) -> list[str]:
    return [t if not t.isspace() else " " for t in _TOKEN.findall(expr)]


class _Parser:
    def __init__(self, expr: str):
        self.t, self.i = _tokens(expr), 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def seq(self, until=None) -> list:
        nodes = []
        while self.peek() is not None and self.peek() != until:
            if self.peek() == ")" and until is None:  # an unmatched bracket: kept as text
                nodes.append(self.take())
                continue
            node = self.operand()
            if node is None:
                continue
            while self.peek() == "/":
                self.take()
                den = self.operand()
                node = ("frac", node, den if den is not None else "")
            nodes.append(node)
        return nodes

    def atom(self):
        tok = self.peek()
        if tok is None:
            return None
        if tok == "(":
            self.take()
            inner = self.seq(")")
            if self.peek() == ")":
                self.take()
            return ("group", inner)
        if tok in ROOTS:
            self.take()
            body = self.atom()
            return ("root", ROOTS[tok], _ungroup(body) if body is not None else [""])
        if tok == " ":
            self.take()
            return " "
        self.take()
        return _OPS.get(tok, tok)

    def operand(self):
        node = self.atom()
        if node is None:
            return None
        while self.peek() in ("^", "_"):
            kind = "sup" if self.take() == "^" else "sub"
            e = self.atom()
            node = (kind, node, _ungroup(e) if e is not None else [""])
        return node


def _ungroup(node) -> list:
    """Brackets around a fraction's part, a power or a root only group: they are not drawn."""
    if isinstance(node, tuple) and node[0] == "group":
        return node[1]
    return [node]


def parse(expr: str) -> list:
    return _fracs(_Parser(expr).seq())  # (a)/(b): the parts of a fraction lose their brackets


def _fracs(nodes: list) -> list:
    """Every node's parts as lists, a fraction's without the brackets that only grouped them."""
    res = []
    for n in nodes:
        if isinstance(n, tuple):
            if n[0] == "frac":
                a, b = n[1], n[2]
                n = ("frac", _fracs(a if isinstance(a, list) else _ungroup(a)), _fracs(b if isinstance(b, list) else _ungroup(b)))
            elif n[0] in ("sup", "sub"):
                n = (n[0], _fracs([n[1]]), _fracs(n[2]))
            elif n[0] == "root":
                n = ("root", n[1], _fracs(n[2]))
            elif n[0] == "group":
                n = ("group", _fracs(n[1]))
        res.append(n)
    return res


# ---------- plain text: where an equation cannot be drawn (a game card, a spoken line, a search)

_SUP = str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")
_SUB = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")


def _plain_nodes(nodes: list) -> str:
    return "".join(_plain_node(n) for n in nodes)


def _plain_node(n) -> str:
    if isinstance(n, str):
        return n
    kind = n[0]
    if kind == "group":
        return f"({_plain_nodes(n[1])})"
    if kind == "frac":
        a, b = _plain_nodes(n[1]), _plain_nodes(n[2])
        wrap = lambda s: s if re.fullmatch(r"[\w٠-٩.,٫]+", s) else f"({s})"
        return f"{wrap(a)}/{wrap(b)}"
    if kind in ("sup", "sub"):
        base, e = _plain_nodes(n[1]), _plain_nodes(n[2])
        table = _SUP if kind == "sup" else _SUB
        small = e.translate(table)
        if all(c in "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎" for c in small):
            return base + small
        return f"{base}^({e})" if kind == "sup" else f"{base}_({e})"
    if kind == "root":
        body = _plain_nodes(n[2])
        sign = {None: "√", "3": "∛", "4": "∜"}.get(n[1], "√")
        return sign + (body if len(body) == 1 else f"({body})")
    return ""


def plain(text: str) -> str:
    """The text with each expression written on one line in plain characters: «$x^2$» → «x²»."""
    return "".join(s if k == "text" else _plain_nodes(parse(s)) for k, s in split(text or ""))


# ---------- Word: Office Math (m:oMath), which Word and LibreOffice draw as an equation

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _m(tag: str, **attrs):
    from lxml import etree
    e = etree.Element(f"{{{M}}}{tag}")
    for k, v in attrs.items():
        e.set(f"{{{M}}}{k}", str(v))
    return e


def _sub(parent, tag: str, **attrs):
    e = _m(tag, **attrs)
    parent.append(e)
    return e


def _mrun(parent, text: str, font: str | None, half: int, bold: bool):
    from lxml import etree
    r = _sub(parent, "r")
    rpr = _sub(r, "rPr")
    _sub(rpr, "sty", val="b" if bold else "p")  # upright: a question's letters are not slanted variables
    wrpr = etree.SubElement(r, f"{{{W}}}rPr")
    if font:
        f = etree.SubElement(wrpr, f"{{{W}}}rFonts")
        for k in ("ascii", "hAnsi", "cs"):
            f.set(f"{{{W}}}{k}", font)
    for tag in ("sz", "szCs"):
        etree.SubElement(wrpr, f"{{{W}}}{tag}").set(f"{{{W}}}val", str(half))
    t = _sub(r, "t")
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _omml_nodes(parent, nodes: list, font, half, bold):
    buf = []

    def flush():
        if buf:
            _mrun(parent, "".join(buf), font, half, bold)
            buf.clear()
    for n in nodes:
        if isinstance(n, str):
            buf.append(n)
            continue
        flush()
        kind = n[0]
        if kind == "group":
            d = _sub(parent, "d")
            _omml_nodes(_sub(d, "e"), n[1], font, half, bold)
        elif kind == "frac":
            f = _sub(parent, "f")
            _omml_nodes(_sub(f, "num"), n[1], font, half, bold)
            _omml_nodes(_sub(f, "den"), n[2], font, half, bold)
        elif kind in ("sup", "sub"):
            s = _sub(parent, "sSup" if kind == "sup" else "sSub")
            _omml_nodes(_sub(s, "e"), n[1], font, half, bold)
            _omml_nodes(_sub(s, kind), n[2], font, half, bold)
        elif kind == "root":
            rad = _sub(parent, "rad")
            if n[1] is None:
                pr = _sub(rad, "radPr")
                _sub(pr, "degHide", val="1")
                _sub(rad, "deg")
            else:
                _omml_nodes(_sub(rad, "deg"), [n[1]], font, half, bold)
            _omml_nodes(_sub(rad, "e"), n[2], font, half, bold)
    flush()


def omml(expr: str, font: str | None = None, size: float = 13, bold: bool = False):
    """The expression as an m:oMath element, to put in a w:p beside its runs."""
    om = _m("oMath")
    _omml_nodes(om, parse(expr), font, int(round(size * 2)), bold)
    return om


# ---------- HTML: a page made on the server (the student's quiz), drawn like math_text.js draws it

def _h(s: str) -> str:
    from markupsafe import escape
    return str(escape(s))


def _html_nodes(nodes: list) -> str:
    return "".join(_html_node(n) for n in nodes)


def _html_node(n) -> str:
    if isinstance(n, str):
        return _h(n)
    kind = n[0]
    if kind == "group":
        return f"({_html_nodes(n[1])})"
    if kind == "frac":
        return f'<span class="mt-frac"><span>{_html_nodes(n[1])}</span><span>{_html_nodes(n[2])}</span></span>'
    if kind == "sup":
        return f"{_html_nodes(n[1])}<sup>{_html_nodes(n[2])}</sup>"
    if kind == "sub":
        return f"{_html_nodes(n[1])}<sub>{_html_nodes(n[2])}</sub>"
    if kind == "root":
        deg = f'<sup class="mt-deg">{_h(n[1])}</sup>' if n[1] else ""
        return f'<span class="mt-root">{deg}√<span class="mt-rad">{_html_nodes(n[2])}</span></span>'
    return ""


def html(text: str):
    """The text as safe HTML (Markup): plain parts escaped, each expression drawn."""
    from markupsafe import Markup
    return Markup("".join(_h(s) if k == "text" else f'<span class="mt" dir="ltr">{_html_nodes(parse(s))}</span>'
                          for k, s in split(text or "")))
