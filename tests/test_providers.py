"""Provider catalog tests — every known name resolves, keys come from
the right env vars, and unknown names fail loudly. No network."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opendive.providers import (
    PROVIDER_SPECS,
    AzureProvider,
    DemoProvider,
    OllamaProvider,
    list_providers,
    list_providers_names,
    load_provider,
    resolve_provider_name,
)


class TestCatalog(unittest.TestCase):
    def test_at_least_35_providers(self):
        self.assertGreaterEqual(len(list_providers_names()), 35)

    def test_hermes_core_names_present(self):
        names = set(list_providers_names())
        for expected in ("openrouter", "anthropic", "nous", "deepseek", "xai",
                         "zai", "kimi-coding", "minimax", "alibaba", "xiaomi",
                         "huggingface", "fireworks", "novita", "nvidia",
                         "deepinfra", "gmi", "arcee", "stepfun", "upstage",
                         "kilocode", "ai-gateway", "opencode-zen", "opencode-go",
                         "ollama-cloud", "commandcode", "meta-ai", "actual",
                         "router", "tencent-tokenhub", "mistral", "groq",
                         "together", "cerebras", "perplexity", "lmstudio",
                         "ollama", "vllm", "llama-cpp", "openai", "demo"):
            self.assertIn(expected, names, f"missing provider {expected}")

    def test_aliases_resolve(self):
        self.assertEqual(resolve_provider_name("zen"), "opencode-zen")
        self.assertEqual(resolve_provider_name("go"), "opencode-go")
        self.assertEqual(resolve_provider_name("glm"), "zai")
        self.assertEqual(resolve_provider_name("kilo"), "kilocode")
        self.assertEqual(resolve_provider_name("hf"), "huggingface")

    def test_every_spec_has_base_url_or_note(self):
        for name, spec in PROVIDER_SPECS.items():
            if not spec.base_url:
                self.assertTrue(spec.note, f"{name} needs a note explaining auth")


class TestLoading(unittest.TestCase):
    def test_demo(self):
        self.assertIsInstance(load_provider("demo"), DemoProvider)

    def test_openrouter_uses_env_key(self):
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}):
            p = load_provider("openrouter", model="openai/gpt-4o")
        self.assertEqual(p.base_url, "https://openrouter.ai/api/v1")
        self.assertEqual(p.api_key, "sk-or-test")
        self.assertEqual(p.name, "openrouter")

    def test_no_model_no_default_raises(self):
        with self.assertRaises(ValueError):
            load_provider("opencode-zen")

    def test_azure_is_azure_provider(self):
        p = load_provider("azure-foundry", model="gpt-4o",
                          base_url="https://res.openai.azure.com/openai/deployments/gpt-4o",
                          api_key="azkey")
        self.assertIsInstance(p, AzureProvider)

    def test_ollama_native(self):
        p = load_provider("ollama", model="qwen2.5-vl:7b")
        self.assertIsInstance(p, OllamaProvider)

    def test_unknown_provider_lists_known(self):
        with self.assertRaises(ValueError) as ctx:
            load_provider("definitely-not-real")
        self.assertIn("openrouter", str(ctx.exception))

    def test_explicit_api_key_wins(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "env-key"}):
            p = load_provider("deepseek", api_key="explicit")
        self.assertEqual(p.api_key, "explicit")

    def test_custom_base_url_override(self):
        p = load_provider("openai-compatible", model="m",
                          base_url="http://localhost:1234/v1")
        self.assertEqual(p.base_url, "http://localhost:1234/v1")


class TestCatalogListing(unittest.TestCase):
    def test_list_includes_key_status(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test"}):
            rows = {r["name"]: r for r in list_providers()}
        self.assertTrue(rows["groq"]["key_set"])
        self.assertFalse(rows["mistral"]["key_set"] if "MISTRAL_API_KEY" not in os.environ else rows["mistral"]["key_set"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
