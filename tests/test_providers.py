"""Provider rotation, the LLM extractor and the merge, with fake providers (no network)."""

from decimal import Decimal
from pathlib import Path

import pytest

from app.adapters.base import ProviderError, SchemaInvalid
from app.adapters.router import ProviderRouter
from app.extractors.heuristic import HeuristicExtractor
from app.extractors.llm import LlmExtractor
from app.layout.build import build_layout
from app.pipeline.extract import extract_candidates, verify
from app.verify.merge import merge

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
needs_samples = pytest.mark.skipif(not SAMPLES.is_dir(), reason="samples/ not mounted")


class Fake:
    def __init__(self, name, healthy=True, behaviour=None):
        self.name, self.healthy, self.behaviour, self.calls = name, healthy, behaviour, 0

    def health(self):
        return self.healthy

    def extract_json(self, system, user, schema, timeout_s):
        self.calls += 1
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        return self.behaviour


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def call(p):
    return p.extract_json("", "", {}, 1)


def test_router_skips_unhealthy_and_falls_over_on_errors():
    clock = Clock()
    down = Fake("a", healthy=False)
    quota = Fake("b", behaviour=ProviderError("HTTP 429", 429))
    good = Fake("c", behaviour={"ok": 1})
    router = ProviderRouter([down, quota, good], cooldown_s=300, clock=clock)
    name, result, attempts = router.run(call)
    assert name == "c" and result == {"ok": 1}
    assert [a["ok"] for a in attempts] == [False, False, True]
    router.run(call)  # b is cooling down: not called again
    assert quota.calls == 1
    clock.t = 301  # after the cooldown it is tried again
    router.run(call)
    assert quota.calls == 2


def test_router_all_down_returns_none():
    router = ProviderRouter([Fake("a", behaviour=ProviderError("timeout"))])
    name, result, attempts = router.run(call)
    assert name is None and result is None and attempts[0]["error"] == "timeout"


def test_two_schema_failures_put_a_provider_in_cooldown():
    bad = Fake("a", behaviour=SchemaInvalid("not json"))
    router = ProviderRouter([bad], cooldown_s=300, clock=Clock())
    for _ in range(3):
        router.run(call)
    assert bad.calls == 2


@needs_samples
def test_model_values_are_grounded_and_merged(tmp_path):
    doc = build_layout(SAMPLES / "02_borderless_electricity_EUR.pdf", "t", "pdf", tmp_path)
    line_with = lambda s: next(ln.id for ln in doc.all_lines() if s in ln.text)  # noqa: E731
    answer = {
        "header": {"document_number": {"value": "SRA-2026-1129-7741", "line": line_with("SRA-2026")},
                   "recipient_id": {"value": "40-999999", "line": line_with("Kunden-Nr.")}},  # hallucinated
        "line_items": [],
        "amount_due": {"value": "691,10", "line": line_with("691,10")},
    }
    fake = Fake("fake", behaviour=answer)
    cand = LlmExtractor(fake).extract(doc)
    assert cand.header["document_number"].word_ids  # found where the model said
    assert cand.header["recipient_id"].word_ids == []  # not printed there: grounding will drop it

    ex = extract_candidates(doc, ProviderRouter([fake]))
    assert ex.extractors_used == ["heuristic", "llm:fake"]
    assert "header.document_number" in ex.agreements and "header.declared_total" in ex.agreements
    result, fields = verify(doc, ex, "02.pdf", Decimal("0.80"))
    assert result.header.recipient_id == "40-558201"  # the hallucination never replaced the printed id
    assert fields["header.document_number"].signals["corroboration"] == 1.0


@needs_samples
def test_model_fills_lines_the_rules_missed(tmp_path):
    doc = build_layout(SAMPLES / "05_keyvalue_gas_CAD.pdf", "t", "pdf", tmp_path)
    heuristic = HeuristicExtractor().extract(doc)
    heuristic.lines = []  # pretend the rules failed on this layout
    gas = next(ln for ln in doc.all_lines() if "84.63" in ln.text)
    answer = {"header": {}, "line_items": [{"line": gas.id, "description": "Montant / Amount (CAD)", "amount": "84.63"}],
              "amount_due": {"value": None, "line": None}}
    merged = merge(doc, heuristic, LlmExtractor(Fake("f", behaviour=answer)).extract(doc))
    assert [ln.total.value for ln in merged.candidate.lines] == ["84.63"]
    assert any(n.startswith("line_items_from_model") for n in merged.notes)


