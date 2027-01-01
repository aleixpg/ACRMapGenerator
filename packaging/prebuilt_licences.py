"""LICENCES.txt of the finished builder tools (packaging/prebuilt.ps1): every Rust crate and NuGet package compiled into
them, with its version, licence, where its source is, and the licence texts it ships.

Usage: prebuilt_licences.py <out> --cargo <cargo metadata .json>... --nuget <project.assets.json>..."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULE = "-" * 100
TEXTS = re.compile(r"^(licen[cs]e|copying|copyright|notice|unlicense)", re.I)


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n").strip()


def texts(folder: Path) -> list[str]:
    return [read(f) for f in sorted(folder.iterdir()) if f.is_file() and TEXTS.match(f.name)]


def crates(files: list[Path]) -> dict[str, tuple[str, str, list[str]]]:
    out = {}
    for file in files:
        d = json.loads(file.read_text(encoding="utf-8-sig"))
        used = {n["id"] for n in d["resolve"]["nodes"]}
        for p in d["packages"]:
            if p["id"] not in used or p["name"] == "acr-mappings":  # ours (builder/)
                continue
            folder = Path(p["manifest_path"]).parent
            found = texts(folder)
            if not found and not (p["source"] or "").startswith("registry"):  # a workspace's: at its root
                found = next((t for up in list(folder.parents)[:3] if (t := texts(up))), [])
            where = p["repository"] or p["source"] or ""
            if (p["source"] or "").startswith("registry"):
                where = f"https://crates.io/crates/{p['name']}/{p['version']} {where}".strip()
            who = (
                f"  Authors: {', '.join(re.sub(r' *<[^>]*>', '', who) for who in p['authors'])}" if p["authors"] else ""
            )
            licence = p["license"] or f"see {p['license_file'] or 'its text below'}"
            out[f"{p['name']} {p['version']}"] = (licence, where + who, found)
    return out


def packages(files: list[Path]) -> dict[str, tuple[str, str, list[str]]]:
    out = {}
    for file in files:
        d = json.loads(file.read_text(encoding="utf-8-sig"))
        roots = [Path(r) for r in d["packageFolders"]]
        for key, lib in d["libraries"].items():
            if lib["type"] != "package":
                continue
            folder = next(r / lib["path"] for r in roots if (r / lib["path"]).is_dir())
            spec = read(next(folder.glob("*.nuspec")))

            def tag(name: str, spec: str = spec) -> str:
                m = re.search(rf"<{name}[^>]*>([^<]*)</{name}>", spec)
                return m.group(1).strip() if m else ""

            licence = tag("license") if 'type="expression"' in spec else tag("license") or tag("licenseUrl")
            who = tag("copyright") or f"Authors: {tag('authors')}"
            repo = re.search(r'<repository[^>]*url="([^"]+)"', spec)
            where = tag("projectUrl") or (repo.group(1) if repo else f"https://www.nuget.org/packages/{key}")
            out[key.replace("/", " ")] = (licence, f"{where}  {who}", texts(folder))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--cargo", type=Path, nargs="+", default=[])
    ap.add_argument("--nuget", type=Path, nargs="+", default=[])
    a = ap.parse_args()
    groups = [
        ("Compiled into bin\\retoc.exe and bin\\acr-mappings.exe (Rust crates)", crates(a.cargo)),
        (
            "Inside acr-ref.exe, acr-additive.exe, acr-play.exe, acr-textures.exe and codriver-voice.exe (NuGet packages)",
            packages(a.nuget),
        ),
    ]
    parts = [
        "The builder's tools that come finished with ACR Map Generator, and what is compiled into them.\n"
        "acr-ref, acr-additive, acr-play, acr-textures, acr-mappings: from builder\\ (MIT OR Apache-2.0); codriver-voice: from tools\\.\n"
        "retoc: https://github.com/trumank/retoc, a program of its own, built unchanged (MIT, its text is below).\n"
        "dotnet\\: Microsoft's .NET runtime, unchanged; its terms are in dotnet\\LICENSE.txt and dotnet\\ThirdPartyNotices.txt,\n"
        "and apply to your use of it. No Oodle and nothing of the game is included.\n"
        "The source of every component is at the address in its line, in the version named, unchanged."
    ]
    seen: dict[str, int] = {}  # the same text once
    for title, items in groups:
        lines = [f"{RULE}\n{title}\n{RULE}"]
        for name, (licence, where, found) in sorted(items.items(), key=lambda kv: kv[0].lower()):
            refs = [f"[{seen.setdefault(t, len(seen) + 1)}]" for t in found]
            lines.append(f"{name}: {licence}  {where}" + (f"  Texts: {' '.join(refs)}" if refs else ""))
        parts.append("\n".join(lines))
    parts.append(f"{RULE}\nCUE4Parse's NOTICE\n{RULE}\n{read(HERE / 'CUE4Parse-NOTICE.txt')}")
    parts += [f"{RULE}\n[{n}]\n{RULE}\n{text}" for text, n in seen.items()]
    a.out.write_text("\n\n".join(parts) + "\n", encoding="utf-8", newline="\r\n")
    none = [n for _, items in groups for n, (licence, _, _) in items.items() if not licence]
    if none:
        raise SystemExit(f"no licence found for {', '.join(none)}")


if __name__ == "__main__":
    main()
