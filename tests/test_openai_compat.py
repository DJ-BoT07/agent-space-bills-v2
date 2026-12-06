"""The OpenAI-compatible adapter against a mocked HTTP endpoint (Groq-shaped replies), and
the router's fall-over from it to a local provider. No network, no real key."""

import json
import logging

import httpx
import pytest

import app.adapters.openai_compat as oc
from app.adapters.base import ProviderError, SchemaInvalid
from app.adapters.openai_compat import OpenAICompatProvider
from app.adapters.router import ProviderRouter, build_provider
from app.config import Settings

GROQ = "https://api.groq.com/openai/v1"
KEY = "gsk_test_not_a_real_key_0123456789"


class Endpoint:
    """Records requests; replies from a queue of (status, json body, headers)."""

    def __init__(self, *replies, models_status=200, models=()):
        self.replies = list(replies)
        self.models_status = models_status
        self.models = models
        self.posts: list[dict] = []
        self.gets: list[dict] = []

    def get(self, url, headers=None, timeout=None):
        self.gets.append({"url": url, "headers": headers})
        data = [{"id": m, "object": "model"} for m in self.models]
        return httpx.Response(self.models_status, json={"data": data}, request=httpx.Request("GET", url))

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append({"url": url, "body": json, "headers": headers, "timeout": timeout})
        status, body, hdrs = self.replies.pop(0)
        if isinstance(status, Exception):
            raise status
        return httpx.Response(status, json=body, headers=hdrs or {}, request=httpx.Request("POST", url))


def chat(content) -> tuple[int, dict, dict]:
    return 200, {"choices": [{"message": {"content": json.dumps(content)}}]}, {}


@pytest.fixture
def endpoint(monkeypatch):
    def install(*replies, models_status=200, models=()):
        ep = Endpoint(*replies, models_status=models_status, models=models)
        monkeypatch.setattr(oc.httpx, "get", ep.get)
        monkeypatch.setattr(oc.httpx, "post", ep.post)
        return ep
    return install


def groq(**kw) -> OpenAICompatProvider:
    return OpenAICompatProvider(GROQ, "llama-3.3-70b-versatile", KEY, label="groq", **kw)


def test_groq_is_configuration_of_the_openai_compatible_adapter():
    s = Settings(llm_providers="openai_compat,ollama", openai_compat_base_url=GROQ,
                 openai_compat_model="llama-3.3-70b-versatile", openai_compat_api_key=KEY,
                 openai_compat_label="groq", openai_compat_timeout_s=30)
    p = build_provider("openai_compat", s)
    assert isinstance(p, OpenAICompatProvider) and p.name == "groq" and p.timeout_s == 30
    assert [x.name for x in ProviderRouter.from_settings(s).providers] == ["groq", "ollama"]


def test_structured_output_then_json_mode_fallback_is_remembered(endpoint):
    ep = endpoint((400, {"error": {"code": "invalid_request_error"}}, {}), chat({"line_items": []}),
                  chat({"line_items": [1]}))
    p = groq()
    assert p.extract_json("Answer with JSON.", "bill", {"type": "object"}, 10) == {"line_items": []}
    assert [x["body"]["response_format"]["type"] for x in ep.posts] == ["json_schema", "json_object"]
    assert ep.posts[0]["headers"] == {"Authorization": f"Bearer {KEY}"}
    p.extract_json("Answer with JSON.", "bill", {"type": "object"}, 10)
    assert ep.posts[-1]["body"]["response_format"]["type"] == "json_object"  # json_schema not retried


def test_per_provider_timeout_overrides_the_global_one(endpoint):
    ep = endpoint(chat({"line_items": []}))
    groq(timeout_s=20).extract_json("", "", {}, 300)
    assert ep.posts[0]["timeout"] == 20


