"""The portfolio's designs: each one builds the whole file, an unknown one falls back to the first, and the
black-and-white one takes no colour."""
import pymupdf

import portfolio
import portfolio_designs
import portfolio_evidence as ev
import portfolio_exporters as pe


def _build(design, owner):
    state = portfolio.demo(owner)
    state["design"] = design
    state.setdefault("cover", {}).update({"name": "أ. سالم", "school": "متوسطة النور", "year": "1448هـ"})
    return pe.build(state, None, {"full_name": "أ. سالم"}, [], ["pdf"], owner)[0]["content"]


def test_every_design_builds_the_same_pages():
    owner = ev.Owner("g", "designs-test-0001")
    pages = {}
    for d in portfolio_designs.DESIGNS:
        with pymupdf.open(stream=_build(d, owner), filetype="pdf") as doc:
            pages[d] = doc.page_count
            import unicodedata
            assert "ملف الإنجاز" in unicodedata.normalize("NFKC", doc[0].get_text())  # the cover
    assert len(set(pages.values())) == 1  # the same content flows on the same pages


def test_unknown_design_and_print_colours():
    assert portfolio_designs.pick("nope") == "waves" and portfolio_designs.pick("kids") == "kids"
    assert portfolio_designs.palette_for("print", pe.DESIGN, True) is portfolio_designs.PRINT
    assert portfolio_designs.palette_for("kids", pe.DESIGN, False) is portfolio_designs.KIDS
    assert portfolio_designs.palette_for("kids", pe.DESIGN, True) is pe.DESIGN  # a chosen colour wins