@needs_samples
def test_unavailable_providers_leave_the_heuristic_result(tmp_path):
    doc = build_layout(SAMPLES / "03_multiunit_mobile_INR.pdf", "t", "pdf", tmp_path)
    ex = extract_candidates(doc, ProviderRouter([Fake("x", healthy=False)]))
    assert ex.extractors_used == ["heuristic"] and ex.notes == ["llm_unavailable"]


@needs_samples
def test_model_disagreement_on_an_arithmetic_proven_field_is_only_a_note(tmp_path):
    doc = build_layout(SAMPLES / "03_multiunit_mobile_INR.pdf", "t", "pdf", tmp_path)
    due = next(ln.id for ln in doc.all_lines() if "882.52" in ln.text)
    loan = next(ln.id for ln in doc.all_lines() if "(50.00)" in ln.text)
    answer = {"header": {}, "amount_due": {"value": "882.52", "line": due},
              "line_items": [{"line": loan, "description": "Loyalty credit", "amount": "(50.00)"}]}  # 1 line vs 6
    ex = extract_candidates(doc, ProviderRouter([Fake("f", behaviour=answer)]))
    result, _ = verify(doc, ex, "03.pdf", Decimal("0.80"))
    assert result.needs_review is False  # the bill's own arithmetic beats a weaker model
    assert any("line_count" in n for n in result.notes)


# --- phase 5-6 review ---------------------------------------------------------------

def test_lines_are_aligned_by_description_not_position():
    from app.extractors.types import CandidateLine, Cited
    from app.verify.merge import align

    h = [CandidateLine(page=1, description=Cited(d)) for d in ("Base fee monthly", "Energy charge peak", "Meter rent")]
    m = [CandidateLine(page=1, description=Cited(d)) for d in ("Energy charge peak", "Meter rent")]  # model dropped one
    assert align(h, m) == [(1, 0), (2, 1)]


@needs_samples
def test_unreadable_values_on_both_sides_are_not_agreement(tmp_path):
    doc = build_layout(SAMPLES / "02_borderless_electricity_EUR.pdf", "t", "pdf", tmp_path)
    heuristic = HeuristicExtractor().extract(doc)
    model = HeuristicExtractor().extract(doc)
    model.extractor = "llm:fake"
    for cand in (heuristic, model):  # make the date unreadable in both (cite a word that is no date)
        w = doc.all_lines()[0].words[0]
        from app.extractors.types import Cited

        cand.header["document_date"] = Cited(w.text, [w.id])
    merged = merge(doc, heuristic, model)
    assert "header.document_date" not in merged.agreements


@needs_samples
def test_model_crash_on_bad_structure_rotates_instead_of_failing(tmp_path):
    doc = build_layout(SAMPLES / "03_multiunit_mobile_INR.pdf", "t", "pdf", tmp_path)
    bad = Fake("bad", behaviour={"header": ["not", "a", "dict"], "line_items": [], "amount_due": {}})
    ex = extract_candidates(doc, ProviderRouter([bad]))
    assert ex.extractors_used == ["heuristic"] and ex.notes == ["llm_unavailable"]
    assert "unexpected structure" in ex.providers_tried[0]["error"]


# --- the model on request (LLM_MODE=on_demand, the UI's "Check with model") ---------------------

def test_on_request_skips_an_earlier_cooldown_but_honours_retry_after():
    clock = Clock()
    flaky = Fake("groq", behaviour=ProviderError("groq HTTP 500", 500))
    router = ProviderRouter([flaky], cooldown_s=300, clock=clock)
    router.run(call)
    router.run(call)  # cooling down: not called
    assert flaky.calls == 1
    flaky.behaviour = {"ok": 1}
    name, _, _ = router.run(call, on_request=True)  # a person asked: try again now
    assert name == "groq" and flaky.calls == 2

    flaky.behaviour = ProviderError("groq HTTP 429 rate_limit_exceeded", 429, retry_after=20)
    router.run(call, on_request=True)
    assert router.retry_in_s() == 20
    name, _, attempts = router.run(call, on_request=True)  # the provider said wait 20 s: not called
    assert name is None and flaky.calls == 3 and attempts[0]["error"].startswith("unavailable")
    clock.t = 21
    assert router.retry_in_s() is None
    flaky.behaviour = {"ok": 1}
    assert router.run(call, on_request=True)[0] == "groq"


def test_health_status_reuses_a_recent_probe():
    class Counting(Fake):
        probes = 0

        def health(self):
            self.probes += 1
            return True

    p, clock = Counting("groq"), Clock()
    router = ProviderRouter([p], clock=clock)
    for _ in range(5):  # a UI polling /api/health
        assert router.status() == {"groq": True}
    assert p.probes == 1


