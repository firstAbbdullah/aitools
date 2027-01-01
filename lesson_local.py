import random
import re
from collections import Counter

from analyzer import norm
from teaching_strategies import BY_ID

HEADING_RE = re.compile(r"^(?:ال)?(?:درس|وحدة|فصل|موضوع|محور|باب|أولا|ثانيا|ثالثا|رابعا|خامسا)\b|^(?:أولًا|ثانيًا|ثالثًا|رابعًا|خامسًا)")
PAGE_RE = re.compile(r"^\[صفحة \d+\]$")
DEF_PATTERNS = [
    re.compile(r"^(?:يُ?عرَّ?ف|تُ?عرَّ?ف|يعرف|تعرف)\s+(.{2,45}?)\s+(?:بأنه|بأنها|على أنه|على أنها)\s+(.{6,})$"),
    re.compile(r"^(.{2,45}?)\s+(?:هي|هو|هما|هم)\s+(.{6,})$"),
    re.compile(r"^(.{2,45}?)\s*[:：]\s*(.{8,})$"),
]
BAD_TERM_START = ("هذه", "هذا", "ذلك", "تلك", "التي", "الذي", "إن", "ان", "كما", "لكن", "حيث", "عندما", "إذا", "اذا",
                  "وبالتالي", "بالتالي", "لذلك", "لذا", "ولذلك", "ثم", "إذ", "اذ", "أي", "أو", "و ")
# a word that shows the «term» is the middle of a sentence («وبالتالي فإن متوسط النقاط هو …»)
MID_SENTENCE = re.compile(r"(?<![؀-ۿ])(?:فإن|فان|بأن|لأن|أن|إن|يمكنك|يمكن|تستطيع|عليك)(?![؀-ۿ])")
STOP = set(norm(w) for w in """في من على إلى الى عن مع هذا هذه ذلك تلك التي الذي الذين هو هي هم كان كانت يكون تكون كل بعض
عند بين ثم أو او أن ان إن لا ما لم لن قد كما حيث أي اي غير بعد قبل حتى إذا اذا لكن وهو وهي ومن وفي التى منها منه فيها فيه
عليها عليه لها له بها به الى أيضا ايضا جميع خلال يتم تم أكثر اكثر أقل اقل مثل نحو عدة عدد""".split())
PROCESS_WORDS = ("مراحل", "خطوات", "عمليه", "يتم", "ينتج", "يؤدي", "تحدث", "طريقه")
LETTERS_TF = {True: "صح", False: "خطأ"}
# the labels of a page's head (who made it, for whom, when): a "label: value" line with one of them is not content
META_LABELS = set(norm(w) for w in """الجهة|إعداد|اعداد|إعداد المعلم|المعلم|المعلمة|الأستاذ|الاستاذ|التاريخ|تاريخ الإصدار|تاريخ
|اليوم|المدرسة|مدرسة|الاسم|اسم الطالب|اسم الطالبة|الطالب|الطالبة|الصف|الفصل|الفصل الدراسي|الشعبة|المادة|المقرر|العام الدراسي
|الزمن|الدرجة|الدرجة الكلية|إدارة التعليم|ادارة التعليم|الإدارة|وزارة التعليم|المملكة العربية السعودية|التوقيع|رقم الجلوس
|المرحلة|الوحدة|الأسبوع|الحصة""".replace("\n", "").split("|"))
QUESTION_LINE = re.compile(r"^(?:س|سؤال|السؤال)\s*[0-9٠-٩]*\s*[:：\-/)]\s*(.{3,})$")
ANSWER_LINE = re.compile(r"^(?:ج|جواب|الجواب|الإجابة|الاجابة)\s*[0-9٠-٩]*\s*[:：\-/)]\s*(.{1,})$")
EXERCISE_HEAD = re.compile(r"^(?:أسئلة|اسئلة|تقويم|التقويم|مراجعة|اختبر نفسك|أختبر نفسي|تمارين|أنشطة|نشاط)(?:\s.{0,30})?$")
FOOTER_LINE = re.compile(r"(?:صفحة|الصفحة)\s*[0-9٠-٩]+\s*(?:من\s*[0-9٠-٩]+)?|^[0-9٠-٩]+\s*من\s*[0-9٠-٩]+|^[0-9٠-٩\s\-–]+$")
DATE_RE = re.compile(r"\b[0-9٠-٩]{1,4}[-/][0-9٠-٩]{1,2}[-/][0-9٠-٩]{1,4}\b")
QUESTION_START = tuple(norm(w) for w in ("ما", "ماذا", "لماذا", "كيف", "متى", "أين", "اين", "هل", "من", "كم", "أي", "اي", "علل", "اذكر", "عرف"))


def _shorten(text: str, words: int = 14) -> str:
    parts = text.split()
    return " ".join(parts[:words]) + ("…" if len(parts) > words else "")


def _strip_heading(line: str) -> str:
    return line.split(":", 1)[1].strip() if ":" in line and len(line.split(":", 1)[1].strip()) > 2 else line.strip(" :")


def _meta_line(line: str) -> bool:
    """A line of a page's head: every part of it is "label: value" with a label such as الجهة or إعداد."""
    parts = [x.strip() for x in re.split(r"\s*[•|▪]\s*|\s{3,}", line) if x.strip()]
    labelled = [x for x in parts if re.match(r"^[^:：]{2,25}[:：]", x)]
    # the value of such a label is a name or a date, a few words: «المادة: كل شيء له كتلة…» is a definition
    return bool(parts) and len(labelled) == len(parts) and all(
        norm(re.split(r"[:：]", x, maxsplit=1)[0].strip()) in META_LABELS and len(re.split(r"[:：]", x, maxsplit=1)[1].split()) <= 5
        for x in labelled)


def _repeated_lines(text: str) -> set[str]:
    """Lines printed at the top or the foot of two pages or more (a running head or foot: the book's title, the
    school). Only those places count: a lesson title can rightly be printed on two pages (two units can each
    have a lesson «التنسيق المتقدم»)."""
    pages, seen = re.split(r"^\[صفحة \d+\]$", text, flags=re.M), {}
    for i, page in enumerate(pages):
        lines = [x.strip() for x in page.split("\n") if 0 < len(x.strip()) <= 90]
        for line in {norm(x) for x in lines[:3] + lines[-3:]}:
            seen.setdefault(line, set()).add(i)
    return {line for line, where in seen.items() if len(where) >= 2} if len(pages) > 2 else set()


