# OpenDive

![OpenDive — the open-source computer-use agent](screenshots/hero.png)

**Use your computer at the speed of thought — open source, any model.**

OpenDive is a provider-agnostic computer-use agent inspired by OpenAI's
[Skydive](https://openai.com/index/meet-skydive/): instead of the slow
screenshot → act → screenshot loop, the model sees a **continuous stream
of screen frames**, acts in **batches**, and can be interrupted by you at
any moment. It works with any provider — OpenAI-compatible APIs,
Anthropic, Ollama/local vision models, Hugging Face — or fully offline
with the built-in demo brain.

MIT licensed. Stdlib-only core (web access via `urllib`, images via
Pillow). No telemetry, no accounts, no phone-home.

## Screenshots

![OpenDive app window — dark indigo UI with command bar, live screen preview and activity feed](screenshots/app.png)

*The app window: one command bar, a live **Screen** preview of what the agent
sees (here after a completed demo goal — "hello from OpenDive", `clicks: 2`),
and a running **Activity** feed. Indigo + lavender brand, system fonts.
Rendered from the app's own served UI.*

![Approval sheet in the OpenDive UI](screenshots/approval.png)

*A risky action opens an approval sheet — the action is shown verbatim and
nothing runs until you allow it (no answer = denied).*

![OpenDive floating session bar over a dark desktop](screenshots/dock.png)

*The floating session bar (`opendive dock`): status dot, live narration
("Clicking the text field."), a text box, TALK, STOP and OPEN — type or talk
in one session, always on top, draggable.*

## Quick start

```bash
pip install opendive            # or: pip install -e .   (from a checkout)

# Install it like an app (launcher + icons + macOS .app bundle + PATH):
opendive install

# The app — modern dark UI in its own window (falls back to your browser):
opendive app
opendive app --tk               # classic Tk window instead
opendive web                    # serve only; open the printed URL from anywhere

# Floating Skydive-style session bar (talk/type, stop, live status):
opendive dock                   # or: opendive overlay

# No network, no display needed — try the built-in demo brain:
opendive run "type hello world and save it"

# Talk instead of typing:
opendive voice status           # mic + speech engines on this machine
opendive voice talk --run       # push-to-talk goal, executed immediately

# Check what's available on this machine:
opendive doctor
```

### Install like an app

One command builds a private environment, puts `opendive` on your PATH and
registers a real desktop app:

```bash
./scripts/install.sh             # Linux / macOS (venv in ~/.local/share/opendive)
./scripts/install.sh --voice     # + local Whisper speech-to-text
.\scripts\install.ps1            # Windows (venv in %LOCALAPPDATA%\OpenDive)
```

`opendive install` (run by those scripts, or directly) creates:

- **Linux/BSD** — `~/.local/share/applications/opendive.desktop` (+ an
  `OpenDive Dock` entry; a right-click **Open floating dock** action),
  icons in every hicolor size, and the `opendive` link in `~/.local/bin`
- **macOS** — `~/Applications/OpenDive.app` (Info.plist + launcher + icon),
  so it opens from Launchpad/Spotlight like any app
- **Windows** — a command shim in `%LOCALAPPDATA%\OpenDive` plus a
  Start-menu shortcut script

`opendive install --status` shows what's registered; `opendive uninstall`
removes the launcher entries.

### Skydive-style session surface — what matches

| Skydive | OpenDive |
|---|---|
| Icon in the dock, click or shortcut to start a session | `OpenDive` launcher entry + taskbar/dock icon (`opendive install`), `opendive dock` for a session bar that's always on top |
| Speak **or** type, switch freely in one session | App and session bar both take a text box **and** a mic; speaking runs the goal (safety-gated) |
| Live narration + overlay graphics/annotations on screen | Narration in the bar/app, an **action halo** ring drawn at the click point, and annotated preview frames (`opendive.overlay`) |
| On-screen Stop button, Esc-Esc, same shortcut | ⏹ button in the bar, Esc in the app, **Esc-Esc**, `agent.interrupt()` |
| Mouse-speed control | `--mouse-speed` (CLI/config) |
| Pauses for review before risky actions | Safety gate: approval dialog, synchronous and fail-closed; `--pause` countdown |
| Live audio/video streams, never stored | Background frame stream + streaming voice loop; audio is never stored |

## Why it's fast

| Old computer-use loops | OpenDive |
|---|---|
| Screenshot → model → action → screenshot → model … | A background thread streams frames; the model always thinks on the **latest** frame |
| One action per round-trip | **Batched** independent actions per reply |
| Waits for the app to settle between every step | Frames keep flowing *while* actions execute |
| User grabs the mouse → chaos | User input **wins instantly**: the current batch aborts |

Plus: normalized 0..1000 coordinates (resolution-independent), a real-time
safety gate that checks every batch before it runs, and an on-screen
overlay that narrates what the agent is doing.

## The app window (`opendive app`)

The window is a self-contained dark UI served by OpenDive on `127.0.0.1`
(no external assets, no CDN): a command bar that takes a typed or spoken
goal, a live **Screen** preview of what the agent sees, an **Activity**
feed, provider/model/desktop controls, one-click **Install fast local
model**, and an approval sheet for risky actions.

It opens chromeless (`chromium --app=…`) when Chrome/Chromium/Edge is
installed — a real window with its own icon and taskbar entry — or in
your default browser otherwise. `opendive web` serves the same UI on a
port without opening anything (handy on a headless box: open the URL
from your laptop, or tunnel it). `opendive app --tk` is the classic Tk
window, kept as a fallback; it now uses the same dark palette.

Inside the app:

- **Enter** runs, **Esc** stops (the floating dock also stops on **Esc-Esc**)
- the mic button records a goal and transcribes it (local engines first)
- approvals show the exact action text before anything happens
- the frame updates live and the feed shows every action as it fires

### Voice input

```bash
pip install 'opendive[voice]'     # faster-whisper (local) + capture
opendive voice status             # what's available here
opendive voice talk --run         # say a goal -> transcribed -> executed
opendive voice listen             # continuous: "hey dive open mail"
```

Local-first engines, in order: faster-whisper → whisper.cpp → vosk →
Ollama audio models → any OpenAI-compatible `/audio/transcriptions`
endpoint (`--engine`, `--model`, `--lang`, `--base-url`;
`OPENDIVE_VOICE_ENGINE` / `OPENDIVE_VOICE_MODEL` / `OPENDIVE_VOICE_LANG`).
Audio is processed in memory, never stored, and only leaves the machine
if you explicitly pick a cloud engine. Spoken goals land in the goal
box for one-click confirmation — voice never bypasses the safety gate.

### With a real model — 40+ providers built in

```bash
opendive providers        # full catalog + which keys are set
```

| Provider | `--provider` | Key env var |
|---|---|---|
| OpenRouter (200+ models) | `openrouter` | `OPENROUTER_API_KEY` |
| OpenAI | `openai` | `OPENAI_API_KEY` |
| Anthropic (native) | `anthropic` | `ANTHROPIC_API_KEY` |
| OpenCode Zen / Go | `opencode-zen` / `opencode-go` | `OPENCODE_ZEN_API_KEY` / `OPENCODE_GO_API_KEY` |
| Nous Portal | `nous` | `NOUS_API_KEY` |
| Command Code | `commandcode` | `COMMANDCODE_API_KEY` |
| Kilo Code | `kilocode` | `KILOCODE_API_KEY` |
| xAI, DeepSeek, Z.AI (GLM), Kimi/Moonshot, MiniMax, Alibaba/DashScope, Xiaomi MiMo, StepFun, Tencent TokenHub, Upstage, Arcee, Meta AI | `xai`, `deepseek`, `zai`, `kimi-coding`, `minimax`, `alibaba`, `xiaomi`, `stepfun`, `tencent-tokenhub`, `upstage`, `arcee`, `meta-ai` | `<NAME>_API_KEY` |
| Fireworks, Together, Groq, Cerebras, Mistral, Perplexity, DeepInfra, Novita, GMI, Nebius, NVIDIA NIM, Ollama Cloud | `fireworks`, `together`, `groq`, `cerebras`, `mistral`, `perplexity`, `deepinfra`, `novita`, `gmi`, `nebius-token-factory`, `nvidia`, `ollama-cloud` | `<NAME>_API_KEY` |
| Vercel AI Gateway, Ramp Router, Actual | `ai-gateway`, `router`, `actual` | `AI_GATEWAY_API_KEY`, `RAMP_ROUTER_API_KEY`, `ACTUAL_API_KEY` |
| Hugging Face | `huggingface` | `HF_TOKEN` (+ `--model`) |
| Azure OpenAI | `azure-foundry` | `AZURE_FOUNDRY_API_KEY` (+ `--base-url` deployment URL) |
| **Local** — Ollama (native), LM Studio, llama.cpp, vLLM | `ollama`, `lmstudio`, `llama-cpp`, `vllm` | none |
| Any OpenAI-compatible endpoint | `openai-compatible` | `OPENDIVE_API_KEY` (+ `--base-url`) |

```bash
export OPENROUTER_API_KEY=sk-or-...
opendive run --provider openrouter --model openai/gpt-4o "open Settings and turn on dark mode"

opendive run --provider ollama --model qwen2.5vl:3b "…"          # local, no key
opendive run --provider lmstudio --model <loaded-model> "…"       # LM Studio server
```

### Local models, one click

Small vision models are the fast path — OpenDive downscales frames to
1280px JPEG by default so a 3B VLM answers in well under a second.

```bash
opendive local status            # discover Ollama / LM Studio / llama.cpp / vLLM + models
opendive local install fast      # ollama pull qwen2.5vl:3b  (~3.2 GB, best speed/grounding)
opendive local install balanced  # qwen2.5vl:7b
opendive local install tiny      # moondream:1.8b (~1.7 GB, edge-fastest)
opendive local serve ~/models/qwen2.5-vl.gguf   # llama.cpp/vLLM server on :8080
opendive run --provider ollama --model qwen2.5vl:3b --desktop pyautogui "open mail and draft a reply"
```

Aliases: `fast` (qwen2.5vl:3b), `balanced` (qwen2.5vl:7b), `gemma`
(gemma3:4b), `llava` (llava:7b), `tiny` (moondream:1.8b) — or any Ollama
tag. Frame size/format: `--frame-max-side 1024 --frame-format PNG`
(or `OPENDIVE_FRAME_MAX_SIDE` / `OPENDIVE_FRAME_FORMAT`).

OAuth/cloud-SDK routes (Copilot device flow, Qwen portal, AWS Bedrock
SigV4, Google Vertex ADC) can't be stdlib-only clients; OpenDive
catalogues them with setup notes — front them with a local proxy
(`hermes proxy`) as `openai-codex-proxy` / `openai-compatible`, or use
`--base-url`.

### On your real desktop

```bash
pip install 'opendive[real-desktop]'     # pulls pyautogui
opendive run --desktop pyautogui --provider ollama "open the browser and go to example.com"
```

On Linux you need an X11/Wayland session with `DISPLAY` set. On macOS
grant Accessibility permission to your terminal/Python. `pyautogui`'s
failsafe (slam the mouse to a corner) always works as an emergency stop.

## MCP server & agent harnesses

Any MCP-compatible agent (Claude Code, Cursor, Hermes, OpenClaw, …) can
drive OpenDive. No MCP SDK required — JSON-RPC over stdio, stdlib only.

```bash
opendive serve-mcp
```

Tools: `opendive_screenshot`, `opendive_act`, `opendive_run`,
`opendive_doctor`.

Ready-made configs live in [`integrations/`](integrations/README.md):

- **Hermes** — native plugin (`integrations/hermes/`, copy into
  `$HERMES_HOME/plugins/opendive/`) or MCP block (`mcp_servers.yaml`)
- **OpenClaw** — `integrations/openclaw/mcp.json` under `mcp.servers`
- **Claude Code / Cursor / generic MCP** — `integrations/generic-clients/mcp.json` as `.mcp.json`
- **Any Python harness** — `from opendive.harness import OpenDiveHarness`;
  `pip install 'opendive[harness]'` adds LangChain tool wrappers

## Safety

- **Destructive actions** (e.g. `rm -rf`, deleting files) are held for
  explicit confirmation — synchronously, so they can't be raced past.
  With no approver attached the gate **fails closed**.
- **Blocked forever**: download-and-execute pipes (`curl … | sh`),
  password-shaped typing (the agent must never invent credentials).
- **Interrupt anything**: Esc / moving your mouse / saying "stop" while
  listening / the API's `interrupt()` aborts the current batch immediately.
- `--confirm-all` confirms every batch; `--trust` skips prompts for
  merely-sensitive actions (destructive ones still need approval).
- Frames and audio are never stored or uploaded by OpenDive itself —
  screenshots go only to the provider *you* configured, and voice audio
  only to a speech engine you explicitly selected.

## Library use

```python
from opendive import Agent, Config, load_desktop, load_provider

desktop = load_desktop("pyautogui")                     # or "fake" for tests
provider = load_provider("ollama", model="qwen2.5vl:3b")
agent = Agent(desktop, provider, Config(max_steps=40))
result = agent.run("open the mail app and write a draft to Sam")
print(result.status, result.message)
```

Write your own provider in ~20 lines: implement
`respond(history, frame_b64, goal) -> ModelResponse` returning
`parse_model_output(...)` on your model's reply. Write your own desktop
backend by implementing `size() / screenshot() / stream(fps) / execute(action)`.

```python
from opendive.harness import OpenDiveHarness

h = OpenDiveHarness(desktop="pyautogui", provider="ollama", model="qwen2.5vl:3b")
print(h.screenshot()["width"])
print(h.act("click", x=500, y=300))
print(h.run_goal("open the mail app and write a draft to Sam"))
```

## Configuration

`opendive.toml` in the working directory,
`~/.config/opendive/config.toml`, or `$OPENDIVE_CONFIG`. Environment
variables (`OPENDIVE_PROVIDER`, `OPENDIVE_MODEL`, `OPENDIVE_DESKTOP`,
`OPENDIVE_BASE_URL`, `OPENDIVE_MAX_STEPS`) override the file; CLI flags
override everything. API keys come from the environment only
(`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `HF_TOKEN`, `OPENDIVE_API_KEY`)
— never from the config file.

## Design notes

OpenDive is built the way Skydive's post describes, minus the closed
model: continuous frame stream with latest-frame-wins buffering,
batched actions, narration overlay, user-input priority, and a safety
gate fast enough to check every batch in real time. The one deliberate
difference: OpenDive is provider-agnostic and runs anywhere — including
fully local models on modest hardware (it sends downscaled history and
only the newest frame, so token/latency cost stays predictable).

## Development

```bash
python -m unittest discover -s tests -v    # 64 tests, no network/display/mic
python examples/demo_fake.py               # end-to-end on the fake desktop
opendive app                               # windowed app (needs a display)
```

## License

MIT. See [LICENSE](LICENSE).
