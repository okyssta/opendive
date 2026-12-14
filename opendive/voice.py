"""Voice input for OpenDive — talk to it instead of typing.

Design constraints: local-first, fast, no key required, no audio ever
leaves the machine unless the user explicitly picks a cloud engine.

Backends (first available wins, in this order):
  1. faster-whisper  (local Whisper, pip extra `voice-local`; ~1 GB for `small`)
  2. whisper.cpp     (`whisper-cli`/`main` binary + a ggml model path)
  3. vosk             (offline streaming, pip extra `voice-vosk`)
  4. ollama           (local audio models via the Ollama chat API, e.g.
                        `lfm3-audio` — still local, no key)
  5. openai-compatible STT endpoint (any provider with /audio/transcriptions;
                        e.g. OpenAI `whisper-1`, Groq, local whisper servers)

Capture: the system recorder (`ffmpeg`, `sox`, `arecord`, or `parec`/
`pw-record` on Linux) writes 16 kHz mono WAV — no PortAudio dependency.
Modes:
  - push_to_talk: hold a key/button, speak, release → transcript
  - dictation:    continuous listening; wake-word ("hey dive") gates
                  utterances into goals, "stop" interrupts a run

The session layer is GUI-free and thread-safe; the Tk app and the CLI
are thin views over `VoiceSession`. Audio is processed in-memory and
never stored (temp WAVs are unlinked immediately after transcription).
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import uuid
import wave
from dataclasses import dataclass, field

WAKE_WORDS = ("hey dive", "hey opendive", "ok dive", "okay dive")
STOP_WORDS = ("stop", "cancel", "never mind", "nevermind")


# ---------------------------------------------------------------------------
# Capture
# ---------------------------------------------------------------------------

@dataclass
class AudioCapture:
    """Records 16 kHz mono WAV via the best available system recorder."""

    sample_rate: int = 16000
    channels: int = 1

    def _recorder_cmd(self, out_path: str) -> list[str] | None:
        if shutil.which("ffmpeg"):
            return ["ffmpeg", "-y", "-f", "pulse", "-i", "default",
                    "-ar", str(self.sample_rate), "-ac", str(self.channels),
                    "-t", "120", out_path]
        if shutil.which("sox"):
            return ["sox", "-d", "-r", str(self.sample_rate), "-c", str(self.channels),
                    "-e", "signed-integer", "-b", "16", out_path]
        if shutil.which("arecord"):
            return ["arecord", "-q", "-f", "S16_LE", "-r", str(self.sample_rate),
                    "-c", str(self.channels), out_path]
        if shutil.which("pw-record"):
            return ["pw-record", "--rate", str(self.sample_rate), out_path]
        return None

    def available(self) -> bool:
        return self._recorder_cmd("/dev/null") is not None or _pyaudio_available()

    def record_seconds(self, seconds: float = 5.0) -> bytes:
        """Record `seconds` and return WAV bytes. Raises RuntimeError with
        an actionable message when no recorder exists (headless/CI)."""
        if seconds <= 0:
            seconds = 0.1
        tmp = f"/tmp/opendive-mic-{uuid.uuid4().hex}.wav"
        cmd = self._recorder_cmd(tmp)
        if cmd is None:
            if _pyaudio_available():
                return self._record_pyaudio(seconds)
            raise RuntimeError(
                "no microphone recorder found (looked for ffmpeg, sox, arecord, pw-record). "
                "Install ffmpeg (`sudo apt install ffmpeg` / `brew install ffmpeg`) or "
                "`pip install 'opendive[voice]'` for PyAudio capture.")
        # bound ffmpeg-sox duration where supported
        if cmd[0] == "ffmpeg":
            cmd = ["ffmpeg", "-y", "-f", "pulse", "-i", "default",
                   "-ar", str(self.sample_rate), "-ac", str(self.channels),
                   "-t", str(seconds), tmp]
        elif cmd[0] == "sox":
            cmd = cmd + ["trim", "0", str(seconds)]
        elif cmd[0] == "arecord":
            cmd = cmd[:1] + ["-d", str(int(seconds))] + cmd[1:]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=max(seconds + 15, 20), check=False)
            with open(tmp, "rb") as fh:
                return fh.read()
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def _record_pyaudio(self, seconds: float) -> bytes:
        import pyaudio  # optional extra

        pa = pyaudio.PyAudio()
        stream = pa.open(format=pyaudio.paInt16, channels=self.channels,
                         rate=self.sample_rate, input=True,
                         frames_per_buffer=1024)
        frames = []
        try:
            for _ in range(int(self.sample_rate * seconds / 1024)):
                frames.append(stream.read(1024, exception_on_overflow=False))
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(self.channels)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(b"".join(frames))
        return buf.getvalue()


def _pyaudio_available() -> bool:
    try:
        import pyaudio  # noqa: F401
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Transcription backends
# ---------------------------------------------------------------------------

@dataclass
class Transcriber:
    engine: str = "auto"          # auto | faster-whisper | whisper-cpp | vosk | ollama | openai-compatible
    model: str = "small"          # faster-whisper model size / ggml path / ollama tag / STT model id
    language: str = "en"
    base_url: str = ""            # for openai-compatible / ollama
    api_key: str = ""
    _fw_model: object = field(default=None, repr=False)

    def available_engines(self) -> list[str]:
        out = []
        try:
            import faster_whisper  # noqa: F401
            out.append("faster-whisper")
        except Exception:
            pass
        if shutil.which("whisper-cli") or shutil.which("whisper-cpp") or shutil.which("main"):
            out.append("whisper-cpp")
        try:
            import vosk  # noqa: F401
            out.append("vosk")
        except Exception:
            pass
        out.append("ollama")  # reachable check happens at call time
        out.append("openai-compatible")
        return out

    def _pick(self) -> str:
        if self.engine != "auto":
            return self.engine
        eng = self.available_engines()
        for preferred in ("faster-whisper", "whisper-cpp", "vosk", "ollama", "openai-compatible"):
            if preferred in eng:
                return preferred
        return "ollama"

    def transcribe(self, wav_bytes: bytes) -> str:
        engine = self._pick()
        try:
            if engine == "faster-whisper":
                return self._faster_whisper(wav_bytes)
            if engine == "whisper-cpp":
                return self._whisper_cpp(wav_bytes)
            if engine == "vosk":
                return self._vosk(wav_bytes)
            if engine == "ollama":
                return self._ollama(wav_bytes)
            return self._openai_compat(wav_bytes)
        except Exception as e:
            raise RuntimeError(f"transcription ({engine}) failed: {type(e).__name__}: {e}") from e

    # -- engines ----------------------------------------------------------
    def _faster_whisper(self, wav_bytes: bytes) -> str:
        from faster_whisper import WhisperModel

        if self._fw_model is None:
            self._fw_model = WhisperModel(self.model or "small", device="auto", compute_type="auto")
        tmp = f"/tmp/opendive-stt-{uuid.uuid4().hex}.wav"
        try:
            with open(tmp, "wb") as fh:
                fh.write(wav_bytes)
            segments, _info = self._fw_model.transcribe(tmp, language=self.language or None)
            return " ".join(s.text.strip() for s in segments).strip()
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def _whisper_cpp(self, wav_bytes: bytes) -> str:
        binary = shutil.which("whisper-cli") or shutil.which("whisper-cpp") or shutil.which("main")
        if not binary:
            raise RuntimeError("whisper.cpp binary not found (looked for whisper-cli, whisper-cpp, main)")
        model_path = self.model if os.path.exists(self.model or "") else ""
        if not model_path:
            raise RuntimeError(f"whisper.cpp needs a ggml model path (got model={self.model!r}); "
                               "download e.g. ggml-small.bin from https://huggingface.co/ggerganov/whisper.cpp")
        tmp = f"/tmp/opendive-stt-{uuid.uuid4().hex}.wav"
        out_base = tmp[:-4]
        try:
            with open(tmp, "wb") as fh:
                fh.write(wav_bytes)
            lang = self.language or "en"
            subprocess.run([binary, "-m", model_path, "-f", tmp, "-nt", "-l", lang, "-of", out_base],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120, check=False)
            txt = out_base + ".txt"
            if os.path.exists(txt):
                with open(txt, encoding="utf-8", errors="replace") as fh:
                    return fh.read().strip()
            return ""
        finally:
            for p in (tmp, out_base + ".txt"):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def _vosk(self, wav_bytes: bytes) -> str:
        import vosk

        model_path = os.environ.get("VOSK_MODEL_PATH", "")
        if not model_path or not os.path.isdir(model_path):
            raise RuntimeError("VOSK_MODEL_PATH must point at a vosk model dir "
                               "(https://alphacephei.com/vosk/models)")
        model = vosk.Model(model_path)
        rec = vosk.KaldiRecognizer(model, 16000)
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            while True:
                data = wf.readframes(4000)
                if not data:
                    break
                rec.AcceptWaveform(data)
        result = json.loads(rec.FinalResult())
        return (result.get("text") or "").strip()

    def _ollama(self, wav_bytes: bytes) -> str:
        import base64

        base = (self.base_url or os.environ.get("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        tag = self.model if self.model and self.model not in ("small", "base", "tiny", "medium", "large") else "lfm3-audio"
        prompt = ("Transcribe this audio exactly. Reply with only the transcript text, "
                  "nothing else.")
        payload = {
            "model": tag,
            "messages": [{
                "role": "user",
                "content": prompt,
                "images": [base64.b64encode(wav_bytes).decode("ascii")],
            }],
            "stream": False,
        }
        req = urllib.request.Request(f"{base}/api/chat", data=json.dumps(payload).encode(),
                                     method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return ((data.get("message") or {}).get("content") or "").strip()

    def _openai_compat(self, wav_bytes: bytes) -> str:
        base = (self.base_url or "https://api.openai.com/v1").rstrip("/")
        key = self.api_key or os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENDIVE_API_KEY", "")
        boundary = "----opendive" + uuid.uuid4().hex
        body = io.BytesIO()
        def field(name, value):
            body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())

        field("model", self.model if self.model not in ("small", "base", "tiny", "medium", "large") else "whisper-1")
        field("language", self.language or "en")
        body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"audio.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode())
        body.write(wav_bytes)
        body.write(f"\r\n--{boundary}--\r\n".encode())
        req = urllib.request.Request(f"{base}/audio/transcriptions", data=body.getvalue(), method="POST")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return (data.get("text") or "").strip()


# ---------------------------------------------------------------------------
# Session: push-to-talk + continuous dictation with wake word
# ---------------------------------------------------------------------------

@dataclass
class VoiceSession:
    """One listening session. Callbacks keep it GUI-free:

        on_transcript(text)      — every finalized utterance (goal text)
        on_wake()                — wake word heard, now recording a goal
        on_stop_requested()      — "stop" heard outside a wake window
        on_error(message)        — capture/transcription failure (actionable)
        on_level(0..1)           — mic level meter (approx, from WAV rms)
    """

    transcriber: Transcriber = field(default_factory=Transcriber)
    capture: AudioCapture = field(default_factory=AudioCapture)
    wake_words: tuple = WAKE_WORDS
    stop_words: tuple = STOP_WORDS
    window_seconds: float = 8.0       # length of one dictation chunk
    on_transcript: object = None
    on_wake: object = None
    on_stop_requested: object = None
    on_error: object = None
    on_level: object = None

    _listening: bool = field(default=False, repr=False)
    _ptt: bool = field(default=False, repr=False)
    _thread: object = field(default=None, repr=False)

    # -- push-to-talk -----------------------------------------------------
    def push_to_talk(self) -> str:
        """Record until `release()` (called from another thread) or the
        capture window ends, transcribe, fire callbacks, return text."""
        self._ptt = True
        try:
            wav = self.capture.record_seconds(self.window_seconds)
            self._level(wav)
            text = self.transcriber.transcribe(wav)
        except Exception as e:
            self._error(str(e))
            return ""
        finally:
            self._ptt = False
        if text:
            self._transcript(text)
        return text

    def release(self):
        self._ptt = False

    # -- continuous dictation ---------------------------------------------
    def start_continuous(self):
        if self._listening:
            return
        self._listening = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="opendive-voice")
        self._thread.start()

    def stop_continuous(self):
        self._listening = False

    @property
    def listening(self) -> bool:
        return bool(self._listening)

    def _loop(self):
        while self._listening:
            try:
                wav = self.capture.record_seconds(self.window_seconds)
            except Exception as e:
                self._error(str(e))
                time.sleep(2)
                continue
            self._level(wav)
            try:
                text = self.transcriber.transcribe(wav)
            except Exception as e:
                self._error(str(e))
                continue
            if not text:
                continue
            low = text.lower()
            if any(w in low for w in self.stop_words) and not self._wake_in(low):
                if self.on_stop_requested:
                    self.on_stop_requested()
                continue
            if self._wake_in(low):
                goal = re.sub(r".*?(?:" + "|".join(re.escape(w) for w in self.wake_words) + r")\s*",
                              "", low, count=1, flags=re.I).strip()
                if self.on_wake:
                    self.on_wake()
                if goal:
                    self._transcript(text if not goal else _original_case(text, goal))
                continue
            # plain dictation chunk (no wake word): only surface it if the
            # caller opted into bare dictation via wake_words=().
            if not self.wake_words:
                self._transcript(text)

    def _wake_in(self, low: str) -> bool:
        return any(w in low for w in self.wake_words)

    # -- callbacks ----------------------------------------------------------
    def _transcript(self, text):
        if self.on_transcript:
            self.on_transcript(text)

    def _error(self, msg):
        if self.on_error:
            self.on_error(msg)

    def _level(self, wav_bytes: bytes):
        if not self.on_level:
            return
        try:
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                frames = wf.readframes(wf.getnframes())
            if not frames:
                return
            import array
            samples = array.array("h")
            samples.frombytes(frames[: len(frames) - (len(frames) % 2)])
            if not samples:
                return
            rms = (sum(s * s for s in samples) / len(samples)) ** 0.5
            self.on_level(min(1.0, rms / 32768.0 * 4))
        except Exception:
            pass


def _original_case(full_text: str, goal_low: str) -> str:
    """Best-effort: return the part of the original transcript after the
    wake word, preserving the speaker's casing."""
    low = full_text.lower()
    for w in WAKE_WORDS:
        idx = low.find(w)
        if idx >= 0:
            return full_text[idx + len(w):].strip(" ,.:;")
    return goal_low


def voice_status() -> dict:
    """What voice can do on this machine right now (for doctor/UI)."""
    cap = AudioCapture()
    tr = Transcriber()
    engines = tr.available_engines()
    return {
        "capture_available": cap.available(),
        " recorder": (shutil.which("ffmpeg") or shutil.which("sox")
                     or shutil.which("arecord") or shutil.which("pw-record")
                     or ("pyaudio" if _pyaudio_available() else None)),
        "engines": engines,
        "preferred_engine": tr._pick(),
        "local_first": True,
        "note": "Install local STT: pip install 'opendive[voice]' (faster-whisper + sounddevice) "
                "or set base_url to a local whisper server.",
    }