# a bullet or the noise a scan makes of one («٠ جهاز الحاسب», «» النافذة الرئيسة»)
BULLET_NOISE = re.compile(r"^(?:[•·▪◦●○■□◆◇►▶✓✔*«»٠©>]|ه(?=\s))\s*")
# a stray number a scan puts before a line of text («1 تُستخدم لإجراء …»: the table's cell beside it)
_LEAD_DIGITS = re.compile(r"^[0-9٠-٩/\\|]{1,4}\s+(?=[؀-ۿ])")


BROKEN = "⊘"
USE_CELL = re.compile(r"^(?:تُ?ستخدم|يُ?ستخدم)\s+((?:ل[؀-ۿ]|في\s).{6,})$")
# not a statement about the subject: a caption («مثال 1: …»), a line that leads into what follows («… كالتالي:»),
# or a table's cell with no subject («تُستخدم لإسناد قيم …»)
NOT_A_STATEMENT = re.compile(r"^(?:مثال|نشاط|تمرين|شكل|جدول)\s*[0-9٠-٩]*\s*[:：]|[:：]\s*$|"
                             r"^(?:تُ?ستخدم|يُ?ستخدم)\s+(?:ل|في|من)")
# a sentence the book says to the pupil about the lesson, not about the subject («الآن ستتعرف على …»)
TALK_TO_PUPIL = re.compile(r"^(?:الآن\s+)?(?:لت(?:جري|تعرف|تعلم|طبق|نفذ|كتب)|ستتعرف|ستتعلم|سنتعرف|سنتعلم|سوف تتعرف|سوف تتعلم|تعلمت|في هذا الدرس|جرب|جرّب|احسب|لاحظ|تذكر)(?![؀-ۿ])")


def _broken_line(line: str) -> bool:
    """A line a scan spoiled: a lone Arabic letter with a mark («الحساء ذْ المعاملات»), a cut word («الجمع؛ ال»)
    or a word run into digits («هذه 0م المعاملات»)."""
    return (re.search(r"(?<![؀-ۿ])[ء-غف-ي][ًٌٍَُِّْ]+(?![؀-ۿ])", line) is not None
            or re.search(r"(?<![؀-ۿ])ال(?![؀-ۿ])", line) is not None
            or re.search(r"[0-9٠-٩][؀-ۿ]|[؀-ۿ][0-9٠-٩]", line) is not None)


def _noise_line(line: str) -> bool:
    """Not prose: a table row, a line of program code or of symbols, or letters a scan made of a picture.
    Such a line would run into the sentences around it and give «definitions» of nonsense."""
    if "|" in line or line.startswith("#") or line.endswith("#"):
        return True
    if re.search(r"[A-Za-z_]\w*\s*(?:\(|=)|print|input", line):
        return True
    words = re.findall(r"[؀-ۿ]{3,}", line)
    if not words:
        return True
    signs = sum(1 for c in line if not (c.isalpha() or c.isspace() or c in "،.؛:؟!()«»\"'-"))
    if signs / max(1, len(line)) > 0.2:
        return True
    # Latin letters outside «(operator)» on an Arabic line: what a scan made of a symbol or a picture
    loose = re.findall(r"[A-Za-z]+", re.sub(r"\([A-Za-z ]+\)", "", line))
    return bool(loose) and (len(loose) > len(words) or len(words) <= 6 or not re.search(r"[.؟!]$", line))
_TOC_WORD = re.compile(r"^(?:ال)?(?:درس|وحدة|فصل)\s|الفهرس|المحتويات")
_NUM_TAIL = re.compile(r"(?:^|\s)[0-9٠-٩]{1,3}$")


def _contents_page(page: str) -> bool:
    """A page of the book's contents: short headings with page numbers, no sentences. A lesson tool given one
    would take the list of headings for the lesson's text and make nonsense of it."""
    lines = [BULLET_NOISE.sub("", x.strip()) for x in page.split("\n")
             if x.strip() and not PAGE_RE.match(x.strip()) and not _meta_line(x.strip())]
    if len(lines) < 8:
        return False
    prose = sum(1 for x in lines if len(x.split()) >= 10 or x.endswith((".", "،", "!")))
    short = sum(1 for x in lines if len(x.split()) <= 8)
    numbered = sum(1 for x in lines if _NUM_TAIL.search(x))
    titled = sum(1 for x in lines if _TOC_WORD.search(norm(x)))
    return prose / len(lines) < 0.1 and short / len(lines) >= 0.7 and (numbered / len(lines) >= 0.3 or titled >= 3)


def without_contents(text: str) -> tuple[str, int, int]:
    """The text without the pages that are the book's contents; with how many pages there were and were left out."""
    parts = re.split(r"(?m)^(?=\[صفحة \d+\]$)", text)
    pages = [p for p in parts if p.strip()]
    kept = [p for p in pages if not _contents_page(p)]
    return "".join(kept), len(pages), len(pages) - len(kept)


CONTENTS_ONLY = ("الصفحات المحددة فهرس للكتاب وليست شرح درس، فلا يُبنى منها محتوى صحيح. "
                 "حدّد صفحات الدرس نفسه (الشرح والأمثلة والأسئلة)، ولتوزيع الدروس من الفهرس استخدم أداة خطة التوزيع.")


def drop_contents(text: str, warnings: list) -> str:
    """For a lesson tool: the text without the book's contents pages. Only contents → a clear refusal; some
    contents pages → a note that they were left out."""
    from analyzer import AnalysisError
    kept, total, dropped = without_contents(text)
    if dropped and dropped == total:
        raise AnalysisError(CONTENTS_ONLY)
    if dropped:
        warnings.append(f"تم تجاوز {dropped} من صفحات الفهرس لأنها عناوين وليست شرحًا للدرس.")
    return kept