@needs_samples
def test_rules_only_unless_the_model_is_asked(tmp_path):
    doc = build_layout(SAMPLES / "02_borderless_electricity_EUR.pdf", "t", "pdf", tmp_path)
    fake = Fake("fake", behaviour={"header": {}, "line_items": []})
    ex = extract_candidates(doc, ProviderRouter([fake]), use_model=False)
    assert fake.calls == 0 and ex.extractors_used == ["heuristic"]
    result, _ = verify(doc, ex, "02.pdf", Decimal("0.80"))
    assert result.model_check is None and "llm_unavailable" not in result.review_reasons


@needs_samples
def test_model_check_says_what_the_model_did(tmp_path):
    doc = build_layout(SAMPLES / "02_borderless_electricity_EUR.pdf", "t", "pdf", tmp_path)
    line_with = lambda s: next(ln.id for ln in doc.all_lines() if s in ln.text)  # noqa: E731
    answer = {"header": {"document_number": {"value": "SRA-2026-1129-7741", "line": line_with("SRA-2026")}},
              "line_items": [], "amount_due": {"value": "691,10", "line": line_with("691,10")}}
    ex = extract_candidates(doc, ProviderRouter([Fake("groq", behaviour=answer)]), on_request=True)
    result, _ = verify(doc, ex, "02.pdf", Decimal("0.80"))
    mc = result.model_check
    assert mc["provider"] == "groq" and mc["attempts"][0]["ok"] is True
    assert "header.document_number" in mc["agreed"] and "header.declared_total" in mc["agreed"]

    down = extract_candidates(doc, ProviderRouter([Fake("groq", healthy=False)]), on_request=True)
    result, _ = verify(doc, down, "02.pdf", Decimal("0.80"))
    assert result.model_check["provider"] is None and result.model_check["attempts"][0]["ok"] is False


def test_status_says_whether_a_provider_is_there_not_whether_it_is_cooling_down():
    clock = Clock()
    limited = Fake("groq", behaviour=ProviderError("groq HTTP 429", 429, retry_after=30))
    router = ProviderRouter([limited, Fake("ollama", healthy=False)], clock=clock)
    router.run(call)
    assert router.status() == {"groq": True, "ollama": False}  # rate-limited is still there


@needs_samples
def test_a_partial_model_answer_is_used_and_recorded(tmp_path):
    # hosted structured output is not always enforced: an answer with only the header is still
    # grounded and merged; the sections it left out are noted, never filled
    doc = build_layout(SAMPLES / "02_borderless_electricity_EUR.pdf", "t", "pdf", tmp_path)
    line_with = lambda s: next(ln.id for ln in doc.all_lines() if s in ln.text)  # noqa: E731
    only_header = {"header": {"document_number": {"value": "SRA-2026-1129-7741", "line": line_with("SRA-2026")}}}
    ex = extract_candidates(doc, ProviderRouter([Fake("groq", behaviour=only_header)]), on_request=True)
    assert ex.model == "groq" and "header.document_number" in ex.agreements
    assert any(n.startswith("model_answer_incomplete:") and "line_items" in n for n in ex.model_notes)
    result, _ = verify(doc, ex, "02.pdf", Decimal("0.80"))
    assert len(result.line_items) == 8  # the rules' lines stand
    assert "line_items" in result.model_check["notes"][0]


@needs_samples
def test_an_answer_with_no_bill_fields_is_still_a_schema_failure(tmp_path):
    doc = build_layout(SAMPLES / "02_borderless_electricity_EUR.pdf", "t", "pdf", tmp_path)
    ex = extract_candidates(doc, ProviderRouter([Fake("groq", behaviour={"answer": "I cannot"})]), on_request=True)
    assert ex.model is None and ex.providers_tried[0]["error"].startswith("schema invalid")


@needs_samples
def test_header_fields_answered_at_the_top_level_are_header_fields(tmp_path):
    # asked about one missing field, a model may answer with just that field, unnested
    doc = build_layout(SAMPLES / "02_borderless_electricity_EUR.pdf", "t", "pdf", tmp_path)
    line_with = lambda s: next(ln.id for ln in doc.all_lines() if s in ln.text)  # noqa: E731
    flat = {"document_number": {"value": "SRA-2026-1129-7741", "line": line_with("SRA-2026")}}
    fake = Fake("groq", behaviour=flat)
    ex = extract_candidates(doc, ProviderRouter([fake]), on_request=True)
    assert ex.model == "groq" and "header.document_number" in ex.agreements
    assert "line_items" in ex.model_notes[0]  # the sections it left out are noted