def test_rate_limit_carries_retry_after_and_router_uses_it(endpoint):
    endpoint((429, {"error": {"code": "rate_limit_exceeded"}}, {"retry-after": "7"}))
    p = groq()
    with pytest.raises(ProviderError) as e:
        p.extract_json("", "", {}, 10)
    assert e.value.status == 429 and e.value.retry_after == 7.0


def test_invalid_json_from_the_model_is_a_schema_failure(endpoint):
    # strict schema fails, then JSON mode with the schema in the prompt fails too
    ep = endpoint((400, {"error": {"code": "json_validate_failed"}}, {}),
                  (400, {"error": {"code": "json_validate_failed"}}, {}))
    with pytest.raises(SchemaInvalid):
        groq().extract_json("", "", {}, 10)
    assert [x["body"]["response_format"]["type"] for x in ep.posts] == ["json_schema", "json_object"]
    endpoint((200, {"choices": [{"message": {"content": "not json"}}]}, {}))
    with pytest.raises(SchemaInvalid):
        groq().extract_json("", "", {}, 10)


def test_request_too_large_is_document_only(endpoint):
    endpoint((413, {"error": {"code": "request_too_large"}}, {}))
    with pytest.raises(ProviderError) as e:
        groq().extract_json("", "", {}, 10)
    assert e.value.document_only


def test_timeout_is_a_provider_error(endpoint):
    endpoint((httpx.ReadTimeout("slow"), None, None))
    with pytest.raises(ProviderError, match="timed out") as e:
        groq().extract_json("", "", {}, 10)
    assert e.value.__cause__ is None  # the request (with its Authorization header) is not attached


def test_missing_key_and_missing_config_are_reported(endpoint):
    endpoint(models_status=401)
    p = OpenAICompatProvider(GROQ, "llama-3.3-70b-versatile", "", label="groq")
    assert p.health() is False and p.health_error == "auth failed (HTTP 401): OPENAI_COMPAT_API_KEY is not set"
    q = OpenAICompatProvider("", "", "")
    assert q.health() is False and q.health_error.startswith("not configured")


class Local:
    name = "ollama"

    def __init__(self):
        self.calls = 0

    def health(self):
        return True

    def extract_json(self, system, user, schema, timeout_s):
        self.calls += 1
        return {"line_items": []}


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def run(router):
    return router.run(lambda p: p.extract_json("", "", {}, 10))


def test_groq_rate_limited_falls_over_to_ollama_and_comes_back_after_retry_after(endpoint):
    ep = endpoint((429, {"error": {"code": "rate_limit_exceeded"}}, {"retry-after": "20"}), chat({"line_items": []}))
    clock, local = Clock(), Local()
    router = ProviderRouter([groq(), local], cooldown_s=300, clock=clock)
    name, result, attempts = run(router)
    assert name == "ollama" and local.calls == 1
    assert attempts[0]["name"] == "groq" and not attempts[0]["ok"] and "429" in attempts[0]["error"]
    clock.t = 10
    assert run(router)[0] == "ollama"  # still cooling down
    clock.t = 21
    assert run(router)[0] == "groq"  # Retry-After (20 s), not the full 300 s cooldown
    assert len(ep.posts) == 2


def test_a_refused_document_does_not_cool_the_provider_down(endpoint):
    endpoint((413, {"error": {"code": "request_too_large"}}, {}), chat({"line_items": []}))
    clock, local = Clock(), Local()
    router = ProviderRouter([groq(), local], cooldown_s=300, clock=clock)
    assert run(router)[0] == "ollama"
    assert run(router)[0] == "groq"  # the next document goes to it again


def test_missing_key_falls_over_with_a_clear_reason(endpoint):
    endpoint(models_status=401)
    router = ProviderRouter([OpenAICompatProvider(GROQ, "m", "", label="groq"), Local()], clock=Clock())
    name, _, attempts = run(router)
    assert name == "ollama" and "OPENAI_COMPAT_API_KEY is not set" in attempts[0]["error"]