def split_lessons(text: str) -> list[dict]:
    lessons, cur = [], None
    text = without_contents(text)[0]
    repeated, question = _repeated_lines(text), None
    for raw in text.split("\n"):
        bullet = bool(BULLET_NOISE.match(raw.strip()))
        line = _LEAD_DIGITS.sub("", BULLET_NOISE.sub("", raw.strip()))
        line = re.sub(r"(?<=[؀-ۿ])»(?=\s)", "،", line)  # a scan reads the Arabic comma as «»»
        if not line or PAGE_RE.match(line):
            continue
        if _noise_line(line) or _broken_line(line):
            if cur is not None and cur["lines"]:
                # a line of prose the scan spoiled: the sentence it was part of is not whole, so it is left out
                # (BROKEN); a table or code between sentences only ends the sentence before it (¶)
                mark = BROKEN if len(re.findall(r"[؀-ۿ]{3,}", line)) >= 4 else "¶"
                if cur["lines"][-1] not in ("¶", BROKEN):
                    cur["lines"].append(mark)
                elif mark == BROKEN:
                    cur["lines"][-1] = BROKEN
            continue
        # a list under «… هي:»: its items belong to that sentence («هي: أ، ب، ج.»), not one each on its own
        if bullet and cur is not None and cur["lines"] and (cur["lines"][-1].endswith(":") or cur.get("in_list")):
            head = cur["lines"][-1].rstrip(".")
            cur["lines"][-1] = head + (" " if head.endswith(":") else "، ") + line.rstrip(".") + "."
            cur["in_list"] = True
            continue
        cur is not None and cur.pop("in_list", None)
        # not the lesson's content: the page's head and foot, and the book's own review questions (kept apart,
        # each with its answer, so none of them becomes a "definition" or a wrong choice of another question)
        if norm(line) in repeated or _meta_line(line) or (len(line) <= 60 and FOOTER_LINE.search(line)):
            continue
        q, a = QUESTION_LINE.match(line), ANSWER_LINE.match(line)
        if q:
            question = q.group(1).strip()
            continue
        if a:
            if question and cur is not None:
                cur.setdefault("qa", []).append({"question": question, "answer": a.group(1).strip().rstrip(".")})
            elif question:
                lessons.append(cur := {"title": "", "lines": [], "qa": [{"question": question, "answer": a.group(1).strip().rstrip(".")}]})
            question = None
            continue
        if question is not None:  # a question whose answer is not printed: not content either
            question = None
        if EXERCISE_HEAD.match(line) and not line.endswith("."):
            continue
        # a sub-heading ("دورة الماء في الطبيعة"): a short line with no closing mark after a finished sentence.
        # It is kept out of the sentences, or it would run into the first sentence after it
        # «الدرس الرابع:» and the lesson's name on the next line: the name is the title
        if (cur is not None and not cur["lines"] and len(line.split()) <= 8 and not re.search(r"[.!؟?؛،,]$", line)
                and re.match(r"^(?:ال)?(?:درس|وحده|فصل|وحدة)\s+\S+$", norm(cur["title"]))):
            cur["title"] = line.rstrip(":").strip()
            continue
        if (cur is not None and len(line.split()) <= 6 and not re.search(r"[.!؟?؛،,:]$", line)
                and (not cur["lines"] or cur["lines"][-1] in ("¶", BROKEN) or re.search(r"[.!؟?؛]$", cur["lines"][-1]))):
            cur["lines"].append("¶")
            continue
        is_heading = len(line) <= 70 and not line.endswith((".", "؟", "?", "!", "،")) and (
            HEADING_RE.search(line) or (line.endswith(":") and len(line.split()) <= 6))
        if is_heading:
            cur = {"title": _strip_heading(line), "lines": []}
            lessons.append(cur)
        else:
            if cur is None:
                cur = {"title": "", "lines": []}
                lessons.append(cur)
            cur["lines"].append(line)
    out = []
    for l in lessons:
        body = " ".join(l["lines"])
        sents = [s.strip(" -•–") for s in re.split(r"(?<=[.!؟?؛])\s+|\s*[•▪¶]\s*", body)]
        cells = [USE_CELL.match(s.rstrip(".؛")).group(1) for s in sents if BROKEN not in s and USE_CELL.match(s.rstrip(".؛"))]
        # a question is not a statement: it can be neither true nor false, nor the meaning of a term
        sents = [s.rstrip(".؛") for s in sents if 15 <= len(s) <= 400 and re.search(r"[؀-ۿ]{3}", s)
                 and not s.rstrip().endswith(("؟", "?")) and BROKEN not in s and not TALK_TO_PUPIL.match(s)
                 and not NOT_A_STATEMENT.search(s) and len(s.split()) >= 4]
        if sents or l.get("qa"):
            out.append({"title": l["title"], "sentences": sents, "qa": l.get("qa", []), "cells": cells})
    for i, l in enumerate(out, 1):
        if not l["title"]:
            l["title"] = _shorten(l["sentences"][0], 6) if len(out) == 1 and l["sentences"] else f"الجزء {i}"
    return out[:8]


def _definitions(sents: list[str]) -> list[tuple[str, str, str]]:
    found, seen = [], set()
    for s in sents:
        for pat in DEF_PATTERNS:
            m = pat.match(s)
            if not m:
                continue
            term, definition = m.group(1).strip(" ،,«»\"'()"), m.group(2).strip(" .،")
            term = re.sub(r"^(?:و|ف)(?=ال)", "", term)
            if (len(term.split()) > 5 or term.startswith(BAD_TERM_START) or not re.search(r"[؀-ۿ]{2}", term)
                    or MID_SENTENCE.search(term) or re.search(r"[>|<]", definition)
                    # a caption («مثال 1: …», «شكل 3: …») or a table's row is not a term
                    or re.search(r"[0-9٠-٩]", term) or re.match(r"^(?:مثال|نشاط|تمرين|شكل|جدول|صورة|الخطوة|خطوة)(?![؀-ۿ])", term)
                    or not re.match(r"^[؀-ۿ(«\"]", definition) or _noise_line(definition)
                    # a term «defined» by words that hold it again is a list, not a meaning
                    or (len(definition.split()) <= 4 and norm(term.split()[-1]) in norm(definition))
                    or norm(term) in seen or len(definition.split()) < 2
                    # a page's label ("إعداد: …"), a question, or a date is not a definition
                    or (norm(term) in META_LABELS and len(definition.split()) <= 5)
                    or DATE_RE.search(definition) or DATE_RE.search(term)
                    or definition.endswith(("؟", "?")) or norm(definition.split()[0]) in QUESTION_START):
                continue
            seen.add(norm(term))
            found.append((term, definition, s))
            break
    return found


def _keywords(sents: list[str], limit: int = 10) -> list[str]:
    words = [[w.strip("،,.؛:()«»\"'") for w in s.split()] for s in sents]
    uni, bi, second = Counter(), Counter(), Counter()
    for ws in words:
        ws = [w for w in ws if w]
        for i, w in enumerate(ws):
            n = norm(w)
            if len(n) >= 4 and n not in STOP and n.startswith("ال"):
                uni[w] += 1
                if i > 0 and norm(ws[i - 1]).startswith("ال"):
                    second[w] += 1
                if i + 1 < len(ws) and norm(ws[i + 1]).startswith("ال") and norm(ws[i + 1]) not in STOP:
                    bi[f"{w} {ws[i + 1]}"] += 1
    out = []
    for phrase, c in bi.most_common():
        if c >= 2:
            out.append(phrase)
            for w in phrase.split():
                uni[w] -= c
    min_count = 2 if len(sents) >= 5 else 1
    out += [w for w, c in uni.most_common() if c >= min_count and second[w] * 2 < uni[w] + second[w]
            and not any(w in p for p in out)]
    return out[:limit]


