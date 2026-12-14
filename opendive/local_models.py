"""Local model runtime management — make small vision models usable in one click.

OpenDive works with every local runtime, but the *easy* path is Ollama:
it installs/runs models itself (`ollama pull`, `ollama serve`). This module
wraps that path behind a tiny API:

    mgr = LocalRuntimeManager()
    print(mgr.status())                  # what's installed / reachable
    mgr.install("fast")                  # pull a recommended small VLM
    mgr.serve_local("gguf-model.gguf")   # run llama.cpp/vLLM if present
    print(mgr.recommend(model="qwen2.5vl:3b"))

Recommended small vision models (verified Ollama library tags):
- `qwen2.5vl:3b`   (~3.2 GB) — strong GUI grounding, fast on modest GPUs
- `qwen2.5vl:7b`   (~4.7 GB) — better grounding, still laptop-friendly
- `gemma3:4b`      (~3.3 GB) — good all-rounder VLM
- `llava:7b`       (~4.7 GB) — classic, widely cached
- `moondream:1.8b` (~1.7 GB) — tiny/edge, fastest, weakest grounding

Everything here is stdlib-only. Network installs are explicit: nothing is
downloaded unless the user runs `opendive local install ...`.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field


RECOMMENDED_MODELS: dict[str, dict] = {
    "fast": {
        "tag": "qwen2.5vl:3b",
        "size_gb": 3.2,
        "tier": "small — best speed/grounding balance for GUI agents",
        "params": "3B",
    },
    "balanced": {
        "tag": "qwen2.5vl:7b",
        "size_gb": 4.7,
        "tier": "medium — stronger grounding, still laptop-friendly",
        "params": "7B",
    },
    "gemma": {
        "tag": "gemma3:4b",
        "size_gb": 3.3,
        "tier": "small — good general VLM grounding",
        "params": "4B",
    },
    "llava": {
        "tag": "llava:7b",
        "size_gb": 4.7,
        "tier": "medium — classic VLM, widely available",
        "params": "7B",
    },
    "tiny": {
        "tag": "moondream:1.8b",
        "size_gb": 1.7,
        "tier": "tiny/edge — fastest, weakest grounding; best for simple UIs",
        "params": "1.8B",
    },
}


def _http(method: str, url: str, payload: dict | None = None, timeout: float = 10.0) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


@dataclass
class RuntimeStatus:
    ollama_binary: str | None = None
    ollama_running: bool = False
    ollama_models: list = field(default_factory=list)
    lmstudio_running: bool = False
    lmstudio_models: list = field(default_factory=list)
    llama_cpp_binary: str | None = None
    vllm_binary: str | None = None
    errors: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ollama_binary": self.ollama_binary,
            "ollama_running": self.ollama_running,
            "ollama_models": self.ollama_models,
            "lmstudio_running": self.lmstudio_running,
            "lmstudio_models": self.lmstudio_models,
            "llama_cpp_binary": self.llama_cpp_binary,
            "vllm_binary": self.vllm_binary,
            "errors": self.errors,
        }


class LocalRuntimeManager:
    def __init__(self, ollama_url: str = "http://localhost:11434",
                 lmstudio_url: str = "http://localhost:1234/v1"):
        self.ollama_url = ollama_url.rstrip("/")
        self.lmstudio_url = lmstudio_url.rstrip("/")

    # -- discovery ------------------------------------------------------
    def status(self) -> RuntimeStatus:
        st = RuntimeStatus(
            ollama_binary=shutil.which("ollama"),
            llama_cpp_binary=shutil.which("llama-server") or shutil.which("llama-cli"),
            vllm_binary=shutil.which("vllm"),
        )
        try:
            data = _http("GET", f"{self.ollama_url}/api/tags", timeout=3.0)
            st.ollama_running = True
            st.ollama_models = [m.get("name") for m in data.get("models", []) if m.get("name")]
        except Exception as e:
            st.errors.append(f"ollama: {type(e).__name__}: {e}")
        try:
            data = _http("GET", f"{self.lmstudio_url}/models", timeout=3.0)
            st.lmstudio_running = True
            st.lmstudio_models = [m.get("id") for m in data.get("data", []) if m.get("id")]
        except Exception as e:
            st.errors.append(f"lmstudio: {type(e).__name__}: {e}")
        return st

    def recommend(self, model: str = "") -> dict:
        """Best next install given what's already present."""
        st = self.status()
        installed = set(st.ollama_models)
        wanted = (model or "").strip()
        if wanted:
            return {
                "requested": wanted,
                "installed": wanted in installed,
                "install_command": f"ollama pull {wanted}",
                "run_command": f"opendive run --provider ollama --model {wanted} --desktop pyautogui \"<goal>\"",
            }
        for alias, info in RECOMMENDED_MODELS.items():
            if info["tag"] in installed:
                return {
                    "alias": alias, **info, "installed": True,
                    "run_command": f"opendive run --provider ollama --model {info['tag']} --desktop pyautogui \"<goal>\"",
                }
        first = next(iter(RECOMMENDED_MODELS.values()))
        return {
            "alias": "fast", **first, "installed": False,
            "install_command": f"ollama pull {first['tag']}",
            "run_command": f"opendive run --provider ollama --model {first['tag']} --desktop pyautogui \"<goal>\"",
        }

    # -- install / serve --------------------------------------------------
    def install(self, target: str = "fast", stream_output: bool = True) -> dict:
        """Pull a recommended VLM via Ollama. `target` may be an alias
        (`fast`, `balanced`, `tiny`, …) or a full Ollama tag."""
        tag = RECOMMENDED_MODELS.get(target, {}).get("tag", target)
        if not shutil.which("ollama"):
            return {
                "ok": False, "tag": tag,
                "error": "ollama binary not found on PATH. Install it from https://ollama.com/download "
                         "(macOS/Windows installer) or `curl -fsSL https://ollama.com/install.sh | sh` (Linux), "
                         "then re-run: opendive local install fast",
            }
        proc = subprocess.Popen(
            ["ollama", "pull", tag],
            stdout=subprocess.PIPE if stream_output else None,
            stderr=subprocess.STDOUT, text=True,
        )
        assert proc.stdout is not None
        tail: list[str] = []
        for line in proc.stdout:
            tail.append(line.rstrip())
            if len(tail) > 20:
                tail.pop(0)
            if stream_output:
                print(line, end="", flush=True)
        proc.wait()
        ok = proc.returncode == 0
        return {
            "ok": ok, "tag": tag, "returncode": proc.returncode,
            "tail": tail[-5:],
            "run_command": f"opendive run --provider ollama --model {tag} --desktop pyautogui \"<goal>\"",
            "error": None if ok else f"ollama pull exited {proc.returncode}",
        }

    def serve_local(self, model_path: str = "", port: int = 8080,
                    ctx_size: int = 8192, gpu_layers: int = 999) -> dict:
        """Start a local OpenAI-compatible server for a GGUF file.

        Prefers llama.cpp (`llama-server` / `llama-cli --server`); falls back
        to vLLM (`vllm serve`) when installed. Returns the base URL OpenDive
        should use (`--provider openai-compatible --base-url …`). This is a
        convenience launcher — the process is left running in the background
        (detached) and its PID is returned.
        """
        if not model_path:
            return {"ok": False, "error": "serve-local needs a GGUF/model path: opendive local serve model.gguf"}
        if not os.path.exists(model_path):
            return {"ok": False, "error": f"model file not found: {model_path}"}
        llama = shutil.which("llama-server")
        if llama:
            cmd = [llama, "-m", model_path, "--host", "127.0.0.1", "--port", str(port),
                   "-c", str(ctx_size), "-ngl", str(gpu_layers), "--mmproj-auto"]
            path_for_url = f"http://127.0.0.1:{port}/v1"
            kind = "llama.cpp"
        elif shutil.which("llama-cli"):
            cmd = [shutil.which("llama-cli"), "--server", "-m", model_path,
                   "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx_size)]
            path_for_url = f"http://127.0.0.1:{port}/v1"
            kind = "llama-cli"
        elif shutil.which("vllm"):
            cmd = [shutil.which("vllm"), "serve", model_path, "--host", "127.0.0.1", "--port", str(port)]
            path_for_url = f"http://127.0.0.1:{port}/v1"
            kind = "vllm"
        else:
            return {
                "ok": False,
                "error": "No local server binary found (looked for llama-server, llama-cli, vllm). "
                         "Install llama.cpp (https://github.com/ggml-org/llama.cpp) or vLLM "
                         "(`pip install vllm`), or use Ollama instead: opendive local install fast",
            }
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True)
        except Exception as e:
            return {"ok": False, "error": f"failed to start {kind}: {type(e).__name__}: {e}"}
        return {
            "ok": True, "kind": kind, "pid": proc.pid, "base_url": path_for_url,
            "run_command": f'opendive run --provider openai-compatible --base-url {path_for_url} '
                           f'--model {os.path.basename(model_path)} "<goal>"',
            "note": "Server left running in the background; stop it with kill <pid>.",
        }

    # -- one-shot helpers -------------------------------------------------
    def pull_and_run_command(self, target: str = "fast") -> str:
        tag = RECOMMENDED_MODELS.get(target, {}).get("tag", target)
        return f"ollama pull {tag} && opendive run --provider ollama --model {tag} --desktop pyautogui \"<goal>\""
