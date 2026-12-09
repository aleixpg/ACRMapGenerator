import io
import sys

from acr_map_generator import _text_out


def test_a_name_with_letters_outside_the_code_page_prints_when_redirected(monkeypatch):
    # Windows writes a redirected stdout in cp1252, which has no "Č" (ČÚZK, Czechia's orthophoto)
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    _text_out()
    print("ČÚZK orthophoto")
    out.flush()
    assert raw.getvalue().decode("utf-8").rstrip() == "ČÚZK orthophoto"  # \r\n on Windows