def _contains(sentence: str, term: str) -> bool:
    return re.search(rf"(?<![؀-ۿ]){re.escape(term)}(?![؀-ۿ])", sentence) is not None


def analyze_lessons(text: str) -> list[dict]:
    lessons = split_lessons(text)
    for l in lessons:
        l["facts"] = _facts(l)
        defs = _definitions(l["sentences"])
        terms = [d[0] for d in defs]
        for k in _keywords(l["sentences"]):
            if len(terms) >= 8:
                break
            if norm(k) not in {norm(t) for t in terms} and not any(norm(k) in norm(t) for t in terms):
                terms.append(k)
        def_map = {d[0]: d[1] for d in defs}
        key_terms = []
        for t in terms:
            if t in def_map:
                key_terms.append({"term": t, "definition": def_map[t]})
            else:
                # a sentence that says something about the term: it begins with it, or the term is followed by what
                # it is or does. A sentence that only names it («… هي: المعاملات الرياضية») explains nothing
                tail = r"\s+(?:هو|هي|هما|تستخدم|يستخدم|تُستخدم|يُستخدم|تعني|يعني|يتكون|تتكون|يحدث|تحدث|من)(?![؀-ۿ])"
                src = next((s for s in l["sentences"] if norm(s).startswith(norm(t) + " ")), "") or next(
                    (s for s in l["sentences"] if re.search(re.escape(t) + tail, s)), "")
                if src:
                    key_terms.append({"term": t, "definition": _shorten(src, 18)})
        l.update(defs=defs, terms=terms, key_terms=key_terms,
                 summary=" ".join(l["sentences"][:2])[:400] or " ".join(q["answer"] for q in l["qa"][:2])[:400],
                 is_process=any(w in norm(" ".join(l["sentences"])) for w in PROCESS_WORDS))
    return lessons


def _options(correct: str, pool: list[str], rng: random.Random, k: int = 4) -> tuple[list[str], int]:
    seen, distract = {norm(correct)}, []
    for p in rng.sample(pool, len(pool)):
        if norm(p) not in seen and norm(correct) not in norm(p) and norm(p) not in norm(correct):
            seen.add(norm(p))
            distract.append(p)
        if len(distract) == k - 1:
            break
    opts = distract + [correct]
    rng.shuffle(opts)
    return opts, opts.index(correct)


def _distinct(items: list[str]) -> list[str]:
    seen, out = set(), []
    for x in items:
        if norm(x) not in seen:
            seen.add(norm(x))
            out.append(x)
    return out


def _unique(items: list[dict], key: str) -> list[dict]:
    seen, out = set(), []
    for q in items:
        if norm(q[key]) not in seen:
            seen.add(norm(q[key]))
            out.append(q)
    return out


def _round_robin(groups: list[list]) -> list:
    out, i = [], 0
    while any(groups):
        g = groups[i % len(groups)]
        if g:
            out.append(g.pop(0))
        i += 1
    return out


# ----------------------------------------------------------------- questions that follow what a sentence says
_LIST_RE = re.compile(r"^(.{4,90}?)\s+(?:هي|هما|هم|هو|تشمل|تتضمن|تنقسم إلى|ينقسم إلى|منها)\s*[:：]?\s+(.+)$")
_USE_RE = [re.compile(r"^(?:تُ?ستخدم|يُ?ستخدم)\s+(.{3,45}?)\s+((?:ل[؀-ۿ]|في\s).{4,})$"),
           re.compile(r"^(.{3,45}?)\s+(?:تُ?ستخدم|يُ?ستخدم)\s+((?:ل[؀-ۿ]|في\s).{4,})$")]
_REASON_RE = re.compile(r"^(.{15,}?)[،,]?\s+(?:وذلك\s+)?(?:لأن|لان|بسبب|نظرًا لأن|نظرا لان)\s+(.{8,})$")
_RESULT_RE = re.compile(r"ناتج\s+([0-9٠-٩][0-9٠-٩\s+\-*/×÷().]*[0-9٠-٩)])\s+(?:هو|يساوي)\s+([0-9٠-٩.]+)"
                        r"(?:\s+وليس\s+([0-9٠-٩.]+))?")
_ORDER_RE = re.compile(r"(?:يتم|تتم|يُتم)\s+(\S+)\s+(.{3,40}?)\s+قبل\s+(.{3,40}?)(?=[،,.]|\s+و(?:هذا|ذلك)|$)")


def _items(text: str) -> list[str]:
    parts = [x.strip(" .،") for x in re.split(r"\s*[،,]\s*|\s+و(?=ال|[؀-ۿ]{3})", text)]
    return [x for x in parts if x and 1 <= len(x.split()) <= 5]


def _facts(l: dict) -> dict:
    """What the lesson's sentences say, in forms a teacher asks about: a list of things, what something is used
    for, a reason, an order, a result."""
    facts = {"lists": [], "uses": [], "reasons": [], "results": [], "orders": []}
    for s in l["sentences"]:
        m = _LIST_RE.match(s)
        if m and ":" in s:
            items = _items(m.group(2))
            if 3 <= len(items) <= 8 and not MID_SENTENCE.search(m.group(1)):
                facts["lists"].append((m.group(1).strip(), items, s))
                continue
        for pat in _USE_RE:
            m = pat.match(s)
            if m and not MID_SENTENCE.search(m.group(1)) and len(m.group(1).split()) <= 5:
                facts["uses"].append((m.group(1).strip(), m.group(2).strip(), s))
                break
        m = _REASON_RE.match(s)
        if m and len(m.group(1).split()) >= 4:
            facts["reasons"].append((m.group(1).strip(), m.group(2).strip(), s))
        m = _RESULT_RE.search(s)
        if m:
            facts["results"].append((m.group(1).strip(), m.group(2), m.group(3), s))
        m = _ORDER_RE.search(s)
        if m:
            facts["orders"].append((m.group(1), m.group(2).strip(), m.group(3).strip(), s))
    return facts


