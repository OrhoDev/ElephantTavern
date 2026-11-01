"""Speech on this server. The browser only plays the audio that comes back.

System uses Windows speech. ElevenLabs and OpenAI are called with keys that
stay in the server .env. Auto-read is off until the settings say otherwise.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from engine.paths import data_root

PROVIDERS = ("system", "elevenlabs", "openai")
SPANS = ("both", "speech", "narration")
OPENAI_VOICES = ("alloy", "echo", "fable", "onyx", "nova", "shimmer")
_QUOTE_RE = re.compile(r"[\"“]([^\"”]{1,400})[\"”]")


def _settings_path() -> Path:
    return data_root() / "tts_settings.json"


def default_settings() -> Dict[str, Any]:
    return {
        "provider": "system",
        "spans": "both",
        "auto_read": False,
        "narrator_voice": "",
        "character_voice": "",
        "character_voices": {},
    }


def _voice_map(raw: Any) -> Dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, str] = {}
    for name, voice in raw.items():
        key = str(name or "").strip()[:80]
        val = str(voice or "").strip()[:80]
        if not key or not val:
            continue
        out[key] = val
        if len(out) >= 48:
            break
    return out


def load_settings() -> Dict[str, Any]:
    data = default_settings()
    path = _settings_path()
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        if isinstance(raw, dict):
            data.update({k: raw.get(k, data[k]) for k in data})
    if data["provider"] not in PROVIDERS:
        data["provider"] = "system"
    if data["spans"] not in SPANS:
        data["spans"] = "both"
    data["auto_read"] = bool(data.get("auto_read"))
    data["narrator_voice"] = str(data.get("narrator_voice") or "")[:80]
    data["character_voice"] = str(data.get("character_voice") or "")[:80]
    data["character_voices"] = _voice_map(data.get("character_voices"))
    return data


def save_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    current = load_settings()
    for key in ("provider", "spans", "auto_read", "narrator_voice", "character_voice", "character_voices"):
        if key in patch and patch[key] is not None:
            current[key] = patch[key]
    if current["provider"] not in PROVIDERS:
        current["provider"] = "system"
    if current["spans"] not in SPANS:
        current["spans"] = "both"
    current["auto_read"] = bool(current.get("auto_read"))
    current["narrator_voice"] = str(current.get("narrator_voice") or "")[:80]
    current["character_voice"] = str(current.get("character_voice") or "")[:80]
    current["character_voices"] = _voice_map(current.get("character_voices"))
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current


def public_settings() -> Dict[str, Any]:
    from engine.keys import get_key

    data = load_settings()
    data["elevenlabs_configured"] = bool(get_key("ELEVENLABS_API_KEY"))
    data["openai_configured"] = bool(get_key("OPENAI_API_KEY"))
    data["openai_voices"] = list(OPENAI_VOICES)
    return data


def text_for_span(text: str, spans: str) -> str:
    raw = str(text or "").strip()
    if not raw or spans == "both":
        return raw
    quotes = [m.group(1).strip() for m in _QUOTE_RE.finditer(raw) if m.group(1).strip()]
    if spans == "speech":
        return " ".join(quotes)
    spoken = _QUOTE_RE.sub(" ", raw)
    return re.sub(r"\s+", " ", spoken).strip()


def _system_voices() -> List[str]:
    if os.name != "nt":
        return []
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() "
        "| ForEach-Object { $_.VoiceInfo.Name }"
    )
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.strip() for line in (done.stdout or "").splitlines() if line.strip()]


def list_voices(provider: str) -> List[str]:
    name = provider if provider in PROVIDERS else load_settings()["provider"]
    if name == "openai":
        return list(OPENAI_VOICES)
    if name == "system":
        return _system_voices()
    return _elevenlabs_voices()


def _elevenlabs_voices() -> List[str]:
    from engine.keys import get_key
    import urllib.request

    key = get_key("ELEVENLABS_API_KEY")
    if not key:
        return []
    req = urllib.request.Request(
        "https://api.elevenlabs.io/v1/voices",
        headers={"xi-api-key": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []
    voices = payload.get("voices") if isinstance(payload, dict) else None
    if not isinstance(voices, list):
        return []
    out = []
    for row in voices:
        if isinstance(row, dict) and row.get("voice_id"):
            label = str(row.get("name") or row["voice_id"])
            out.append(f"{label}|{row['voice_id']}")
    return out


def escape_ssml_text(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def escape_ssml_voice(name: str) -> str:
    cleaned = "".join(ch for ch in str(name or "") if ch not in '<>"&')
    return cleaned.strip()[:80]


def coalesce_segments(parts: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for text, voice in parts:
        spoken = str(text or "").strip()
        chosen = str(voice or "").strip()
        if not spoken:
            continue
        if out and out[-1][1] == chosen:
            out[-1] = (f"{out[-1][0]} {spoken}", chosen)
        else:
            out.append((spoken, chosen))
    return out


def ssml_for_segments(parts: List[Tuple[str, str]]) -> str:
    """One utterance. A voice change is a short breath, not a new speech process."""
    chunks: List[str] = []
    last = None
    for text, voice in coalesce_segments(parts):
        name = escape_ssml_voice(voice)
        if chunks and name != last:
            chunks.append('<break time="200ms"/>')
        body = escape_ssml_text(text)
        chunks.append(f'<voice name="{name}">{body}</voice>' if name else body)
        last = name
    inner = "".join(chunks)
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">'
        f"{inner}</speak>"
    )


def _speak_system(text: str, voice: str) -> Tuple[bytes, str]:
    if os.name != "nt":
        raise RuntimeError("System voice is the Windows speech engine.")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "line.txt"
        wav = Path(tmp) / "line.wav"
        src.write_text(text, encoding="utf-8")
        script = r"""
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($env:ET_TTS_VOICE) {
  try { $synth.SelectVoice($env:ET_TTS_VOICE) } catch {}
}
$synth.SetOutputToWaveFile($env:ET_TTS_OUT)
$synth.Speak((Get-Content -Raw -Encoding UTF8 $env:ET_TTS_IN))
$synth.Dispose()
"""
        env = os.environ.copy()
        env["ET_TTS_IN"] = str(src)
        env["ET_TTS_OUT"] = str(wav)
        env["ET_TTS_VOICE"] = voice or ""
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            env=env,
        )
        if done.returncode != 0 or not wav.is_file():
            detail = (done.stderr or done.stdout or "Windows speech failed").strip()
            raise RuntimeError(detail[:300])
        return wav.read_bytes(), "audio/wav"


def _speak_system_ssml(parts: List[Tuple[str, str]]) -> Tuple[bytes, str]:
    if os.name != "nt":
        raise RuntimeError("System voice is the Windows speech engine.")
    if not coalesce_segments(parts):
        raise RuntimeError("Nothing to speak.")
    ssml = ssml_for_segments(parts)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "line.ssml"
        wav = Path(tmp) / "line.wav"
        src.write_text(ssml, encoding="utf-8")
        script = r"""
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SetOutputToWaveFile($env:ET_TTS_OUT)
$synth.SpeakSsml((Get-Content -Raw -Encoding UTF8 $env:ET_TTS_IN))
$synth.Dispose()
"""
        env = os.environ.copy()
        env["ET_TTS_IN"] = str(src)
        env["ET_TTS_OUT"] = str(wav)
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
            env=env,
        )
        if done.returncode != 0 or not wav.is_file():
            detail = (done.stderr or done.stdout or "Windows speech failed").strip()
            raise RuntimeError(detail[:300])
        return wav.read_bytes(), "audio/wav"


def _speak_openai(text: str, voice: str) -> Tuple[bytes, str]:
    from engine.keys import get_key
    import urllib.request

    key = get_key("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OpenAI key is not set.")
    chosen = voice if voice in OPENAI_VOICES else "alloy"
    body = json.dumps({"model": "tts-1", "voice": chosen, "input": text[:4000]}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.openai.com/v1/audio/speech",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read(), "audio/mpeg"
    except Exception as ex:
        raise RuntimeError(f"OpenAI speech failed: {ex}") from ex


def _speak_elevenlabs(text: str, voice: str) -> Tuple[bytes, str]:
    from engine.keys import get_key
    import urllib.request

    key = get_key("ELEVENLABS_API_KEY")
    if not key:
        raise RuntimeError("ElevenLabs key is not set.")
    voice_id = voice.split("|")[-1].strip() if voice else ""
    if not voice_id:
        voices = _elevenlabs_voices()
        if not voices:
            raise RuntimeError("No ElevenLabs voices for that key.")
        voice_id = voices[0].split("|")[-1]
    body = json.dumps({"text": text[:4000], "model_id": "eleven_multilingual_v2"}).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
        data=body,
        headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read(), "audio/mpeg"
    except Exception as ex:
        raise RuntimeError(f"ElevenLabs speech failed: {ex}") from ex


def synthesize(text: str, *, voice: str = "", provider: str = "", verbatim: bool = False) -> Tuple[bytes, str]:
    settings = load_settings()
    name = provider if provider in PROVIDERS else settings["provider"]
    spoken = str(text or "").strip() if verbatim else text_for_span(text, settings["spans"])
    if not spoken:
        raise RuntimeError("Nothing to speak for that span.")
    chosen = voice or settings["narrator_voice"]
    if name == "openai":
        return _speak_openai(spoken, chosen)
    if name == "elevenlabs":
        return _speak_elevenlabs(spoken, chosen)
    return _speak_system(spoken, chosen)


def synthesize_sequence(parts: List[Tuple[str, str]], *, provider: str = "") -> Tuple[bytes, str]:
    """Speak a reply as one clip so a voice change does not wait on a new process."""
    settings = load_settings()
    name = provider if provider in PROVIDERS else settings["provider"]
    cleaned = coalesce_segments(parts)
    if not cleaned:
        raise RuntimeError("Nothing to speak.")
    if name != "system":
        raise RuntimeError("One-pass voice changes use the Windows voice.")
    return _speak_system_ssml(cleaned)
