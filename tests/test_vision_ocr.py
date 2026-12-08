"""An image-reading model as a third reader of disputed OCR words: it can only side with one
of the two OCR engines, never put its own reading on the bill. No network, no real key."""

from decimal import Decimal

import pytest
from PIL import Image

import app.adapters.openai_compat as oc
from app.adapters.base import ProviderError
from app.adapters.router import ProviderRouter, build_vision_provider
from app.config import Settings
from app.layout.lines import group_lines
from app.layout.ocr.vision import prompt_for, resolve_disputes, side_with_engine
from app.layout.types import DocLayout, PageLayout, Word
from app.pipeline.extract import extract_candidates, verify
from tests.test_openai_compat import GROQ, KEY, chat, endpoint  # noqa: F401 - fixture

W, H = 1000.0, 1400.0


def ocr_word(i, text, x0, top, check="agree", alts=(), other=(), conf=0.9):
    return Word(id=f"p1w{i}", page=1, text=text, x0=x0, top=top, x1=x0 + 12 * len(text), bottom=top + 20,
                page_width=W, page_height=H, conf=conf, source="ocr", alts=list(alts),
                ocr_check=check, ocr_other=list(other))


def scan(tmp_path, words) -> DocLayout:
    img = tmp_path / "page-1.png"
    Image.new("L", (int(W), int(H)), 255).save(img)
    page = PageLayout(page=1, width=W, height=H, words=words, source="ocr", image_path=img,
                      image_width_px=int(W), image_height_px=int(H))
    page.lines = group_lines(words, 1)
    return DocLayout(source_file="t.pdf", sha256="t", pages=[page])


def bill(tmp_path) -> DocLayout:
    # 'Amount due' whose figure the engines read differently: Tesseract 6,632.86 (or 6,632.88
    # on its other pass), RapidOCR '6,632.88'
    return scan(tmp_path, [
        ocr_word(0, "Amount", 100, 600), ocr_word(1, "due", 200, 600), ocr_word(2, "INR", 260, 600),
        ocr_word(3, "6,632.86", 320, 600, check="disagree", alts=[("6,632.88", 0.41)],
                 other=["Amount due INR 6,632.88"], conf=0.55),
    ])


class Vision:
    """Stands in for the image-reading model; records what it was shown."""
    name, model = "groq-vision", "qwen/qwen3.8-27b"

    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def health(self):
        return True

    def extract_json_with_images(self, system, user, images, schema, timeout_s):
        self.calls.append({"system": system, "user": user, "images": images})
        if self.error:
            raise self.error
        return self.answer(user) if callable(self.answer) else self.answer


class TextModel:
    name = "groq"

    def health(self):
        return True

    def extract_json(self, system, user, schema, timeout_s):
        return {"header": {}, "line_items": [], "amount_due": {"value": None, "line": None}}


def reads(**texts):
    return {"words": [{"id": k, "text": v} for k, v in texts.items()]}


# -- siding with an engine ------------------------------------------------------------------

def test_a_reading_one_engine_shares_settles_the_word():
    w = ocr_word(3, "6,632.86", 320, 600, check="disagree", alts=[("6,632.88", 0.41)], other=["6,632.88"])
    assert side_with_engine(w, "6,632.88") == "6,632.88"  # Tesseract's other pass, and RapidOCR
    assert side_with_engine(w, "6,632.86") == "6,632.86"  # Tesseract's first pass


def test_a_reading_neither_engine_produced_is_not_used():
    w = ocr_word(3, "6,632.86", 320, 600, check="disagree", alts=[("6,632.88", 0.41)], other=["6,632.88"])
    assert side_with_engine(w, "6,632.89") is None
    assert side_with_engine(w, "6,632.88 INR") is None  # one word box, one word
    assert side_with_engine(w, "") is None


def test_a_rapidocr_reading_is_taken_only_at_the_same_spot():
    # RapidOCR's line holds the word's figure and its neighbour's: the model naming the
    # neighbour (a different shape from what Tesseract saw in this box) is not taken
    w = ocr_word(5, "12.0O", 320, 600, check="disagree", other=["Subtotal 120.00 Tax 12.00"])
    assert side_with_engine(w, "12.00") == "12.00"
    assert side_with_engine(w, "Subtotal") is None


def test_the_model_is_not_shown_the_engines_readings(tmp_path):
    doc = bill(tmp_path)
    text = prompt_for(doc.pages[0], [w for w in doc.pages[0].words if w.ocr_check == "disagree"])
    assert "[[p1w3]]" in text and "6,632" not in text
    assert "Amount due INR [[p1w3]]" in text


# -- on a bill ------------------------------------------------------------------------------

