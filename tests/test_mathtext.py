"""Math in questions: «$…$» parsed once, drawn as an Office equation in the exam, as HTML on the quiz page,
and on one line where neither can be drawn."""
import zipfile

import exam_builder
import mathtext


def test_text_and_expressions_are_split_and_a_lone_dollar_stays_text():
    assert mathtext.split("احسب $3/4$ الآن") == [("text", "احسب "), ("math", "3/4"), ("text", " الآن")]
    assert mathtext.split("السعر 5 $ فقط") == [("text", "السعر 5 $ فقط")]
    assert not mathtext.has_math("بلا معادلات") and mathtext.has_math("$x$")


def test_the_parts_of_an_expression():
    assert mathtext.parse("(x+1)/(x-1)") == [("frac", ["x", "+", "1"], ["x", "−", "1"])]
    assert mathtext.parse("x^2") == [("sup", ["x"], ["2"])]
    assert mathtext.parse("a_(n+1)") == [("sub", ["a"], ["n", "+", "1"])]
    assert mathtext.parse("√(16)") == [("root", None, ["16"])]
    assert mathtext.parse("∛8")[0][1] == "3"
    assert mathtext.parse("2*3") == ["2", "×", "3"]
    assert mathtext.parse("(2)") == [("group", ["2"])]  # brackets that only stand there are drawn
    assert mathtext.parse("1/") == [("frac", ["1"], [""])]  # half written: no error


def test_plain_and_html():
    assert mathtext.plain("حل $x^2 - 9 = 0$") == "حل x² − 9 = 0"
    assert mathtext.plain("$(x+1)/2$") == "(x+1)/2"
    out = str(mathtext.html("<b> $3/4$"))
    assert out.startswith("&lt;b&gt;") and 'class="mt-frac"' in out


def test_the_exam_carries_real_equations(tmp_path):
    exam = exam_builder.parse({"parts": [
        {"type": "mcq", "items": [{"text": "ناتج $3/4 + 1/4$:", "choices": ["$1$", "$x^2$"]}]},
        {"type": "tf", "items": [{"text": "$√(16) = 4$"}]},
        {"type": "essay", "items": [{"text": "بسّط $(x+1)/(x^2-1)$", "lines": 1}]}]})
    exam_builder.write(exam, None, tmp_path / "e.docx")
    xml = zipfile.ZipFile(tmp_path / "e.docx").read("word/document.xml").decode()
    assert xml.count("<m:oMath>") == 5 and "<m:f>" in xml and "<m:rad>" in xml and "<m:sSup>" in xml
    assert "$" not in xml  # no «$» left in the file