def _kin(answer: str, pool: list[str], k: int = 3) -> list[str]:
    """Wrong choices of the same kind as the right one: sharing a word with it first (the other «المعاملات …»),
    then of a like length and form (both with «ال» or both without)."""
    a, words = norm(answer), set(norm(answer).split())
    cand = [p for p in _distinct(pool) if norm(p) != a and a not in norm(p) and norm(p) not in a]
    score = lambda p: (-len(words & set(norm(p).split())), norm(p).startswith("ال") != a.startswith("ال"),
                       abs(len(p.split()) - len(answer.split())))
    return sorted(cand, key=score)[:k]


def _choice(correct: str, wrong: list[str], rng: random.Random) -> tuple[list[str], int] | None:
    if len(wrong) < 2:
        return None
    opts = wrong[:3] + [correct]
    rng.shuffle(opts)
    return opts, opts.index(correct)


def _smart_questions(l: dict, lessons: list[dict], rng: random.Random) -> tuple[list, list, list]:
    facts = l["facts"]
    mcq, tf, short = [], [], []
    terms_everywhere = [t for x in lessons for t in x["terms"]] + [i for x in lessons for _, it, _ in x["facts"]["lists"] for i in it]
    for subject, items, s in facts["lists"]:
        short.append({"question": f"اذكر {subject}.", "answer": "، ".join(items) + ".", "smart": True})
        # the odd one out must be plainly none of the list: not one of its items, nor part of one («الإسناد»)
        outsider = _kin(items[0], [t for t in terms_everywhere
                                   if not any(norm(t) in norm(i) or norm(i) in norm(t) for i in items)], 1)
        if outsider:
            shown = rng.sample(items, 3)
            got = _choice(outsider[0], shown, rng)
            if got:
                mcq.append({"question": f"أي مما يلي ليس من {subject}؟", "options": got[0], "answer_index": got[1],
                            "explanation": f"{subject}: {'، '.join(items)}.", "smart": True})
            swapped = list(items)
            swapped[rng.randrange(len(items))] = outsider[0]
            tf.append({"statement": f"{subject}: {'، '.join(swapped)}", "answer": False,
                       "explanation": f"الصحيح: {subject}: {'، '.join(items)}."})
        tf.append({"statement": f"{subject}: {'، '.join(items)}", "answer": True, "explanation": f"وردت في درس «{l['title']}»."})
    uses = [u for x in lessons for u in x["facts"]["uses"]]
    use_pool = [u[1] for u in uses] + [c for x in lessons for c in x.get("cells", [])]
    for subject, purpose, s in facts["uses"]:
        q = f"ما استخدام {subject}؟"
        short.append({"question": q, "answer": f"تُستخدم {purpose}.", "smart": True})
        got = _choice(purpose, _kin(purpose, use_pool), rng)
        if got:
            mcq.append({"question": q, "options": got[0], "answer_index": got[1], "explanation": f"{s}.", "smart": True})
        other = next((u for u in uses if norm(u[0]) != norm(subject) and norm(u[1]) != norm(purpose)), None)
        if other:
            tf.append({"statement": f"تُستخدم {subject} {other[1]}", "answer": False, "explanation": f"الصحيح: {s}."})
    for cause, reason, s in facts["reasons"]:
        short.append({"question": f"علّل: {cause}.", "answer": f"لأن {reason}.", "smart": True})
    for expr, value, wrong, s in facts["results"]:
        q = f"ما ناتج {expr}؟"
        short.append({"question": q, "answer": value, "smart": True})
        try:
            v = float(value)
            near = [wrong] if wrong else []
            near += [str(int(v + d)) if v.is_integer() else str(v + d) for d in (2, -2, 4) if v + d >= 0]
            got = _choice(value, [x for x in dict.fromkeys(near) if x != value], rng)
        except ValueError:
            got = None
        if got:
            mcq.append({"question": q, "options": got[0], "answer_index": got[1], "explanation": f"{s}.", "smart": True})
        if wrong:
            tf.append({"statement": f"ناتج {expr} هو {wrong}", "answer": False, "explanation": f"الصحيح: {s}."})
    for verb, first, then, s in facts["orders"]:
        short.append({"question": f"أيهما يتم {verb}ه أولًا: {first} أم {then}؟", "answer": f"{first}، قبل {then}.", "smart": True})
        tf.append({"statement": f"يتم {verb} {then} قبل {first}", "answer": False, "explanation": f"الصحيح: {s}."})
    return mcq, tf, short


