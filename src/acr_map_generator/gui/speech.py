"""The co-driver's voice in the 3D drive (step 3): the calls read aloud with the system's speech (Windows: the SAPI
voices through System.Speech, which pythonnet, pywebview's own bridge there, loads). The page's own speech
(speechSynthesis) is not dependable in WebView2, so the page asks here first."""

from __future__ import annotations

import sys

_ASSEMBLY = "System.Speech, Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35"
LEAD_MS = 350  # silence before a call when nothing is being read (the audio device wakes up on it)
_synth = None  # SpeechSynthesizer, made on first use
_failed: str | None = None


def _synthesizer():
    global _synth, _failed
    if _synth is not None or _failed:
        return _synth
    if sys.platform != "win32":
        _failed = "speech: Windows only"
        return None
    try:
        import clr  # pythonnet

        clr.AddReference(_ASSEMBLY)
        from System.Speech.Synthesis import SpeechSynthesizer  # type: ignore[import-not-found]

        s = SpeechSynthesizer()
        s.SetOutputToDefaultAudioDevice()
        # an English voice: British first (rally English), else any
        voices = [v.VoiceInfo for v in s.GetInstalledVoices() if v.Enabled]
        for want in ("en-GB", "en-"):
            pick = next((v for v in voices if str(v.Culture).startswith(want)), None)
            if pick is not None:
                s.SelectVoice(pick.Name)
                break
        s.Rate = 2  # -10 .. 10: a co-driver reads briskly
        _synth = s
    except Exception as e:  # noqa: BLE001 - no voice: the page falls back to its own speech
        _failed = f"speech: {e}"
    return _synth


def voices() -> list[dict]:
    """The system's voices: [{name, lang}] (empty without speech)."""
    s = _synthesizer()
    if s is None:
        return []
    return [{"name": v.VoiceInfo.Name, "lang": str(v.VoiceInfo.Culture)} for v in s.GetInstalledVoices() if v.Enabled]


def speak(text: str, voice: str | None = None) -> dict:
    """Read text aloud (queued after what is being read), with a voice by name if given. {ok, voice} or
    {ok: False, error}."""
    s = _synthesizer()
    if s is None:
        return {"ok": False, "error": _failed}
    if voice and voice != s.Voice.Name:
        try:
            s.SelectVoice(voice)
        except Exception as e:  # noqa: BLE001 - a voice gone since
            return {"ok": False, "error": f"speech: {e}"}
    from System import TimeSpan  # type: ignore[import-not-found]
    from System.Speech.Synthesis import PromptBuilder  # type: ignore[import-not-found]

    p = PromptBuilder()
    if str(s.State) == "Ready":
        # silent first: an audio device that sleeps between sounds (Bluetooth, HDMI, power saving) wakes up on the
        # silence, not on the first word. Not needed while it is reading already
        p.AppendBreak(TimeSpan.FromMilliseconds(LEAD_MS))
    p.AppendText(str(text))
    s.SpeakAsync(p)
    return {"ok": True, "voice": s.Voice.Name}


def stop() -> None:
    """Stop reading (the drive paused)."""
    if _synth is not None:
        _synth.SpeakAsyncCancelAll()