def test_the_key_never_reaches_errors_attempts_or_logs(endpoint, caplog):
    caplog.set_level(logging.DEBUG)
    endpoint((500, {"error": {"code": "server_error", "message": f"echo {KEY}"}}, {}),
             (httpx.ConnectError("boom"), None, None))
    router = ProviderRouter([groq(), groq()], clock=Clock())
    _, _, attempts = run(router)
    text = json.dumps(attempts) + caplog.text
    assert KEY not in text and "gsk_" not in text
    assert repr(Settings(openai_compat_api_key=KEY)).count(KEY) == 0  # SecretStr in reprs and logs


def test_keyless_default_has_no_providers():
    s = Settings(llm_providers="")
    assert not ProviderRouter.from_settings(s)


def test_a_model_the_endpoint_no_longer_offers_is_a_health_error(endpoint):
    # Hosted providers retire models; every request would fail with 404 model_not_found
    endpoint(models=["openai/gpt-oss-120b", "meta-llama/llama-prompt-guard-2-86m"])
    p = groq()
    assert p.health() is False
    assert p.health_error == "model not offered by the endpoint: llama-3.3-70b-versatile (set OPENAI_COMPAT_MODEL)"
    assert KEY not in p.health_error


def test_a_listed_model_or_an_endpoint_that_lists_none_is_healthy(endpoint):
    endpoint(models=["llama-3.3-70b-versatile"])
    assert groq().health() is True
    endpoint()  # some self-hosted servers list no models: not held against them
    assert groq().health() is True


def test_json_mode_is_told_the_schema_and_rescues_a_strict_failure(endpoint):
    # JSON mode alone only promises some object; without the schema a model invents its keys
    schema = {"type": "object", "required": ["line_items"]}
    ep = endpoint((400, {"error": {"code": "json_validate_failed"}}, {}), chat({"line_items": []}))
    assert groq().extract_json("Read the bill.", "bill", schema, 10) == {"line_items": []}
    strict, loose = (x["body"] for x in ep.posts)
    assert strict["response_format"]["type"] == "json_schema"
    assert json.dumps(schema) not in strict["messages"][0]["content"]  # the API already has it
    assert loose["response_format"]["type"] == "json_object"
    assert loose["messages"][0]["content"].startswith("Read the bill.")
    assert json.dumps(schema) in loose["messages"][0]["content"]


def test_reasoning_effort_is_sent_only_when_set(endpoint):
    ep = endpoint(chat({"line_items": []}), chat({"line_items": []}))
    groq(reasoning_effort="low").extract_json("", "", {}, 10)
    groq().extract_json("", "", {}, 10)
    assert ep.posts[0]["body"]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in ep.posts[1]["body"]


def test_a_short_rate_limit_is_waited_out_when_allowed(endpoint):
    slept = []
    ep = endpoint((429, {"error": {"code": "rate_limit_exceeded"}}, {"retry-after": "9"}), chat({"line_items": []}))
    p = OpenAICompatProvider(GROQ, "openai/gpt-oss-120b", KEY, label="groq", rate_limit_wait_s=60, sleep=slept.append)
    assert p.extract_json("", "", {}, 10) == {"line_items": []}
    assert slept == [9.5] and len(ep.posts) == 2


def test_a_long_rate_limit_or_waiting_off_still_fails_fast(endpoint):
    slept = []
    endpoint((429, {"error": {"code": "rate_limit_exceeded"}}, {"retry-after": "120"}))
    p = OpenAICompatProvider(GROQ, "openai/gpt-oss-120b", KEY, label="groq", rate_limit_wait_s=60, sleep=slept.append)
    with pytest.raises(ProviderError) as e:
        p.extract_json("", "", {}, 10)
    assert e.value.status == 429 and e.value.retry_after == 120 and slept == []
    endpoint((429, {"error": {"code": "rate_limit_exceeded"}}, {"retry-after": "5"}))
    with pytest.raises(ProviderError):
        groq().extract_json("", "", {}, 10)  # default: never waits