def _questions(lessons, level, n_mcq, n_tf, n_short, rng):
    all_terms = [t for l in lessons for t in l["terms"]]
    all_defs = [d[1] for l in lessons for d in l["defs"]]
    defined = [d[0] for l in lessons for d in l["defs"]]
    # distinct by normalized form: a book that repeats one definition in every lesson must not look like a big pool
    pool_all = _distinct(defined) if len(_distinct(defined)) >= 4 else _distinct(defined + all_terms)
    mcq_g, tf_g, short_g, quiz_g = [], [], [], []
    for l in lessons:
        own = [d[0] for d in l["defs"]]
        pool = own if level == "advanced" and len(own) >= 4 else pool_all
        mcq, tf, short, quiz = _smart_questions(l, lessons, rng) + ([],)
        # the book's own review questions first, with the book's answers: they are right by construction
        short += [{"question": q["question"] if q["question"].endswith(("؟", "?")) else q["question"] + "؟",
                   "answer": q["answer"]} for q in l.get("qa", [])]
        for term, definition, src in l["defs"]:
            wrong = next((d for d in rng.sample(all_defs, len(all_defs)) if d != definition), None)
            if wrong and rng.random() < 0.5:
                tf.append({"statement": f"يُقصد بـ«{term}»: {wrong}.", "answer": False,
                           "explanation": f"الصحيح: {term} {definition}."})
            else:
                tf.append({"statement": f"يُقصد بـ«{term}»: {definition}.", "answer": True,
                           "explanation": f"وردت في درس «{l['title']}»."})
            if len(all_defs) >= 3:
                opts, idx = _options(definition, all_defs, rng)
                if len(opts) >= 3:
                    mcq.append({"question": f"ما المقصود بـ«{term}»؟", "options": opts, "answer_index": idx,
                                "explanation": f"{term}: {definition}."})
            opts, idx = _choice(term, _kin(term, pool + all_terms), rng) or _options(term, pool, rng)
            if len(opts) >= 3 and len(definition) <= 95:
                quiz.append({"question": f"أي مصطلح يدل على: {definition}؟"[:120], "options": [o[:75] for o in opts],
                             "correct": idx + 1, "time": 30 if level == "beginner" else 20})
            short.append({"question": f"عرّف «{term}».", "answer": definition})
        key = [t for t in l["terms"] if t in defined or len(t.split()) >= 2] or l["terms"]
        cloze_left = max(2, len(mcq))  # a fill-in-the-blank is the easy question: never most of them
        asked = {s for q in mcq + short for s in [q.get("explanation", "")]}
        for s in l["sentences"]:
            t = next((t for t in sorted(key, key=len, reverse=True) if _contains(s, t)), None)
            # a blank in a list item («معاملات ..........») or in a line of a table asks nothing
            if not t or len(s.split()) < 6 or len(s.split()) - len(t.split()) < 4:
                continue
            blank = s.replace(t, "..........", 1)
            kin = _kin(t, pool + all_terms)
            opts, idx = (_choice(t, kin, rng) or _options(t, pool, rng))
            if len(opts) >= 3 and cloze_left > 0 and f"{s}." not in asked:
                cloze_left -= 1
                cloze = {"question": f"أكمل الفراغ: {blank}", "options": opts, "answer_index": idx,
                         "explanation": f"العبارة الكاملة: {s}."}
                (mcq.insert(0, cloze) if level == "advanced" else mcq.append(cloze))
                if len(blank) <= 105:
                    quiz.append({"question": f"أكمل: {blank}"[:120], "options": [o[:75] for o in opts], "correct": idx + 1,
                                 "time": 30 if level != "advanced" or len(blank) > 70 else 20})
            # a false statement: the term changed for one of its own kind («الحالة الصلبة» → «الحالة السائلة»),
            # which reads as a real mistake; a term of another kind would make nonsense («توجد الانصهار …»)
            swap_ok = t in defined
            other = next((u for u in _kin(t, defined, 3) if not _contains(s, u)
                          and set(norm(u).split()) & set(norm(t).split())), None) if swap_ok else None
            is_def = any(s == d[2] for d in l["defs"])
            if other and not is_def and (level != "beginner" or rng.random() < 0.5):
                tf.append({"statement": s.replace(t, other, 1), "answer": False, "explanation": f"الصحيح: {s}."})
            else:
                tf.append({"statement": s, "answer": True, "explanation": f"وردت في درس «{l['title']}»."})
            if level != "beginner":
                short.append({"question": f"أكمل العبارة: {blank}", "answer": t})
        for t in key:
            if not any(norm(t) in norm(q["question"]) for q in short):
                sents = [s for s in l["sentences"] if _contains(s, t)][:2]
                if sents:
                    short.append({"question": f"ماذا تعرف عن «{t}»؟", "answer": ". ".join(sents) + "."})
        tf.sort(key=lambda q: q["answer"])
        tf = _round_robin([[q for q in tf if q["answer"]], [q for q in tf if not q["answer"]]])
        mcq_g.append(mcq), tf_g.append(tf), short_g.append(short), quiz_g.append(quiz)
    # repeated passages (a unit summary, a reprinted lesson) must not yield the same question twice
    return (_unique(_round_robin(mcq_g), "question")[:n_mcq], _unique(_round_robin(tf_g), "statement")[:n_tf],
            _unique(_round_robin(short_g), "question")[:n_short], _unique(_round_robin(quiz_g), "question"))


