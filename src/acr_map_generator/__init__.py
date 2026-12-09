"""ACR Map Generator: build rally stages for Assetto Corsa Rally from open geodata."""


def _text_out() -> None:
    """Names like "ČÚZK" or "Maa- ja Ruumiamet" printed whatever the console's code page: redirected to a file or a
    pipe (where Windows would write cp1252 and stop on such a letter) the output is UTF-8; on a console a letter it
    cannot show becomes "?" instead of an error."""
    import sys

    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        if stream.isatty():
            stream.reconfigure(errors="replace")
        else:
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    from .cli import main as _main

    _text_out()
    _main()
