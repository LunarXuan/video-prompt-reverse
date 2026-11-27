#!/usr/bin/env python3
"""Probe a video, extract deterministic analysis frames, and optionally build timestamped contact sheets."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


PTS_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=check,
    )


def parse_rate(value: str | None) -> float | None:
    if not value or value in {"0/0", "N/A"}:
        return None
    if "/" in value:
        numerator, denominator = value.split("/", 1)
        if float(denominator) == 0:
            return None
        return float(numerator) / float(denominator)
    return float(value)


def bounded_timestamps(values: list[float], duration: float, max_frames: int) -> list[float]:
    cleaned = sorted({round(max(0.0, min(value, max(0.0, duration - 0.001))), 3) for value in values})
    if len(cleaned) <= max_frames:
        return cleaned
    indexes = [round(i * (len(cleaned) - 1) / (max_frames - 1)) for i in range(max_frames)]
    return [cleaned[index] for index in indexes]


def build_shot_intervals(
    scene_timestamps: list[float],
    duration: float,
    extracted_frames: list[dict],
) -> list[dict]:
    """Partition the timeline into candidate shot intervals with nearest opening/ending frames."""
    cuts = sorted(
        {
            round(ts, 3)
            for ts in scene_timestamps
            if 0.05 < ts < max(0.05, duration - 0.05)
        }
    )
    boundaries = [0.0, *cuts, round(duration, 3)]
    intervals: list[dict] = []
    for index in range(len(boundaries) - 1):
        start = boundaries[index]
        end = boundaries[index + 1]
        if end <= start:
            continue
        in_range = [
            frame
            for frame in extracted_frames
            if start - 0.02 <= float(frame["timestamp"]) <= end + 0.02
        ]
        opening = in_range[0] if in_range else min(
            extracted_frames, key=lambda f: abs(float(f["timestamp"]) - start), default=None
        )
        ending = in_range[-1] if in_range else min(
            extracted_frames, key=lambda f: abs(float(f["timestamp"]) - end), default=None
        )
        intervals.append(
            {
                "shot_index": len(intervals) + 1,
                "start": start,
                "end": end,
                "duration": round(end - start, 3),
                "opening_frame": opening["path"] if opening else None,
                "opening_timestamp": opening["timestamp"] if opening else None,
                "ending_frame": ending["path"] if ending else None,
                "ending_timestamp": ending["timestamp"] if ending else None,
            }
        )
    return intervals


def _escape_drawtext(text: str) -> str:
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def build_contact_sheets(
    ffmpeg: str,
    extracted_frames: list[dict],
    output_dir: Path,
    *,
    cols: int,
    rows: int,
    tile_width: int,
) -> list[dict]:
    """Stitch extracted frames into timestamped grid contact sheet(s)."""
    if not extracted_frames:
        return []
    sheets_dir = output_dir / "contact_sheets"
    sheets_dir.mkdir(exist_ok=True)
    per_sheet = cols * rows
    sheets: list[dict] = []

    with tempfile.TemporaryDirectory(prefix="vpr_sheet_") as tmp_name:
        tmp_dir = Path(tmp_name)
        drawtext_supported = True
        for sheet_index in range(0, len(extracted_frames), per_sheet):
            chunk = extracted_frames[sheet_index : sheet_index + per_sheet]
            sheet_num = (sheet_index // per_sheet) + 1
            tile_paths: list[Path] = []

            for local_idx, frame in enumerate(chunk, start=1):
                src = Path(frame["path"])
                tile_out = tmp_dir / f"s{sheet_num:02d}_t{local_idx:03d}.jpg"
                label = _escape_drawtext(f"#{sheet_index + local_idx:02d} {float(frame['timestamp']):06.2f}s")
                scale_expr = f"scale={tile_width}:-2:force_original_aspect_ratio=decrease"
                if drawtext_supported:
                    vf = (
                        f"{scale_expr},"
                        f"drawtext=text='{label}':x=10:y=10:fontsize=20:fontcolor=white:"
                        f"box=1:boxcolor=black@0.65:boxborderw=5"
                    )
                    res = run(
                        [
                            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                            "-i", str(src), "-vf", vf, "-strict", "unofficial", "-q:v", "2", str(tile_out),
                        ],
                        check=False,
                    )
                    if res.returncode != 0 or not tile_out.is_file():
                        drawtext_supported = False
                if not drawtext_supported:
                    res = run(
                        [
                            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                            "-i", str(src), "-vf", scale_expr, "-strict", "unofficial", "-q:v", "2", str(tile_out),
                        ],
                        check=False,
                    )
                    if res.returncode != 0 or not tile_out.is_file():
                        raise RuntimeError(f"contact-sheet tile prep failed for {src}: {res.stderr.strip()}")
                tile_paths.append(tile_out)

            actual_rows = math.ceil(len(tile_paths) / cols)
            sheet_path = sheets_dir / f"contact_sheet_{sheet_num:02d}.jpg"
            pattern = str(tmp_dir / f"s{sheet_num:02d}_t%03d.jpg")
            stitch = run(
                [
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                    "-i", pattern,
                    "-vf", f"tile={cols}x{actual_rows}:margin=8:padding=8:color=0x18181b",
                    "-frames:v", "1", "-strict", "unofficial", "-q:v", "2", str(sheet_path),
                ],
                check=False,
            )
            if stitch.returncode != 0 or not sheet_path.is_file():
                raise RuntimeError(f"contact sheet generation failed: {stitch.stderr.strip()}")
            sheets.append(
                {
                    "sheet_index": sheet_num,
                    "path": str(sheet_path),
                    "sha256": sha256_file(sheet_path),
                    "grid": f"{cols}x{actual_rows}",
                    "timestamp_burned": drawtext_supported,
                    "frame_count": len(chunk),
                    "timestamps": [float(frame["timestamp"]) for frame in chunk],
                }
            )
    return sheets


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--interval", type=float, default=1.0, help="Regular sampling interval in seconds")
    parser.add_argument("--scene-threshold", type=float, default=0.30, help="FFmpeg scene-change threshold")
    parser.add_argument("--max-frames", type=int, default=48)
    parser.add_argument("--extract-audio", action="store_true", help="Extract 16 kHz mono WAV when audio exists")
    parser.add_argument("--contact-sheet", action="store_true", help="Generate timestamped grid contact sheet(s)")
    parser.add_argument("--sheet-cols", type=int, default=4, help="Columns per contact sheet")
    parser.add_argument("--sheet-rows", type=int, default=3, help="Max rows per contact sheet")
    parser.add_argument("--sheet-tile-width", type=int, default=480, help="Tile width in pixels for contact sheets")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    video = args.video.resolve()
    output_dir = args.output_dir.resolve()
    manifest_path = output_dir / "video_manifest.json"

    if not video.is_file():
        parser.error(f"video not found: {video}")
    if args.interval <= 0 or args.max_frames < 2 or not 0 <= args.scene_threshold <= 1:
        parser.error("interval must be > 0, max-frames >= 2, and scene-threshold within [0, 1]")
    if args.sheet_cols < 1 or args.sheet_rows < 1 or args.sheet_tile_width < 64:
        parser.error("sheet-cols >= 1, sheet-rows >= 1, and sheet-tile-width >= 64 are required")
    if manifest_path.exists() and not args.overwrite:
        parser.error(f"manifest already exists: {manifest_path}; use --overwrite for a deliberate rerun")

    ffprobe = shutil.which("ffprobe")
    ffmpeg = shutil.which("ffmpeg")
    if not ffprobe or not ffmpeg:
        parser.error("ffprobe and ffmpeg must both be available on PATH")

    output_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = output_dir / "frames"
    frames_dir.mkdir(exist_ok=True)

    probe = run([
        ffprobe,
        "-v", "error",
        "-show_streams",
        "-show_format",
        "-of", "json",
        str(video),
    ])
    metadata = json.loads(probe.stdout)
    video_stream = next((item for item in metadata.get("streams", []) if item.get("codec_type") == "video"), None)
    if video_stream is None:
        parser.error("input contains no video stream")
    audio_streams = [item for item in metadata.get("streams", []) if item.get("codec_type") == "audio"]
    duration = float(video_stream.get("duration") or metadata.get("format", {}).get("duration") or 0)
    if duration <= 0:
        parser.error("could not determine a positive duration")

    fps = parse_rate(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate"))
    end_margin = min(0.05, 1.0 / fps) if fps and fps > 0 else 0.05
    safe_end = max(0.0, duration - end_margin)
    regular = [min(index * args.interval, safe_end) for index in range(math.ceil(duration / args.interval) + 1)]
    scene_filter = f"select=gt(scene\\,{args.scene_threshold}),showinfo"
    scene_run = run([
        ffmpeg, "-hide_banner", "-nostdin", "-i", str(video),
        "-filter:v", scene_filter, "-an", "-f", "null", "-",
    ], check=False)
    scene_times = [float(match.group(1)) for match in PTS_RE.finditer(scene_run.stderr)]
    timestamps = bounded_timestamps([0.0, safe_end, *regular, *scene_times], duration, args.max_frames)

    extracted = []
    for index, timestamp in enumerate(timestamps, start=1):
        frame_path = frames_dir / f"frame_{index:04d}_{timestamp:010.3f}s.jpg"
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-ss", f"{timestamp:.3f}", "-i", str(video), "-frames:v", "1",
            "-vf", "scale=1280:-2:force_original_aspect_ratio=decrease",
            "-strict", "unofficial", "-q:v", "2", str(frame_path),
        ]
        result = run(command, check=False)
        if (result.returncode != 0 or not frame_path.is_file()) and timestamp >= max(0.0, duration - 0.5):
            # Fallback to final decodable frame near EOF for low-fps or VFR videos.
            fallback_cmd = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-sseof", "-0.2", "-i", str(video), "-frames:v", "1",
                "-vf", "scale=1280:-2:force_original_aspect_ratio=decrease",
                "-strict", "unofficial", "-q:v", "2", str(frame_path),
            ]
            result = run(fallback_cmd, check=False)
        if result.returncode != 0 or not frame_path.is_file():
            raise RuntimeError(f"frame extraction failed at {timestamp:.3f}s: {result.stderr.strip()}")
        extracted.append({"timestamp": timestamp, "path": str(frame_path), "sha256": sha256_file(frame_path)})

    audio_path = None
    if args.extract_audio and audio_streams:
        audio_file = output_dir / "audio_16khz_mono.wav"
        audio_run = run([
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(audio_file),
        ], check=False)
        if audio_run.returncode != 0:
            raise RuntimeError(f"audio extraction failed: {audio_run.stderr.strip()}")
        audio_path = {"path": str(audio_file), "sha256": sha256_file(audio_file)}

    contact_sheets = []
    if args.contact_sheet:
        contact_sheets = build_contact_sheets(
            ffmpeg,
            extracted,
            output_dir,
            cols=args.sheet_cols,
            rows=args.sheet_rows,
            tile_width=args.sheet_tile_width,
        )

    shot_intervals = build_shot_intervals(scene_times, duration, extracted)

    manifest = {
        "manifest_version": "1.1",
        "source": {
            "path": str(video),
            "sha256": sha256_file(video),
            "duration_seconds": round(duration, 6),
            "fps": parse_rate(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")),
            "width": video_stream.get("width"),
            "height": video_stream.get("height"),
            "video_codec": video_stream.get("codec_name"),
            "has_audio": bool(audio_streams),
            "audio_codecs": [item.get("codec_name") for item in audio_streams],
        },
        "sampling": {
            "interval_seconds": args.interval,
            "scene_threshold": args.scene_threshold,
            "scene_timestamps": sorted({round(value, 3) for value in scene_times}),
            "selected_timestamps": timestamps,
            "max_frames": args.max_frames,
        },
        "shot_intervals": shot_intervals,
        "frames": extracted,
        "contact_sheets": contact_sheets,
        "audio": audio_path,
    }
    temporary = manifest_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(manifest_path)
    print(manifest_path)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
