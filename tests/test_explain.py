"""The model's plain-language explanation of review reasons (fake providers, no network)."""

from app.adapters.base import ProviderError
from app.adapters.router import ProviderRouter
from app.verify.explain import cached, explain, facts

RESULT = {
    "document": "05_keyvalue_gas_CAD",
    "header": {"issuer_name": "Gaz Nordique", "declared_total": "187.81", "base_unit": "CAD"},
    "is_arithmetic_valid": False,
    "review_reasons": ["total_mismatch: computed 163.81 vs printed 187.81"],
    "reconciliation": {"expected_total": "163.81", "diff": "-24.00", "checks": [
        {"name": "lines_plus_taxes", "passed": True, "expected": "1", "actual": "1", "diff": "0", "note": None},
        {"name": "amount_due", "passed": False, "expected": "163.81", "actual": "187.81", "diff": "-24.00", "note": None},
    ]},
    "line_items": [{}, {}],
}
FIELDS = [{"key": "header.issuer_name", "value": "Gaz Nordique", "confidence": "0.95", "signals": {}},
          {"key": "header.recipient_name", "value": "M. Roy", "confidence": "0.64", "signals": {"source": 0.8}}]


class Fake:
    def __init__(self, answer):
        self.name, self.answer, self.prompts = "groq", answer, []

    def health(self):
        return True

    def extract_json(self, system, user, schema, timeout_s):
        self.prompts.append(user)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_facts_are_only_what_the_service_established():
    f = facts(RESULT, FIELDS)
    assert f["review_reasons"] == RESULT["review_reasons"] and f["difference"] == "-24.00"
    assert [c["name"] for c in f["failed_checks"]] == ["amount_due"]  # passing checks are left out
    assert [x["field"] for x in f["flagged_fields"]] == ["header.recipient_name"]  # only < 0.80


def test_explanation_is_cached_until_the_facts_change(tmp_path):
    f = facts(RESULT, FIELDS)
    p = Fake({"markdown": "**The bill does not add up** by 24.00.\n\n### What to check\n- the amount due"})
    out, attempts = explain(ProviderRouter([p]), f, tmp_path, "abc")
    assert out["provider"] == "groq" and out["markdown"].startswith("**The bill")
    assert attempts[0]["ok"] and "total_mismatch" in p.prompts[0]
    assert cached(tmp_path, "abc", f)["markdown"] == out["markdown"]
    changed = dict(f, review_reasons=[])  # reprocessed: different facts, the old text is stale
    assert cached(tmp_path, "abc", changed) is None


def test_no_answer_or_an_empty_answer_is_not_cached(tmp_path):
    f = facts(RESULT, FIELDS)
    out, attempts = explain(ProviderRouter([Fake(ProviderError("groq HTTP 429", 429, retry_after=5))]), f, tmp_path, "abc")
    assert out is None and not attempts[0]["ok"]
    out, _ = explain(ProviderRouter([Fake({"markdown": "  "})]), f, tmp_path, "abc")
    assert out is None and cached(tmp_path, "abc", f) is None
