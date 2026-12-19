#!/usr/bin/env python3
"""Write a structured, ingest-shaped report.md to the working directory.

Deterministic sections (frontmatter, pacing numbers, transcript) are filled
by this script. Narrative sections (TL;DR, entities, concepts, etc.) are
emitted as `<!-- pending Claude fill: <hint> -->` markers so Claude (the
orchestrator) knows exactly what to write before offering ingest.

The report is filed as a source note in the vault and ingested by the vault's
own Ingest op (`$VAULT_DIR/CLAUDE.md`): entities and concepts become Title Case
[[wikilinks]], not separate pages.
"""
from __future__ import annotations

import datetime as _dt
import json
import sys
from pathlib import Path


TRANSCRIPT_NAME = "transcript.txt"


def _pending(hint: str) -> str:
    return f"<!-- pending Claude fill: {hint} -->"


def _fmt_time(seconds: float) -> str:
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _yaml_list(items: list[str]) -> str:
    if not items:
        return "[]"
    return "[" + ", ".join(items) + "]"


def _visual_sections(hook: dict, pacing: dict) -> list[str]:
    """Hook microscope + Editorial profile; only for full (video) mode."""
    lines = ["## Hook microscope (0-10s)", ""]
    if not hook.get("ran"):
        lines.append(f"_Skipped: {hook.get('skipped_reason', 'n/a')}._")
    else:
        lines.append(f"- Frames: {len(hook.get('frames', []))} at 2 fps")
        words = hook.get("words", [])
        if words:
            lines += [f"- Word-level transcript ({len(words)} words):", "", "```"]
            lines += [f"  [{w['start']:6.2f}s] {w['word']}" for w in words]
            lines.append("```")
        lines.append("")
        lines.append(_pending(
            "Frame-by-frame interpretation: what visual change happens at each "
            "0.5s tick, aligned to what's being said. Identify the hook pattern "
            "(question, contrarian claim, in-medias-res, demo-first, etc.)."
        ))
    lines += ["", "## Editorial profile", ""]
    if pacing.get("shot_count", 0) > 0:
        lines.append(f"- Shots: {pacing['shot_count']}")
        lines.append(f"- Cuts/min: {pacing['cuts_per_minute']}")
        lines.append(f"- Mean shot length: {pacing['mean_shot_length']}s")
        lines.append(f"- Median shot length: {pacing['median_shot_length']}s")
        lines.append("- Talking-head ratio: n/a (opencv not installed)")
    else:
        lines.append("_No scene-change data — likely a static/screen-recorded source._")
    lines.append("")
    lines.append(_pending(
        "One-line style fingerprint: e.g. 'Tight Fireship-style cuts, B-roll-heavy, "
        "no on-screen text.' Inferred from pacing numbers + hero frames."
    ))
    lines.append("")
    return lines


def write_report(
    out_path: Path,
    source: str,
    title: str,
    duration_seconds: float,
    intent: str,
    transcript_segments: list[dict],
    transcript_source: str | None,
    all_frames: list[dict],
    hero_frames: list[dict],
    pacing: dict,
    hook: dict,
    watched_at: _dt.datetime | None = None,
    transcript_only: bool = False,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    watched_at = watched_at or _dt.datetime.now().astimezone()

    hero_names = [Path(f["path"]).name for f in hero_frames]
    lines: list[str] = []

    lines.append("---")
    lines.append(f"source: {source}")
    lines.append(f"title: {title}")
    lines.append("type: watch-report")
    lines.append(f"duration: {_fmt_time(duration_seconds)}")
    lines.append(f"watched_at: {watched_at.isoformat()}")
    lines.append(f"intent: {intent or '(none)'}")
    if not transcript_only:
        lines.append(f"hero_frames: {_yaml_list(hero_names)}")
    lines.append(f"transcript_source: {transcript_source or 'none'}")
    lines.append(f"date: {watched_at.date().isoformat()}")
    lines.append("---")
    lines.append("")

    lines.append(f"# {title}")
    lines.append("")

    lines.append("## TL;DR")
    lines.append("")
    lines.append(_pending(
        f"3-5 bullets, 80 words in total, through the lens of: '{intent or 'general summary'}'"
    ))
    lines.append("")

    lines.append("## Key moments")
    lines.append("")
    lines.append(_pending(
        "5-10 bullets in `- **[MM:SS] <label>** — <description>` format, 15 words each. "
        "Cite hero_frames or other frames by filename when useful."
    ))
    lines.append("")

    if not transcript_only:
        lines.extend(_visual_sections(hook, pacing))

    lines.append("## Quotable moments")
    lines.append("")
    lines.append(_pending(
        "Top 3-5 quotable lines pulled from the transcript, each with [MM:SS]. "
        "Prefer punchy, standalone-comprehensible lines."
    ))
    lines.append("")

    lines.append("## Entities mentioned")
    lines.append("")
    lines.append("- People: " + _pending("comma-separated, Title Case [[wikilinks]]"))
    lines.append("- Companies: " + _pending("comma-separated"))
    lines.append("- Tools / products: " + _pending("comma-separated"))
    lines.append("- Places: " + _pending("comma-separated, or omit if none"))
    lines.append("")

    lines.append("## Concepts surfaced")
    lines.append("")
    lines.append(_pending(
        "List of concept: one-line gist. Frameworks, mental models, named "
        "patterns, as Title Case [[wikilinks]]."
    ))
    lines.append("")

    # The transcript is its own file: it was 85% of the vault's watch reports (2026-12-19).
    lines.append("## Transcript")
    lines.append("")
    if transcript_segments:
        body = "\n".join(f"[{_fmt_time(seg.get('start', 0))}] {seg.get('text', '').strip()}"
                         for seg in transcript_segments)
        (out_path.parent / TRANSCRIPT_NAME).write_text(body + "\n", encoding="utf-8")
        lines.append(f"[{TRANSCRIPT_NAME}](./{TRANSCRIPT_NAME}) (source: {transcript_source or 'unknown'})")
    else:
        lines.append("_No transcript available._")
    lines.append("")

    if not transcript_only:
        lines.append("## All frames")
        lines.append("")
        lines.append(f"_Total: {len(all_frames)}. Hero frames flagged with star._")
        lines.append("")
        hero_paths = {f["path"] for f in hero_frames}
        for f in all_frames:
            marker = "* " if f["path"] in hero_paths else "  "
            lines.append(f"{marker}`{f['path']}` (t={_fmt_time(f['timestamp_seconds'])})")
        lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: report.py <kwargs.json> [<out.md>]", file=sys.stderr)
        raise SystemExit(2)
    payload = json.loads(Path(sys.argv[1]).read_text())
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("report.md")
    write_report(out_path=out, **payload)
    print(str(out.resolve()))
