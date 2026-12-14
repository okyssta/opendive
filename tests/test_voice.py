"""Voice tests — fakes only: no mic, no models, no network."""
import io
import sys
import time
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opendive.app import AppController
from opendive.voice import AudioCapture, Transcriber, VoiceSession, voice_status


def _silent_wav(seconds: float = 0.2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


class FakeCapture:
    def __init__(self, wav: bytes | None = None):
        self.wav = wav or _silent_wav()

    def record_seconds(self, seconds: float = 5.0) -> bytes:
        return self.wav


class FakeTranscriber:
    def __init__(self, texts):
        self.texts = list(texts)
        self.calls = 0

    def transcribe(self, wav_bytes: bytes) -> str:
        self.calls += 1
        return self.texts.pop(0) if self.texts else ""


class TestVoiceSession(unittest.TestCase):
    def test_push_to_talk_returns_transcript_and_fires_callback(self):
        heard = []
        session = VoiceSession(transcriber=FakeTranscriber(["open mail please"]),
                               capture=FakeCapture(),
                               on_transcript=heard.append)
        text = session.push_to_talk()
        self.assertEqual(text, "open mail please")
        self.assertEqual(heard, ["open mail please"])

    def test_continuous_wake_word_routes_goal_only(self):
        heard, wakes = [], []
        session = VoiceSession(
            transcriber=FakeTranscriber(["just chatting", "hey dive open mail and draft"]),
            capture=FakeCapture(), window_seconds=0.05,
            on_transcript=heard.append, on_wake=lambda: wakes.append(True))
        session.start_continuous()
        deadline = time.time() + 5
        while time.time() < deadline and not heard:
            time.sleep(0.05)
        session.stop_continuous()
        self.assertTrue(wakes, "wake word should fire")
        self.assertEqual(len(heard), 1)
        self.assertIn("open mail", heard[0].lower())
        self.assertNotIn("chatting", heard[0].lower())

    def test_continuous_stop_word_fires_stop(self):
        stops = []
        session = VoiceSession(
            transcriber=FakeTranscriber(["stop"]),
            capture=FakeCapture(), window_seconds=0.05,
            on_stop_requested=lambda: stops.append(True))
        session.start_continuous()
        deadline = time.time() + 5
        while time.time() < deadline and not stops:
            time.sleep(0.05)
        session.stop_continuous()
        self.assertTrue(stops)

    def test_transcription_error_is_reported_not_raised(self):
        errors = []

        class Boom:
            def transcribe(self, wav):
                raise RuntimeError("engine exploded")

        session = VoiceSession(transcriber=Boom(), capture=FakeCapture(),
                               on_error=errors.append)
        self.assertEqual(session.push_to_talk(), "")
        self.assertTrue(any("exploded" in e for e in errors))


class TestControllerVoice(unittest.TestCase):
    def test_push_to_talk_fills_goal(self):
        fake = VoiceSession(transcriber=FakeTranscriber(["type hello and save it"]),
                            capture=FakeCapture())
        fake.on_transcript = None  # controller wires its own in real use
        c = AppController(voice_session=fake)
        # controller's session callback path:
        fake.on_transcript = c._on_voice_transcript
        text = c.push_to_talk()
        self.assertEqual(text, "type hello and save it")
        self.assertEqual(c.state.goal, "type hello and save it")
        self.assertEqual(c.state.last_transcript, "type hello and save it")

    def test_voice_status_shape(self):
        st = voice_status()
        self.assertIn("capture_available", st)
        self.assertIn("engines", st)
        self.assertIn("preferred_engine", st)


class TestTranscriberPick(unittest.TestCase):
    def test_auto_prefers_local_engines(self):
        tr = Transcriber(engine="auto")
        pick = tr._pick()
        self.assertIn(pick, ("faster-whisper", "whisper-cpp", "vosk", "ollama", "openai-compatible"))
        # ollama/openai-compatible are always listed as fallbacks; a local
        # engine must win when present.
        engines = tr.available_engines()
        if "faster-whisper" in engines:
            self.assertEqual(pick, "faster-whisper")

    def test_capture_unavailable_is_actionable(self):
        cap = AudioCapture()
        # This host has ffmpeg but no mic device; recording may return
        # empty/short audio rather than raise. Only assert no crash on
        # the availability probe itself.
        self.assertIsInstance(cap.available(), bool)


if __name__ == "__main__":
    unittest.main(verbosity=2)