def test_settled_words_become_agreed_and_are_flagged(tmp_path):
    doc = bill(tmp_path)
    v = Vision(reads(p1w3="6,632.88"))
    out = resolve_disputes(doc, v, 30)
    w = doc.pages[0].words[3]
    assert (out.asked, out.sided) == (1, 1)
    assert w.text == "6,632.88" and w.ocr_check == "agree" and w.ocr_check_by == "vision:qwen/qwen3.8-27b"
    assert w.conf == 0.41  # the confidence of the reading kept: a person still confirms it
    assert v.calls[0]["images"][0].startswith("data:image/jpeg;base64,")
    assert "ocr_disputes_settled_by_model_1_of_1" in doc.pages[0].quality_flags


def test_an_own_reading_or_null_leaves_the_word_disputed(tmp_path):
    for answer in ("6,632.89", None):
        doc = bill(tmp_path)
        out = resolve_disputes(doc, Vision(reads(p1w3=answer)), 30)
        w = doc.pages[0].words[3]
        assert out.sided == 0 and w.ocr_check == "disagree" and w.text == "6,632.86"


def test_the_amount_due_is_refused_without_and_read_with_the_third_reader(tmp_path):
    router = ProviderRouter([TextModel()])
    doc = bill(tmp_path)
    ex = extract_candidates(doc, router, on_request=True, vision=Vision(reads()))  # the model reads nothing
    before, _ = verify(doc, ex, "t.pdf", Decimal("0.80"))
    assert any(r.startswith("ocr_engines_disagree:") for r in before.review_reasons)

    doc = bill(tmp_path)
    ex = extract_candidates(doc, router, on_request=True, vision=Vision(reads(p1w3="6,632.88")))
    after, fields = verify(doc, ex, "t.pdf", Decimal("0.80"))
    assert not any(r.startswith("ocr_engines_disagree:") for r in after.review_reasons)
    due = fields["header.declared_total"]
    assert due.value_text == "6632.88" and due.signals["ocr_engines"] == 1.0
    assert due.confidence < Decimal("0.80")  # read now, but still for a person to confirm
    assert after.model_check["ocr_words"] == {"asked": 1, "settled": 1, "no_match": 0, "unread": 0}


def test_a_failing_image_model_never_fails_the_bill(tmp_path):
    doc = bill(tmp_path)
    ex = extract_candidates(doc, ProviderRouter([TextModel()]), on_request=True,
                            vision=Vision(error=ProviderError("groq-vision HTTP 429", 429)))
    assert ex.model == "groq"
    assert ex.providers_tried[0] == {"name": "groq-vision", "ok": False, "error": "groq-vision HTTP 429",
                                     "ms": ex.providers_tried[0]["ms"]}
    assert doc.pages[0].words[3].ocr_check == "disagree"


def test_the_rules_alone_never_call_the_image_model(tmp_path):
    v = Vision(reads(p1w3="6,632.88"))
    extract_candidates(bill(tmp_path), ProviderRouter([TextModel()]), use_model=False, vision=v)
    assert v.calls == []


# -- configuration and the request ----------------------------------------------------------

def test_the_image_model_is_optional_configuration():
    # Pass every setting the check depends on: a developer's .env must not decide the result.
    assert build_vision_provider(Settings(llm_providers="", openai_compat_vision_model="")) is None
    assert build_vision_provider(Settings(llm_providers="openai_compat", openai_compat_base_url=GROQ,
                                          openai_compat_model="openai/gpt-oss-120b",
                                          openai_compat_vision_model="")) is None
    p = build_vision_provider(Settings(llm_providers="openai_compat,ollama", openai_compat_base_url=GROQ,
                                       openai_compat_model="openai/gpt-oss-120b", openai_compat_api_key=KEY,
                                       openai_compat_label="groq", openai_compat_vision_model="qwen/qwen3.8-27b"))
    assert p.name == "groq-vision" and p.model == "qwen/qwen3.8-27b" and p.reasoning_effort == ""


def test_the_page_image_is_sent_as_an_image_part(endpoint):  # noqa: F811
    ep = endpoint(chat({"words": []}))
    p = oc.OpenAICompatProvider(GROQ, "qwen/qwen3.8-27b", KEY, label="groq-vision")
    assert p.extract_json_with_images("sys", "marked words", ["data:image/jpeg;base64,AAAA"],
                                      {"type": "object"}, 10) == {"words": []}
    content = ep.posts[0]["body"]["messages"][1]["content"]
    assert content[0] == {"type": "text", "text": "marked words"}
    assert content[1] == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}
    assert KEY not in str(ep.posts[0]["body"])
