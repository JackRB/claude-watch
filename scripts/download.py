#!/usr/bin/env python3
"""Download a video via yt-dlp, or resolve a local file path.

Also fetches subtitles (manual first, then auto-generated) in VTT format so
transcribe.py can parse them without needing Whisper.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse


VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".flv", ".wmv"}


def is_url(source: str) -> bool:
    if source.startswith("-"):
        return False
    parsed = urlparse(source)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def resolve_local(path: str) -> dict:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise SystemExit(f"File not found: {p}")
    if p.suffix.lower() not in VIDEO_EXTS:
        print(
            f"[watch] warning: {p.suffix} is not a known video extension, proceeding anyway",
            file=sys.stderr,
        )
    return {
        "video_path": str(p),
        "subtitle_path": None,
        "info": {"title": p.name, "url": str(p)},
        "downloaded": False,
    }


def _pick_subtitle(out_dir: Path) -> Path | None:
    candidates = sorted(out_dir.glob("video*.vtt"))
    if not candidates:
        return None
    preferred = [c for c in candidates if ".en" in c.name]
    return preferred[0] if preferred else candidates[0]


def _pick_video(out_dir: Path) -> Path | None:
    for ext in (".mp4", ".mkv", ".webm", ".mov"):
        for candidate in out_dir.glob(f"video*{ext}"):
            return candidate
    for candidate in out_dir.glob("video.*"):
        if candidate.suffix.lower() in VIDEO_EXTS:
            return candidate
    return None


def failure_hint(stderr: str) -> str:
    """One actionable next step for a failed yt-dlp run (from upstream v0.3.0)."""
    lower = stderr.lower()
    if any(s in lower for s in ("sign in", "login required", "authentication required", "not a bot")):
        return "Hint: this source needs authentication; pass cookies to yt-dlp if you have access."
    if "429" in lower or "too many requests" in lower:
        return "Hint: the site is rate limiting; wait before retrying."
    if re.search(r"\b403\b", lower) or "forbidden" in lower:
        # Sites routinely break older yt-dlp releases with 403s.
        return (
            f"Hint: HTTP 403 usually means yt-dlp is out of date. Update it "
            f"(`{sys.executable} -m pip install -U yt-dlp`, or `winget upgrade yt-dlp` / "
            "`brew upgrade yt-dlp` for those installs) and retry once."
        )
    return "Hint: check the yt-dlp error above; updating yt-dlp fixes most site breakage."


def _read_info(out_dir: Path, url: str) -> dict:
    info_path = out_dir / "video.info.json"
    if not info_path.exists():
        return {"url": url}
    try:
        raw = json.loads(info_path.read_text(encoding="utf-8"))
        return {
            "title": raw.get("title"),
            "uploader": raw.get("uploader") or raw.get("channel"),
            "duration": raw.get("duration"),
            "url": raw.get("webpage_url") or url,
        }
    except Exception as exc:
        print(f"[watch] info.json parse failed: {exc}", file=sys.stderr)
        return {"url": url}


def download_subs_only(url: str, out_dir: Path) -> dict:
    """Transcript mode: captions + metadata only, no video. video_path is None."""
    if shutil.which("yt-dlp") is None:
        raise SystemExit("yt-dlp is not installed.")
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        "yt-dlp", "--skip-download", "--write-info-json",
        "--write-subs", "--write-auto-subs",
        "--sub-langs", "en,en-US,en-GB,en-orig",
        "--sub-format", "vtt", "--convert-subs", "vtt",
        "--no-playlist", "--ignore-errors",
        "-o", str(out_dir / "video.%(ext)s"), "--", url,
    ]
    result = subprocess.run(
        cmd, stdout=sys.stderr, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    if result.stderr:
        sys.stderr.write(result.stderr)
    if not (out_dir / "video.info.json").exists():
        raise SystemExit(
            f"yt-dlp could not read {url} (exit {result.returncode}).\n"
            + failure_hint(result.stderr or "")
        )
    subtitle = _pick_subtitle(out_dir)
    return {
        "video_path": None,
        "subtitle_path": str(subtitle) if subtitle else None,
        "info": _read_info(out_dir, url),
        "downloaded": False,
    }


def download_audio(url: str, out_dir: Path) -> str:
    """Transcript mode with no captions: fetch audio only, for Whisper."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = ["yt-dlp", "-f", "ba/b", "--no-playlist", "-o", str(out_dir / "audio.%(ext)s"), "--", url]
    result = subprocess.run(
        cmd, stdout=sys.stderr, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    found = sorted(p for p in out_dir.glob("audio.*") if p.suffix != ".part")
    if not found:
        raise SystemExit(
            f"yt-dlp did not produce an audio file (exit {result.returncode}).\n"
            + failure_hint(result.stderr or "")
        )
    return str(found[0])


def download_url(url: str, out_dir: Path) -> dict:
    if shutil.which("yt-dlp") is None:
        raise SystemExit("yt-dlp is not installed. Install with: brew install yt-dlp")

    out_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(out_dir / "video.%(ext)s")

    cmd = [
        "yt-dlp",
        "-N", "8",
        "-f", "bv*[height<=720]+ba/b[height<=720]/bv+ba/b",
        "--merge-output-format", "mp4",
        "--write-info-json",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs", "en,en-US,en-GB,en-orig",
        "--sub-format", "vtt",
        "--convert-subs", "vtt",
        "--no-playlist",
        "--ignore-errors",
        "-o", output_template,
        "--",
        url,
    ]

    # yt-dlp may exit non-zero if a subtitle variant fails (e.g. 429) even when
    # the video itself downloaded fine. Treat "video file present" as success.
    # Progress (stdout) streams through; stderr is captured so a failure can be diagnosed.
    result = subprocess.run(
        cmd, stdout=sys.stderr, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    if result.stderr:
        sys.stderr.write(result.stderr)
    video = _pick_video(out_dir)
    if video is None:
        raise SystemExit(
            f"yt-dlp did not produce a video file in {out_dir} (exit {result.returncode}).\n"
            + failure_hint(result.stderr or "")
        )

    subtitle = _pick_subtitle(out_dir)
    return {
        "video_path": str(video),
        "subtitle_path": str(subtitle) if subtitle else None,
        "info": _read_info(out_dir, url),
        "downloaded": True,
    }


def download(source: str, out_dir: Path, subs_only: bool = False) -> dict:
    if is_url(source):
        return download_subs_only(source, out_dir) if subs_only else download_url(source, out_dir)
    return resolve_local(source)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("usage: download.py <url-or-path> <out-dir>", file=sys.stderr)
        raise SystemExit(2)
    result = download(sys.argv[1], Path(sys.argv[2]))
    print(json.dumps(result, indent=2))
