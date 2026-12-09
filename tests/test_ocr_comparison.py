"""The OCR comparison shown in the UI: what Tesseract, RapidOCR and the image model each read."""

import json

from app.layout.lines import group_lines
from app.layout.ocr.rapid_engine import cross_check
from app.layout.types import DocLayout, PageLayout, Word
from app.output import ocr_comparison


def ocr_word(i, text, x0, conf=0.6, alts=()):
    w = Word(id=f"p1w{i}", page=1, text=text, x0=x0, top=100, x1=x0 + 60, bottom=120, page_width=1000,
             page_height=1400, conf=conf, source="ocr", alts=list(alts))
    w.tesseract = [(w.text, w.conf)] + list(alts)  # as ocr_image records it
    return w


def scanned(words, source="ocr") -> DocLayout:
    page = PageLayout(page=1, width=1000, height=1400, words=words, source=source)
    page.lines = group_lines(words, 1)
    return DocLayout(source_file="t.pdf", sha256="t", pages=[page])


def test_each_readers_reading_is_listed_side_by_side():
    total = ocr_word(0, "540,79", 100, alts=[("540.75", 0.28)])  # RapidOCR agrees with the other pass
    due = ocr_word(1, "144.35", 300)  # RapidOCR reads 145.35: disputed
    plain = ocr_word(2, "Total", 500)
    cross_check([total, due, plain], [(90, 95, 170, 125, "540.75", 0.99), (290, 95, 370, 125, "145.35", 0.83)])
    due.ocr_vision = "145.35"  # the image model was asked and read neither engine's text... here RapidOCR's
    doc = scanned([total, due, plain])

    c = ocr_comparison.build(doc, {"header.declared_total": ["p1w0"], "header.issuer_name": []}, "qwen/qwen3.8-27b")

    assert c["engines"] == ["tesseract", "rapidocr", "vision:qwen/qwen3.8-27b"]
    assert c["pages"] == [{"page": 1, "words": 3, "agree": 1, "disagree": 1, "unchecked": 1,
                           "settled_by_model": 0, "asked_model": 1}]
    assert c["fields"] == {"header.declared_total": ["p1w0"]}  # fields with no OCR words are left out
    words = {w["id"]: w for w in c["words"]}
    assert set(words) == {"p1w0", "p1w1"}  # the field's word and the disputed word
    # the kept reading is RapidOCR's match; Tesseract's own first reading is still shown
    assert words["p1w0"]["text"] == "540.75" and words["p1w0"]["check"] == "agree" and words["p1w0"]["by"] == "rapidocr"
    assert [t["text"] for t in words["p1w0"]["tesseract"]] == ["540,79", "540.75"]
    assert words["p1w1"] == {**words["p1w1"], "text": "144.35", "rapidocr": "145.35", "model": "145.35",
                             "check": "disagree", "by": None}
    json.dumps(c)  # serialisable as written


def test_words_the_image_model_settled_are_counted_apart():
    w = ocr_word(0, "6,632.86", 100, alts=[("6,632.88", 0.41)])
    w.text, w.ocr_check, w.ocr_check_by, w.ocr_vision = "6,632.88", "agree", "vision:qwen/qwen3.8-27b", "6,632.88"
    c = ocr_comparison.build(scanned([w]), {}, "qwen/qwen3.8-27b")
    assert c["pages"][0]["agree"] == 0 and c["pages"][0]["settled_by_model"] == 1
    assert c["words"][0]["tesseract"][0]["text"] == "6,632.86"


def test_a_text_layer_bill_has_no_comparison(tmp_path):
    w = Word(id="p1w0", page=1, text="Total", x0=0, top=0, x1=10, bottom=10, page_width=100, page_height=100)
    assert ocr_comparison.build(scanned([w], source="text_layer"), {"header.x": ["p1w0"]}) is None
    path = tmp_path / "sha" / ocr_comparison.FILE_NAME
    ocr_comparison.write(path, {"pages": []})
    assert path.is_file()
    ocr_comparison.write(path, None)  # a later reading without OCR removes the old comparison
    assert not path.exists()


# -- a PDF with a text layer, checked by the engines on request ------------------------------

def text_word(i, text, x0):
    return Word(id=f"p1t{i}", page=1, text=text, x0=x0 * 0.612, top=100 * 0.792 / 1.4, x1=(x0 + 60) * 0.612,
                bottom=120 * 0.792 / 1.4, page_width=612, page_height=792)  # same spot, in PDF points


def test_the_engines_are_compared_with_the_pdfs_own_text():
    good = ocr_word(0, "Total", 100)
    wrong = ocr_word(1, "1,403.79", 300, alts=[("1,403.19", 0.5)])
    hidden = ocr_word(2, "540.75", 500)
    cross_check([good, wrong, hidden], [(90, 95, 170, 125, "Total", 0.99), (290, 95, 370, 125, "1,403.19", 0.9)])
    ocr = scanned([good, wrong, hidden])
    layer = PageLayout(page=1, width=612, height=792, words=[
        text_word(0, "Total", 100), text_word(1, "1,403.19", 300), text_word(2, "999.00", 500)])

    c = ocr_comparison.build_text_layer_check([layer], ocr.pages, {"header.declared_total": (1, [0.29, 0.06, 0.37, 0.09])})

    assert c["mode"] == "text_layer" and c["engines"] == ["text_layer", "tesseract", "rapidocr"]
    p = c["pages"][0]
    # 'Total' and 1,403.19 (Tesseract's other pass, which RapidOCR confirmed) are the PDF's text;
    # 540.75 is not: what is printed differs from the hidden text there
    assert (p["match_text_layer"], p["differ_text_layer"], p["no_text_layer"]) == (2, 1, 0)
    words = {w["id"]: w for w in c["words"]}
    assert words["p1w2"]["text_layer"] == "999.00" and words["p1w2"]["matches_text_layer"] is False
    assert c["fields"] == {"header.declared_total": ["p1w1"]}
    assert words["p1w1"]["text_layer"] == "1,403.19" and words["p1w1"]["matches_text_layer"] is True


def test_a_text_layer_check_outlives_a_reprocess(tmp_path):
    path = tmp_path / ocr_comparison.FILE_NAME
    ocr_comparison.write(path, {"mode": "text_layer", "pages": []})
    ocr_comparison.write(path, None)  # the same file read again: still a text-layer PDF
    assert json.loads(path.read_text())["mode"] == "text_layer"


def test_separators_and_pieces_are_not_differences():
    dot = ocr_word(0, "-", 100)
    assert ocr_comparison.matches_text_layer(dot, "·") is None  # a separator, not text
    merged = ocr_word(1, "Grundpreis", 300, alts=[("/", 0.9), ("Base", 0.9)])
    assert ocr_comparison.matches_text_layer(merged, "Grundpreis / Base") is True
    assert ocr_comparison.matches_text_layer(ocr_word(2, "Grundprels", 300), "Grundpreis") is False