def _slides(lessons, n_slides):
    slides = [{"title": "أهداف الدرس", "bullets": [f"أن يتعرف الطالب على {l['title']}" for l in lessons][:3] +
               ([f"أن يعرّف الطالب: {'، '.join(t for t in lessons[0]['terms'][:3])}"] if lessons[0]["terms"] else []),
               "notes": "اعرض الأهداف في بداية الحصة واسأل الطلاب عمّا يعرفونه عن الموضوع."}]
    body_n = max(1, n_slides - 2)
    total = sum(len(l["sentences"]) for l in lessons)
    alloc = [max(1, round(body_n * len(l["sentences"]) / total)) for l in lessons]
    while sum(alloc) > body_n and max(alloc) > 1:
        alloc[alloc.index(max(alloc))] -= 1
    while sum(alloc) < body_n:
        i = max(range(len(lessons)), key=lambda j: len(lessons[j]["sentences"]) / alloc[j])
        if len(lessons[i]["sentences"]) <= alloc[i]:
            break
        alloc[i] += 1
    for l, k in zip(lessons, alloc):
        sents = l["sentences"]
        size = max(1, -(-len(sents) // k))
        for j in range(k):
            chunk = sents[j * size:(j + 1) * size]
            if not chunk:
                break
            title = l["title"] if j == 0 else f"{l['title']} (تابع)"
            slides.append({"title": title[:150], "bullets": [_shorten(s) for s in chunk[:5]],
                           "notes": "اشرح النقاط التالية مع أمثلة من واقع الطلاب: " + ". ".join(chunk) + "."})
    slides.append({"title": "ملخص الدرس", "bullets": [_shorten(f"{l['title']}: {l['summary']}", 16) for l in lessons][:5],
                   "notes": "راجع أهم ما ورد في الدرس، ثم اطرح سؤالًا ختاميًا للتحقق من الفهم."})
    return slides[:max(n_slides, 3)]


def _ctx(l, questions):
    terms = l["terms"] or [l["title"]]
    t = lambda i: terms[i % len(terms)]
    q = [x["question"] for x in questions] or [f"ما أهم ما تعلمته عن {l['title']}؟"]
    return {"title": l["title"], "terms": terms, "t": t, "q": q, "s": l["sentences"][0] if l["sentences"] else l["title"],
            "joined": "، ".join(terms[:4])}


PLANS = {
    "think_pair_share": lambda c: (
        f"محتوى «{c['title']}» يحتاج إلى تفكير في العلاقة بين {c['joined']}، وهذه الاستراتيجية تمنح كل طالب وقتًا للتفكير قبل النقاش.",
        [f"اطرح السؤال المفتوح: «لماذا تُعد {c['t'](0)} مهمة في موضوع {c['title']}؟»",
         "فكّر (دقيقتان): يكتب كل طالب إجابته منفردًا.",
         f"زاوج (3 دقائق): يقارن كل طالبين إجابتيهما ويضيفان مثالًا عن {c['t'](1)}.",
         f"شارك (5 دقائق): تعرض 3 ثنائيات إجاباتها، ويصحح المعلم بالرجوع إلى: «{_shorten(c['s'], 16)}».",
         f"اختم بسؤال سريع: {c['q'][0]}"],
        f"اكتب في سطرين العلاقة بين «{c['t'](0)}» و«{c['t'](1)}»."),
    "brainstorming": lambda c: (
        f"درس «{c['title']}» يرتبط بخبرات الطلاب اليومية، والعصف الذهني يستثير معرفتهم السابقة قبل الشرح.",
        [f"اكتب على السبورة: «ماذا تعرف عن {c['title']}؟»",
         "ذكّر بالقواعد: لا نقد، وكل فكرة مقبولة، والبناء على أفكار الآخرين.",
         "دوّن كل أفكار الطلاب كما هي خلال 5 دقائق.",
         f"صنّف الأفكار مع الطلاب تحت العناوين: {c['joined']}.",
         f"صحح الأفكار غير الدقيقة بالرجوع إلى: «{_shorten(c['s'], 16)}»."],
        f"اختر فكرة واحدة من السبورة واشرح كيف ترتبط بـ«{c['t'](0)}»."),
    "cooperative_learning": lambda c: (
        f"يتضمن «{c['title']}» عدة عناصر ({c['joined']}) يمكن توزيعها على مجموعات تتكامل في فهمها.",
        ["قسّم الصف إلى مجموعات من 4 طلاب، ووزّع الأدوار: قائد، كاتب، متحدث، مراقب وقت."] +
        [f"بطاقة المجموعة {i + 1}: اشرحوا «{c['t'](i)}» مع مثال." for i in range(min(3, len(c["terms"])))] +
        ["يعرض متحدث كل مجموعة نتيجتها خلال دقيقتين.", f"تقييم جماعي بسؤال: {c['q'][0]}"],
        f"تكتب كل مجموعة سؤالًا واحدًا عن «{c['t'](0)}» وتجيب عنه مجموعة أخرى."),
    "numbered_heads": lambda c: (
        f"تساعد هذه الاستراتيجية على مراجعة مفاهيم «{c['title']}» والتأكد من مشاركة كل طالب.",
        ["قسّم الطلاب إلى مجموعات رباعية وأعطِ كل طالب رقمًا من 1 إلى 4."] +
        [f"السؤال {i + 1}: {q}" for i, q in enumerate(c["q"][:3])] +
        ["بعد كل سؤال: دقيقة تشاور، ثم نادِ رقمًا عشوائيًا ليجيب صاحبه من كل مجموعة.",
         "احتسب النقاط وصحح الإجابات الخاطئة فورًا."],
        c["q"][-1] if len(c["q"]) > 1 else f"عرّف «{c['t'](0)}» بأسلوبك."),
    "mind_maps": lambda c: (
        f"يحتوي «{c['title']}» على مصطلحات مترابطة ({c['joined']})، والخريطة الذهنية تنظمها بصريًا وتسهل تذكرها.",
        [f"اكتب «{c['title']}» في مركز الخريطة.",
         f"أضف الفروع الرئيسة: {c['joined']}.",
         "يكتب الطلاب على كل فرع تعريفًا مختصرًا ومثالًا بلون مختلف.",
         f"اطلب ربط «{c['t'](0)}» بـ«{c['t'](1)}» بسهم مع كتابة نوع العلاقة.",
         "تُعرض خرائط المجموعات ويستكمل الطلاب الفروع الناقصة."],
        f"ارسم خريطة مصغرة لـ«{c['t'](0)}» بثلاثة فروع."),
    "role_play": lambda c: (
        f"يمكن تحويل مفاهيم «{c['title']}» إلى موقف واقعي يطبق فيه الطلاب ما تعلموه.",
        [f"صف الموقف: طالب يشرح لزميله الجديد معنى «{c['t'](0)}» وأهميته.",
         "وزّع الأدوار: الشارح، السائل، ومراقبان يدونان الملاحظات.",
         f"يطرح السائل: {c['q'][0]}",
         "يؤدي الطلاب الموقف خلال 5 دقائق.",
         f"نقاش ختامي: هل استخدم الشارح المصطلحات بدقة ({c['joined']})؟"],
        f"اكتب حوارًا قصيرًا من سطرين يوضح «{c['t'](1)}»."),
    "guided_inquiry": lambda c: (
        f"يصف «{c['title']}» عملية أو ظاهرة يمكن للطلاب اكتشاف خطواتها بأنفسهم بدل تلقينها.",
        [f"اطرح السؤال الاستقصائي: «كيف تحدث {c['t'](0)}؟ وما الذي يؤثر فيها؟»",
         f"قدّم للمجموعات النص التالي مصدرًا: «{_shorten(c['s'], 20)}»",
         "تكتب كل مجموعة فرضية وتجمع الأدلة من نص الدرس.",
         f"ناقش الفرضيات وربطها بالمصطلحات: {c['joined']}.",
         f"لخّص الاستنتاج الصحيح ثم اسأل: {c['q'][0]}"],
        f"ماذا يحدث لو غاب «{c['t'](1)}»؟ علّل إجابتك."),
    "fan_cards": lambda c: (
        f"مناسبة لمراجعة «{c['title']}» بأسئلة مباشرة مع تبادل الأدوار بين الطلاب.",
        ["جهّز لكل مجموعة رباعية بطاقات تحتوي الأسئلة التالية:"] +
        [f"بطاقة: {q}" for q in c["q"][:4]] +
        ["الطالب 1 يعرض البطاقات، الطالب 2 يقرأ، الطالب 3 يجيب، الطالب 4 يصحح، ثم تتبدل الأدوار."],
        f"أجب كتابيًا: {c['q'][-1]}"),
    "jigsaw": lambda c: (
        f"محتوى «{c['title']}» طويل ويمكن تقسيمه إلى أجزاء يتخصص كل طالب في أحدها ويعلّمه لزملائه.",
        [f"قسّم الدرس إلى أجزاء: {c['joined']}.",
         "يجتمع أصحاب الجزء نفسه في مجموعات خبراء لمدة 8 دقائق لتلخيصه.",
         "يعود كل خبير إلى مجموعته الأم ويشرح جزءه في دقيقتين.",
         f"اختبار قصير يغطي كل الأجزاء، مثل: {c['q'][0]}"],
        "اكتب أهم معلومة تعلمتها من زميلك الخبير."),
    "kwl": lambda c: (
        f"يربط هذا الجدول معرفة الطلاب السابقة عن «{c['title']}» بما سيتعلمونه ويتابع تقدمهم.",
        [f"يكتب الطلاب في عمود «ماذا أعرف» ما يعرفونه عن {c['title']}.",
         f"يكتبون في عمود «ماذا أريد» أسئلة، ووجّههم نحو: {c['joined']}.",
         "اشرح الدرس مع الإشارة إلى أسئلة الطلاب كلما أجبت عن إحداها.",
         f"في النهاية يكملون «ماذا تعلمت» ويتحققون من إجابة: {c['q'][0]}"],
        "اكتب سؤالًا من عمود «ماذا أريد» لم تتم الإجابة عنه بعد."),
    "exit_ticket_gallery": lambda c: (
        f"يتيح التجوال مراجعة جوانب «{c['title']}» المختلفة بنشاط حركي جماعي.",
        ["علّق 4 أوراق في أرجاء الصف تحمل المهام التالية:"] +
        [f"محطة {i + 1}: {q}" for i, q in enumerate(c["q"][:4])] +
        ["تبدأ كل مجموعة عند محطة، وتنتقل كل 3 دقائق وتضيف على إجابات من سبقها.", "راجع إجابات كل محطة مع الصف."],
        f"عرّف «{c['t'](0)}» في جملة واحدة."),
}


def _choose(l, level, used: Counter) -> list[str]:
    if level == "advanced":
        primary = ["guided_inquiry", "think_pair_share"] if l["is_process"] else ["think_pair_share", "jigsaw"]
    elif len(l["terms"]) >= 4:
        primary = ["mind_maps", "cooperative_learning"]
    elif l["is_process"]:
        primary = ["think_pair_share", "guided_inquiry"]
    else:
        primary = ["brainstorming", "kwl"]
    secondary = ["fan_cards", "numbered_heads"] if level == "beginner" else (
        ["jigsaw", "numbered_heads"] if len(l["sentences"]) > 12 else ["numbered_heads", "exit_ticket_gallery"])
    pick = lambda opts: min(opts, key=lambda o: used[o])
    a = pick(primary)
    b = pick([o for o in secondary if o != a])
    used.update([a, b])
    return [a, b]


def _strategies(lessons, level, mcq, short):
    used, plans = Counter(), []
    for l in lessons:
        qs = [q for q in mcq + short if any(norm(t) in norm(q["question"] + str(q.get("answer", ""))) for t in l["terms"])][:5]
        ctx = _ctx(l, qs)
        for sid in _choose(l, level, used)[: 2 if len(lessons) <= 3 else 1]:
            reason, steps, closing = PLANS[sid](ctx)
            ref = BY_ID[sid]
            plans.append({"lesson_title": l["title"], "strategy_id": sid, "reason": reason, "duration": ref["duration"],
                          "tools": list(ref["tools"]), "steps": steps, "closing_task": closing})
    return plans


QUIZ_Q, QUIZ_OPT = 120, 75   # Kahoot / Quizizz / Wordwall limits


def _clip(text: str, limit: int) -> str:
    """Cut at a word boundary with an ellipsis."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rsplit(" ", 1)[0]
    return (cut if len(cut) >= limit // 2 else text[:limit - 1]).rstrip(" ،,.") + "…"


def _window(question: str, limit: int) -> str:
    """A long fill-in-the-blank question cut down around its blank, so it still makes sense when shortened."""
    question = re.sub(r"\s+", " ", question).strip()
    if len(question) <= limit:
        return question
    i = question.find("..........")
    if i < 0:
        return _clip(question, limit)
    prefix = "أكمل: "
    body = question.split(":", 1)[1].strip() if question.startswith("أكمل") and ":" in question else question
    i = body.find("..........")
    room = limit - len(prefix) - 2
    start = max(0, i - room // 2)
    end = min(len(body), start + room)
    start = max(0, end - room)
    part = body[start:end]
    if start > 0:
        part = "…" + part.split(" ", 1)[-1] if " " in part[:20] else "…" + part
    if end < len(body):
        part = part.rsplit(" ", 1)[0] + "…" if " " in part[-20:] else part + "…"
    return (prefix + part)[:limit]


def _quiz_from_mcq(q: dict, level: str) -> dict | None:
    """A multiple-choice question in quiz form (question ≤ 120 and options ≤ 75 characters, still distinct)."""
    question = _window(q["question"].replace("أكمل الفراغ:", "أكمل:", 1), QUIZ_Q)
    if "أكمل" in q["question"] and ".........." not in question:  # the blank must survive the cut
        return None
    opts = [_clip(o, QUIZ_OPT) for o in q["options"]]
    if len({norm(o) for o in opts}) != len(opts) or len(opts) < 2:
        return None
    return {"question": question, "options": opts, "correct": q["answer_index"] + 1,
            "time": 30 if level == "beginner" or len(question) > 70 else 20}


def generate(text: str, level: str, n_questions: int, n_slides: int, seed: int = 7) -> dict:
    rng = random.Random(seed)
    lessons = analyze_lessons(text)
    if not lessons:
        return {}
    n_mcq, n_tf = max(2, round(n_questions * 0.5)), max(1, round(n_questions * 0.25))
    mcq, tf, short, quiz = _questions(lessons, level, n_mcq, n_tf, max(1, n_questions - n_mcq - n_tf), rng)
    want = min(n_questions, 30)
    if len(quiz) < want:  # long textbook sentences make few short quiz items: fit the MCQ questions to quiz limits
        have = {norm(q["question"]) for q in quiz}
        for q in mcq:
            if len(quiz) >= want:
                break
            item = _quiz_from_mcq(q, level)
            if item and norm(item["question"]) not in have:
                have.add(norm(item["question"]))
                quiz.append(item)
    if len(quiz) < want:  # still short (few distinct terms): true/false items are valid two-choice quiz questions
        have = {norm(q["question"]) for q in quiz}
        for q in tf:
            question = f"صح أم خطأ: {q['statement']}"
            if len(quiz) >= want:
                break
            if len(question) <= QUIZ_Q and norm(question) not in have:  # never cut a statement: that could flip its truth
                have.add(norm(question))
                quiz.append({"question": question, "options": ["صح", "خطأ"], "correct": 1 if q["answer"] else 2,
                             "time": 20 if len(question) <= 70 else 30})
    return {
        "lessons": [{"title": l["title"], "summary": l["summary"], "key_terms": l["key_terms"]} for l in lessons],
        "mcq": mcq, "true_false": tf, "short_answer": short,
        "slides": _slides(lessons, n_slides),
        "quiz": quiz[:min(n_questions, 30)],
        "strategies": _strategies(lessons, level, mcq, short),
    }
