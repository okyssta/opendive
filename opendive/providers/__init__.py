"""Model providers — 35+ providers, one small interface.

    respond(history, frame_png_b64, goal) -> ModelResponse

Almost every hosted provider speaks the OpenAI chat-completions shape,
so they all share :class:`OpenAICompatibleProvider`, configured by a
declarative spec table (:data:`PROVIDER_SPECS`). Anthropic and Ollama
have native clients; Azure OpenAI gets its deployment-scoped variant;
Bedrock/Vertex and OAuth-only routes (Codex, Copilot, Qwen portal) are
catalogued honestly — use them through a local proxy (e.g.
``hermes proxy``) or set ``OPENDIVE_API_KEY``/``--base-url``.

Providers are stdlib-only; HTTP goes through ``urllib``.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol

from ..actions import SYSTEM_PROMPT, Action, ModelResponse, parse_model_output


class Provider(Protocol):
    name: str

    def respond(self, history: list[dict], frame_b64: str, goal: str) -> ModelResponse:
        ...


def _http_json(url: str, payload: dict, headers: dict | None = None, timeout: float = 120.0) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - user-configured endpoint
        return json.loads(resp.read().decode("utf-8"))


def _get_json(url: str, headers: dict | None = None, timeout: float = 30.0) -> dict:
    req = urllib.request.Request(url, method="GET")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _history_text(history: list[dict]) -> str:
    lines = []
    for turn in history[-8:]:
        role = turn.get("role", "?")
        text = (turn.get("text") or "")[:400]
        lines.append(f"[{role}] {text}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Provider spec table
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProviderSpec:
    """Declarative description of one OpenAI-compatible provider."""

    name: str
    base_url: str = ""
    env_vars: tuple = ()          # first set wins
    default_model: str = ""
    aliases: tuple = ()
    headers: dict = field(default_factory=dict)
    needs_key: bool = True
    note: str = ""                # shown in `opendive providers` / doctor


PROVIDER_SPECS: dict[str, ProviderSpec] = {}


def _spec(name, base_url="", env_vars=(), default_model="", aliases=(), headers=None,
          needs_key=True, note=""):
    PROVIDER_SPECS[name] = ProviderSpec(
        name=name, base_url=base_url, env_vars=tuple(env_vars),
        default_model=default_model, aliases=tuple(aliases),
        headers=headers or {}, needs_key=needs_key, note=note)


# -- Aggregators / gateways --------------------------------------------------
_spec("openrouter", "https://openrouter.ai/api/v1",
      ("OPENROUTER_API_KEY", "OPENAI_API_KEY"), "openai/gpt-4o",
      headers={"HTTP-Referer": "https://github.com/okyssta/opendive", "X-Title": "OpenDive"})
_spec("opencode-zen", "https://opencode.ai/zen/v1",
      ("OPENCODE_ZEN_API_KEY", "OPENCODE_API_KEY"), "", ("zen",))
_spec("opencode-go", "https://opencode.ai/zen/go/v1",
      ("OPENCODE_GO_API_KEY", "OPENCODE_ZEN_API_KEY"), "", ("go",))
_spec("kilocode", "https://api.kilo.ai/api/gateway",
      ("KILOCODE_API_KEY", "KILO_API_KEY"), "google/gemini-3.6-flash", ("kilo",))
_spec("ai-gateway", "https://ai-gateway.vercel.sh/v1",
      ("AI_GATEWAY_API_KEY", "VERCEL_AI_GATEWAY_API_KEY"), "", ("vercel-ai-gateway",))
_spec("commandcode", "https://api.commandcode.ai/provider/v1",
      ("COMMANDCODE_API_KEY",), "meta/muse-ember-1.1:free", ("command-code",))
_spec("nous", "https://inference-api.nousresearch.com/v1",
      ("NOUS_API_KEY",), "hermes-3-70b", ("nous-portal", "nousresearch"),
      note="Nous Portal — also via `hermes auth add nous` OAuth token in NOUS_API_KEY")
_spec("router", "https://api.router.com/v1",
      ("RAMP_ROUTER_API_KEY", "ROUTER_API_KEY"), "", ("ramp-router",))
_spec("actual", "https://api.actual.inc/v1",
      ("ACTUAL_API_KEY",), "", ("actual-inc",))

# -- First-party / hosted ----------------------------------------------------
_spec("openai", "https://api.openai.com/v1",
      ("OPENAI_API_KEY", "OPENDIVE_API_KEY"), "gpt-4o")
_spec("openai-compatible", "https://api.openai.com/v1",
      ("OPENAI_API_KEY", "OPENDIVE_API_KEY"), "gpt-4o", ("compatible", "custom"),
      note="Generic OpenAI-compatible endpoint — set --base-url")
_spec("xai", "https://api.x.ai/v1", ("XAI_API_KEY",), "grok-4", ("grok",))
_spec("deepseek", "https://api.deepseek.com/v1",
      ("DEEPSEEK_API_KEY",), "deepseek-chat")
_spec("zai", "https://api.z.ai/api/paas/v4",
      ("GLM_API_KEY", "ZAI_API_KEY", "Z_AI_API_KEY"), "glm-4.6", ("glm", "zhipu"))
_spec("kimi-coding", "https://api.moonshot.ai/v1",
      ("KIMI_API_KEY", "KIMI_CODING_API_KEY"), "kimi-k2", ("kimi", "moonshot"))
_spec("kimi-coding-cn", "https://api.moonshot.cn/v1",
      ("KIMI_CN_API_KEY",), "", ("kimi-cn", "moonshot-cn"))
_spec("minimax", "https://api.minimax.io/v1",
      ("MINIMAX_API_KEY",), "MiniMax-M3", ("minimax-cn",),
      note="OpenAI-compatible route; anthropic-style route: https://api.minimax.io/anthropic")
_spec("alibaba", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
      ("DASHSCOPE_API_KEY", "ALIBABA_API_KEY"), "qwen-vl-max", ("dashscope", "qwen"))
_spec("alibaba-coding-plan", "https://coding-intl.dashscope.aliyuncs.com/v1",
      ("ALIBABA_CODING_PLAN_API_KEY", "DASHSCOPE_API_KEY"), "", ("dashscope-coding",))
_spec("xiaomi", "https://api.xiaomimimo.com/v1",
      ("XIAOMI_API_KEY",), "", ("mimo",))
_spec("stepfun", "https://api.stepfun.ai/step_plan/v1",
      ("STEPFUN_API_KEY",), "", ("step",))
_spec("tencent-tokenhub", "https://tokenhub.tencentmaas.com/v1",
      ("TOKENHUB_API_KEY",), "", ("tokenhub", "hunyuan"),
      note="Tencent TokenHub (Hunyuan) — override with --base-url if your region differs")
_spec("upstage", "https://api.upstage.ai/v1", ("UPSTAGE_API_KEY",), "solar-pro", ("solar",))
_spec("arcee", "https://api.arcee.ai/api/v1", ("ARCEEAI_API_KEY", "ARCEE_API_KEY"), "", ("arcee-ai",))
_spec("meta-ai", "https://api.meta.ai/v1",
      ("META_API_KEY", "MODEL_API_KEY", "META_MODEL_API_KEY"), "", ("meta", "muse"))
_spec("nvidia", "https://integrate.api.nvidia.com/v1",
      ("NVIDIA_API_KEY", "NVIDIA_NIM_API_KEY"), "", ("nim", "nvidia-nim"))
_spec("fireworks", "https://api.fireworks.ai/inference/v1",
      ("FIREWORKS_API_KEY",), "", ("fireworks-ai",))
_spec("together", "https://api.together.xyz/v1",
      ("TOGETHER_API_KEY",), "", ("together-ai",))
_spec("groq", "https://api.groq.com/openai/v1",
      ("GROQ_API_KEY",), "", ("groq-cloud",))
_spec("cerebras", "https://api.cerebras.ai/v1",
      ("CEREBRAS_API_KEY",), "", ())
_spec("mistral", "https://api.mistral.ai/v1",
      ("MISTRAL_API_KEY",), "mistral-large-latest", ("mistral-ai",))
_spec("perplexity", "https://api.perplexity.ai/v1",
      ("PERPLEXITY_API_KEY",), "sonar-pro", ("pplx",),
      note="Perplexity Sonar — vision support depends on model; use --model to pick")
_spec("deepinfra", "https://api.deepinfra.com/v1/openai",
      ("DEEPINFRA_API_KEY", "DEEPINFRA_BASE_URL"), "", ("deep-infra",))
_spec("novita", "https://api.novita.ai/openai/v1",
      ("NOVITA_API_KEY",), "", ("novita-ai",))
_spec("gmi", "https://api.gmi-serving.com/v1",
      ("GMI_API_KEY",), "", ("gmi-cloud",))
_spec("nebius-token-factory", "https://api.tokenfactory.nebius.com/v1",
      ("NEBIUS_API_KEY", "NEBIUS_TOKEN_FACTORY_API_KEY"), "", ("nebius", "token-factory"))
_spec("ollama-cloud", "https://ollama.com/v1",
      ("OLLAMA_API_KEY",), "", ("ollama.com",))

# -- Local runtimes (OpenAI-compatible servers) ------------------------------
_spec("ollama", "", (), "qwen2.5-vl:7b", ("local-ollama",), needs_key=False,
      note="Native Ollama API client (see OllamaProvider); set --base-url for a remote host")
_spec("lmstudio", "http://localhost:1234/v1",
      ("LM_API_KEY",), "", ("lm-studio",), needs_key=False)
_spec("llama-cpp", "http://localhost:8080/v1",
      ("LLAMA_CPP_API_KEY",), "", ("llamacpp", "llama.cpp"), needs_key=False)
_spec("vllm", "http://localhost:8000/v1",
      ("VLLM_API_KEY",), "", ("vllm-server",), needs_key=False,
      note="Self-hosted vLLM server — set --base-url to its address")
_spec("openai-codex-proxy", "http://localhost:4141/v1",
      ("OPENAI_CODEX_API_KEY",), "", ("codex-proxy",), needs_key=False,
      note="Local proxy fronting your Codex OAuth subscription (e.g. `hermes proxy`)")

# -- Auth-gated / special transports (catalogued, see notes) -----------------
_spec("copilot", "https://api.githubcopilot.com",  # placeholder base; real calls need Copilot token exchange
      ("COPILOT_GITHUB_TOKEN", "GH_TOKEN"), "", ("github-copilot",),
      needs_key=True,
      note="Needs a Copilot OAuth token (device flow), not a plain gh token — or use `hermes proxy`")
_spec("gemini", "", ("GOOGLE_API_KEY", "GEMINI_API_KEY"), "gemini-2.5-flash", ("google",),
      note="Google AI Studio — OpenAI-compatible endpoint: https://generativelanguage.googleapis.com/v1beta/openai/ (use --base-url)")
_spec("azure-foundry", "", ("AZURE_FOUNDRY_API_KEY", "AZURE_OPENAI_API_KEY"), "", ("azure", "azure-openai"),
      note="Azure OpenAI — needs resource + deployment: --base-url https://<resource>.openai.azure.com/openai/deployments/<deployment> (handled by AzureProvider)")
_spec("bedrock", "", (), "", ("aws-bedrock", "amazon-bedrock"), needs_key=False,
      note="AWS Bedrock Converse API needs SigV4 signing — not stdlib-only; use a boto3-based shim or `hermes proxy`")
_spec("vertex", "", (), "", ("google-vertex", "vertex-ai"), needs_key=False,
      note="Google Vertex AI needs ADC/OAuth + regional endpoints — use `hermes proxy` or an OpenAI-compatible gateway")
_spec("qwen-oauth", "", ("QWEN_API_KEY",), "", ("qwen-portal", "qwen-cli"), needs_key=True,
      note="Qwen OAuth portal (portal.qwen.ai/v1) — needs an OAuth access token in QWEN_API_KEY")

_ALIASES: dict[str, str] = {}
for _s in PROVIDER_SPECS.values():
    _ALIASES[_s.name] = _s.name
    for _a in _s.aliases:
        _ALIASES[_a] = _s.name
_ALIASES.update({"hf": "huggingface", "hugging-face": "huggingface"})


def resolve_provider_name(name: str) -> str:
    return _ALIASES.get((name or "").strip().lower(), (name or "").strip().lower())


def _spec_key(spec: ProviderSpec, api_key: str | None = None) -> str:
    if api_key:
        return api_key
    if os.environ.get("OPENDIVE_API_KEY"):
        return os.environ["OPENDIVE_API_KEY"]
    for var in spec.env_vars:
        if os.environ.get(var):
            return os.environ[var]
    return ""


def list_providers() -> list[dict]:
    """Catalog of every provider OpenDive knows, with auth status."""
    out = []
    for spec in PROVIDER_SPECS.values():
        key_set = bool(_spec_key(spec)) or not spec.needs_key
        out.append({
            "name": spec.name,
            "base_url": spec.base_url,
            "default_model": spec.default_model,
            "env_vars": list(spec.env_vars),
            "key_set": key_set,
            "note": spec.note,
        })
    out.append({"name": "anthropic", "base_url": "https://api.anthropic.com",
                "default_model": "claude-sonnet-4-5",
                "env_vars": ["ANTHROPIC_API_KEY"], "key_set": bool(os.environ.get("ANTHROPIC_API_KEY")),
                "note": "Native Anthropic Messages API client"})
    out.append({"name": "huggingface", "base_url": "https://router.huggingface.co/v1",
                "default_model": "", "env_vars": ["HF_TOKEN"],
                "key_set": bool(os.environ.get("HF_TOKEN")),
                "note": "HF Inference API — pass a vision model id via --model"})
    out.append({"name": "demo", "base_url": "", "default_model": "",
                "env_vars": [], "key_set": True,
                "note": "Deterministic offline brain for demos/tests"})
    return out


# ---------------------------------------------------------------------------
# Transports
# ---------------------------------------------------------------------------

class OpenAICompatibleProvider:
    """Any OpenAI chat-completions endpoint (see PROVIDER_SPECS)."""

    def __init__(self, model: str, base_url: str, api_key: str = "",
                 headers: dict | None = None, name: str = "openai-compatible",
                 timeout: float = 120.0):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.extra_headers = dict(headers or {})
        self.name = name
        self.timeout = timeout

    def respond(self, history: list[dict], frame_b64: str, goal: str) -> ModelResponse:
        if not self.base_url:
            raise RuntimeError(f"provider {self.name!r} has no base_url — pass --base-url")
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text": f"Goal: {goal}\n\nSo far:\n{_history_text(history)}\n\nCurrent screen:"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{frame_b64}"}},
            ]},
        ]
        payload = {"model": self.model, "messages": messages, "temperature": 0.2, "max_tokens": 1000}
        headers = dict(self.extra_headers)
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = _http_json(f"{self.base_url}/chat/completions", payload, headers, self.timeout)
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise RuntimeError(f"unexpected response from {self.base_url}: {str(data)[:400]}") from e
        return parse_model_output(text or "")


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str = "claude-sonnet-4-5",
                 api_key: str | None = None, timeout: float = 120.0,
                 max_tokens: int = 1024):
        self.model = model
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self.timeout = timeout
        self.max_tokens = max_tokens

    def respond(self, history: list[dict], frame_b64: str, goal: str) -> ModelResponse:
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": f"Goal: {goal}\n\nSo far:\n{_history_text(history)}\n\nCurrent screen:"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": frame_b64}},
            ],
        }]
        payload = {"model": self.model, "max_tokens": self.max_tokens, "system": SYSTEM_PROMPT, "messages": messages}
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
        data = _http_json("https://api.anthropic.com/v1/messages", payload, headers, self.timeout)
        parts = data.get("content") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        return parse_model_output(text)


class AzureProvider(OpenAICompatibleProvider):
    """Azure OpenAI: deployment-scoped URL + api-key header."""

    def __init__(self, model: str, base_url: str, api_key: str = "", name: str = "azure-foundry"):
        # base_url is expected to already include /deployments/<deployment>
        super().__init__(model=model, base_url=base_url, api_key=api_key, name=name)

    def respond(self, history: list[dict], frame_b64: str, goal: str) -> ModelResponse:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text": f"Goal: {goal}\n\nSo far:\n{_history_text(history)}\n\nCurrent screen:"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{frame_b64}"}},
            ]},
        ]
        payload = {"model": self.model, "messages": messages, "temperature": 0.2, "max_tokens": 1000}
        url = f"{self.base_url}/chat/completions?api-version=2024-10-21"
        headers = {"api-key": self.api_key} if self.api_key else {}
        data = _http_json(url, payload, headers, self.timeout)
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise RuntimeError(f"unexpected response from {self.base_url}: {str(data)[:400]}") from e
        return parse_model_output(text or "")


class OllamaProvider:
    """Local models via Ollama's native API (vision models such as
    qwen2.5-vl, llava, llama3.2-vision, gemma3)."""

    name = "ollama"

    def __init__(self, model: str = "qwen2.5-vl:7b",
                 base_url: str = "http://localhost:11434", timeout: float = 300.0):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def respond(self, history: list[dict], frame_b64: str, goal: str) -> ModelResponse:
        prompt = (f"{SYSTEM_PROMPT}\n\nGoal: {goal}\n\nSo far:\n{_history_text(history)}\n\n"
                  "Reply with one JSON object only.")
        payload = {"model": self.model, "prompt": prompt,
                   "images": [frame_b64], "stream": False,
                   "options": {"temperature": 0.2}}
        data = _http_json(f"{self.base_url}/api/generate", payload, {}, self.timeout)
        return parse_model_output(data.get("response", ""))


class HuggingFaceProvider:
    """A vision model served through the Hugging Face router/Inference API."""

    name = "huggingface"

    def __init__(self, model: str, api_key: str | None = None, timeout: float = 180.0):
        self.model = model
        self.api_key = api_key or os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_API_KEY", "")
        self.timeout = timeout

    def respond(self, history: list[dict], frame_b64: str, goal: str) -> ModelResponse:
        prompt = (f"{SYSTEM_PROMPT}\n\nGoal: {goal}\n\nSo far:\n{_history_text(history)}\n\n"
                  "Reply with one JSON object only.")
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        # Chat-shaped models go through /chat/completions; others through
        # the raw image-text-to-text endpoint.
        if "instruct" in self.model.lower() or "vl" in self.model.lower():
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": [
                        {"type": "text", "text": f"Goal: {goal}\n\nSo far:\n{_history_text(history)}\n\nCurrent screen:"},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{frame_b64}"}},
                    ]},
                ],
                "temperature": 0.2, "max_tokens": 1000,
            }
            data = _http_json("https://router.huggingface.co/v1/chat/completions", payload, headers, self.timeout)
            try:
                text = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                text = ""
            return parse_model_output(text or "")
        png = base64.b64decode(frame_b64)
        req = urllib.request.Request(
            f"https://api-inference.huggingface.co/models/{self.model}",
            data=png, method="POST")
        req.add_header("Content-Type", "image/png")
        if self.api_key:
            req.add_header("Authorization", f"Bearer {self.api_key}")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = ""
        if isinstance(data, str):
            text = data
        elif isinstance(data, list) and data and isinstance(data[0], dict):
            text = data[0].get("generated_text", "") or data[0].get("text", "")
        elif isinstance(data, dict):
            text = data.get("generated_text", "") or ""
        return parse_model_output(text)


class DemoProvider:
    """Deterministic, dependency-free brain used for demos, tests and CI."""

    name = "demo"

    def respond(self, history: list[dict], frame_b64: str, goal: str) -> ModelResponse:
        steps = _demo_plan(goal)
        done_steps = sum(1 for t in history if t.get("role") == "agent")
        if done_steps >= len(steps):
            return ModelResponse(done=True, say="Demo task complete.")
        action, say = steps[done_steps]
        return ModelResponse(actions=[action], say=say)


def _demo_plan(goal: str) -> list[tuple]:
    m = re.search(r"type\s+(.+?)(?:\s+and|\s*$)", goal, re.I)
    text = m.group(1).strip().strip("'\"") if m else "hello from OpenDive"
    steps = [
        ({"kind": "click", "x": 320, "y": 330}, "Clicking the text field."),
        ({"kind": "type", "text": text}, f"Typing: {text}"),
    ]
    if "save" in goal.lower():
        steps.append(({"kind": "click", "x": 330, "y": 575}, "Saving."))
    return [(Action(**d), s) for d, s in steps]


def load_provider(name: str, model: str = "", base_url: str = "", api_key: str = "", **kw) -> Provider:
    name = resolve_provider_name(name or "demo")
    if name == "demo":
        return DemoProvider()
    if name == "anthropic":
        return AnthropicProvider(model=model or "claude-sonnet-4-5",
                                 api_key=api_key or None)
    if name == "huggingface":
        if not model:
            raise ValueError("huggingface provider needs a model id (e.g. --model Qwen/Qwen2.5-VL-7B-Instruct)")
        return HuggingFaceProvider(model=model, api_key=api_key or None)
    if name == "ollama":
        return OllamaProvider(model=model or "qwen2.5-vl:7b",
                              base_url=base_url or "http://localhost:11434")
    spec = PROVIDER_SPECS.get(name)
    if spec is None:
        known = ", ".join(sorted(list_providers_names()))
        raise ValueError(f"unknown provider: {name!r}. Known: {known}")
    chosen_model = model or spec.default_model
    if not chosen_model:
        raise ValueError(f"provider {name!r} needs a model — pass --model <id>")
    chosen_url = base_url or spec.base_url
    chosen_key = _spec_key(spec, api_key) if spec.needs_key else (api_key or "")
    if name in ("azure-foundry", "azure"):
        return AzureProvider(model=chosen_model, base_url=chosen_url, api_key=chosen_key, name=name)
    return OpenAICompatibleProvider(model=chosen_model, base_url=chosen_url,
                                    api_key=chosen_key, headers=spec.headers, name=name)


def list_providers_names() -> list[str]:
    return sorted({s["name"] for s in list_providers()})
