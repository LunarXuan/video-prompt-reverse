#!/usr/bin/env python3
"""Compile a validated generation spec into model-targeted deliverables (t2v, i2v, flf2v)."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from math import gcd
from pathlib import Path

from validate_spec import GENERATION_MODES, validate


TARGETS = ("generic", "seedance", "minimax", "veo", "kling", "wan", "sora")
MODES = tuple(sorted(GENERATION_MODES))


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compact(parts: list[object], separator: str = "；") -> str:
    return separator.join(str(part).strip() for part in parts if part is not None and str(part).strip())


def labeled(label: str, value: object, sep: str = "、") -> str:
    """Emit 'label：text' only when value is non-empty, preventing dangling empty labels."""
    if value is None:
        return ""
    if isinstance(value, list):
        text = compact(value, sep)
    else:
        text = str(value).strip()
    if not text:
        return ""
    return f"{label}：{text}"


def aspect_ratio(source: dict) -> str:
    width, height = source.get("width"), source.get("height")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        return "保持源视频宽高比"
    divisor = gcd(width, height)
    return f"{width // divisor}:{height // divisor}"


def negative_text(negative: dict) -> str:
    labels = {
        "identity": "身份一致性",
        "anatomy": "肢体与面部",
        "wardrobe_props": "服装与道具",
        "environment": "环境连续性",
        "motion_physics": "动作与物理",
        "camera_editing": "镜头与剪辑",
        "rendering": "渲染质量",
    }
    blocks = []
    for key, label in labels.items():
        block = labeled(label, negative.get(key, []), "、")
        if block:
            blocks.append(block)
    return "；".join(blocks)


def shot_sentence(shot: dict, mode: str = "t2v") -> str:
    time_range = f"{float(shot['start']):.2f}-{float(shot['end']):.2f}秒"
    camera_desc = compact([shot.get("camera_motion"), shot.get("camera_speed")], "，")
    audio_desc = compact([shot.get("speech_function"), shot.get("sound_and_music")], "，")

    if mode == "i2v":
        framing = compact([shot.get("shot_size"), shot.get("camera_angle")], "，")
        progression = compact([
            labeled("动作", shot.get("subject_action")),
            labeled("轨迹", shot.get("motion_trajectory")),
            labeled("表情变化", shot.get("expression_change")),
            labeled("运镜", camera_desc),
            labeled("光线变化", shot.get("lighting_change")),
            labeled("收尾状态", shot.get("ending_frame")),
            labeled("声音", audio_desc),
            labeled("转场", shot.get("transition_out")),
        ])
        body = compact([framing, progression], "。")
        return f"[{shot.get('id')}｜{time_range}] {body}。" if body else f"[{shot.get('id')}｜{time_range}]"

    if mode == "flf2v":
        progression = compact([
            labeled("起幅衔接", shot.get("opening_frame")),
            labeled("过程动作", shot.get("subject_action")),
            labeled("运动路径", shot.get("motion_trajectory")),
            labeled("表情过渡", shot.get("expression_change")),
            labeled("运镜轨迹", camera_desc),
            labeled("光线过渡", shot.get("lighting_change")),
            labeled("落幅目标", shot.get("ending_frame")),
            labeled("声音", audio_desc),
            labeled("转场", shot.get("transition_out")),
        ])
        return f"[{shot.get('id')}｜{time_range}] {progression}。" if progression else f"[{shot.get('id')}｜{time_range}]"

    # Default: t2v
    visual = compact([
        shot.get("shot_size"), shot.get("camera_angle"), shot.get("focal_length"),
        shot.get("composition"), shot.get("depth_of_field"),
    ], "，")
    progression = compact([
        labeled("起始画面", shot.get("opening_frame")),
        labeled("主体动作", shot.get("subject_action")),
        labeled("运动轨迹", shot.get("motion_trajectory")),
        labeled("表情变化", shot.get("expression_change")),
        labeled("运镜", camera_desc),
        labeled("光线变化", shot.get("lighting_change")),
        labeled("结束画面", shot.get("ending_frame")),
        labeled("声音", audio_desc),
        labeled("衔接", shot.get("transition_out")),
    ])
    body = compact([visual, progression], "。")
    return f"[{shot.get('id')}｜{time_range}] {body}。" if body else f"[{shot.get('id')}｜{time_range}]"


def compile_chinese_positive(data: dict, mode: str = "t2v") -> str:
    # Honor fluent agent-authored Chinese prose when explicitly provided.
    authored = data.get("chinese_prompt")
    if isinstance(authored, dict):
        mode_override = authored.get(f"positive_{mode}")
        if isinstance(mode_override, str) and mode_override.strip():
            return mode_override.strip() + "\n"
        if mode == "t2v" and isinstance(authored.get("positive"), str) and authored["positive"].strip():
            return authored["positive"].strip() + "\n"

    source = data["source"]
    global_data = data["global"]
    lighting = global_data.get("lighting", {})
    duration = float(source["duration_seconds"])
    shots = "\n".join(shot_sentence(shot, mode=mode) for shot in data["shots"])

    if mode == "i2v":
        header = f"基于参考首帧生成约 {duration:.2f} 秒的动态视频，保持首帧的主体外观、服装与场景结构不变，重点驱动以下动作与运镜："
        motion_notes = compact([
            labeled("节奏控制", global_data.get("pacing_logic")),
            labeled("连续性约束", global_data.get("continuity_invariants", []), "、"),
        ])
        parts = [header, shots]
        if motion_notes:
            parts.append(motion_notes + "。")
        return "\n".join(parts).strip() + "\n"

    if mode == "flf2v":
        header = f"在参考首帧与尾帧之间生成约 {duration:.2f} 秒的平滑过渡视频，自然衔接两帧间的主体动作、镜头运动与光线变化："
        motion_notes = compact([
            labeled("节奏控制", global_data.get("pacing_logic")),
            labeled("连续性约束", global_data.get("continuity_invariants", []), "、"),
        ])
        parts = [header, shots]
        if motion_notes:
            parts.append(motion_notes + "。")
        return "\n".join(parts).strip() + "\n"

    # Default: t2v
    header = f"约 {duration:.2f} 秒、{aspect_ratio(source)} 画幅视频。"
    lighting_desc = compact([
        lighting.get("type"), lighting.get("direction"), lighting.get("intensity"),
        lighting.get("color_temperature"), lighting.get("contrast"),
    ], "，")
    scene_parts = compact([
        global_data.get("visual_style"),
        global_data.get("subject_archetype"),
        labeled("外观特征", global_data.get("identity_anchors", []), "、"),
        labeled("服装与材质", global_data.get("wardrobe_material_anchors", []), "、"),
        global_data.get("environment"),
        labeled("空间层次", global_data.get("foreground_midground_background")),
        global_data.get("time_and_weather"),
        labeled("光线", lighting_desc),
        labeled("色彩与质感", global_data.get("palette_and_materials")),
    ], "；")
    rhythm = compact([
        labeled("叙事推进", global_data.get("narrative_logic")),
        labeled("节奏控制", global_data.get("pacing_logic")),
        labeled("连续性保持", global_data.get("continuity_invariants", []), "、"),
    ], "；")
    paragraphs = [compact([header, scene_parts + "。" if scene_parts else ""], " "), shots]
    if rhythm:
        paragraphs.append(rhythm + "。")
    return "\n".join(p for p in paragraphs if p.strip()).strip() + "\n"


def language_prompt(sections: list[tuple[str, str]]) -> str:
    non_empty = [(heading, text.strip()) for heading, text in sections if text and text.strip()]
    return "\n\n".join(f"{heading}\n\n{text}" for heading, text in non_empty) + "\n"


def native_prompt(
    data: dict,
    target: str,
    profile: dict,
    chinese_positive: str,
    english_positive: str,
    mode: str,
) -> tuple[str, str | None]:
    """Produce a paste-ready model-native prompt without injecting meta-commentary prefixes."""
    supplied = data.get("target_prompts", {}).get(target)
    if isinstance(supplied, str) and supplied.strip():
        text = supplied.strip() + "\n"
    elif isinstance(supplied, dict):
        mode_key = f"native_prompt_{mode}"
        candidate = supplied.get(mode_key) or supplied.get("native_prompt")
        if isinstance(candidate, str) and candidate.strip():
            text = candidate.strip() + "\n"
        else:
            text = chinese_positive if profile.get("native_language") == "zh" else english_positive
    else:
        text = chinese_positive if profile.get("native_language") == "zh" else english_positive

    warnings: list[str] = []
    if profile.get("warning"):
        warnings.append(str(profile["warning"]))
    max_words = profile.get("max_native_words")
    if isinstance(max_words, int) and max_words > 0 and profile.get("native_language") == "en":
        word_count = len(text.split())
        if word_count > max_words:
            warnings.append(
                f"Compiled English native prompt has {word_count} words, exceeding the {max_words}-word guidance for '{target}'."
            )
    return text, (" ".join(warnings) if warnings else None)


def timeline_markdown(data: dict) -> str:
    headers = ["镜号", "时间/时长", "景别", "机位/角度", "焦段/景深", "构图", "主体动作/表情", "运镜/速度", "声音", "转场", "置信度"]
    rows = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for shot in data["shots"]:
        duration = float(shot["end"]) - float(shot["start"])
        cells = [
            shot["id"], f"{shot['start']:.2f}-{shot['end']:.2f}s / {duration:.2f}s",
            shot["shot_size"], shot["camera_angle"], compact([shot.get("focal_length"), shot.get("depth_of_field")], "/"),
            shot["composition"], compact([shot["subject_action"], shot["expression_change"]], "；"),
            compact([shot["camera_motion"], shot["camera_speed"]], "；"), shot["sound_and_music"],
            shot["transition_out"], f"{float(shot['confidence']):.2f}",
        ]
        safe = [str(cell).replace("|", "\\|").replace("\n", " ") for cell in cells]
        rows.append("| " + " | ".join(safe) + " |")
    return "\n".join(rows) + "\n"


def compile_visual_evidence(data: dict, output_dir: Path) -> list[dict]:
    evidence_dir = output_dir / "evidence_frames"
    evidence_dir.mkdir(exist_ok=True)
    records = []
    gallery = ["# Visual evidence frames", ""]
    allowed_suffixes = {".jpg", ".jpeg", ".png", ".webp"}
    for item in data["visual_evidence"]:
        source = Path(item["path"]).expanduser().resolve()
        if not source.is_file():
            raise OSError(f"visual evidence image not found: {source}")
        suffix = source.suffix.lower()
        if suffix not in allowed_suffixes:
            raise ValueError(f"unsupported visual evidence image type: {source}")
        filename = f"{item['id']}_{float(item['timestamp']):010.3f}s{suffix}"
        target = (evidence_dir / filename).resolve()
        if source != target:
            shutil.copy2(source, target)
        digest = sha256_file(target)
        record = {
            "id": item["id"],
            "shot_id": item["shot_id"],
            "timestamp": float(item["timestamp"]),
            "role": item["role"],
            "caption_zh": item["caption_zh"],
            "caption_en": item["caption_en"],
            "path": str(target),
            "sha256": digest,
        }
        records.append(record)
        title = f"{item['id']} | {item['shot_id']} | {float(item['timestamp']):.3f}s | {item['role']}"
        alt = f"{item['caption_zh']} / {item['caption_en']}"
        gallery.extend([f"## {title}", "", f"![{alt}](evidence_frames/{filename})", ""])
    (output_dir / "evidence_gallery.md").write_text("\n".join(gallery).rstrip() + "\n", encoding="utf-8")
    (output_dir / "visual_evidence.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return records


def export_keyframes(data: dict, visual_evidence: list[dict], output_dir: Path, mode: str) -> list[dict]:
    """Export per-shot first/last keyframe assets for I2V / FLF2V conditioning workflows."""
    if mode not in {"i2v", "flf2v"}:
        return []
    keyframes_dir = output_dir / "keyframes"
    keyframes_dir.mkdir(exist_ok=True)
    by_shot: dict[str, list[dict]] = {}
    for item in visual_evidence:
        by_shot.setdefault(item["shot_id"], []).append(item)

    exported: list[dict] = []
    for shot in data["shots"]:
        shot_id = shot["id"]
        frames = sorted(by_shot.get(shot_id, []), key=lambda x: x["timestamp"])
        if not frames:
            continue
        first_src = Path(frames[0]["path"])
        first_dst = (keyframes_dir / f"{shot_id}_first{first_src.suffix}").resolve()
        shutil.copy2(first_src, first_dst)
        entry: dict = {
            "shot_id": shot_id,
            "first_frame": str(first_dst),
            "first_timestamp": frames[0]["timestamp"],
            "first_sha256": sha256_file(first_dst),
        }
        if mode == "flf2v":
            last_src = Path(frames[-1]["path"])
            last_dst = (keyframes_dir / f"{shot_id}_last{last_src.suffix}").resolve()
            shutil.copy2(last_src, last_dst)
            entry.update({
                "last_frame": str(last_dst),
                "last_timestamp": frames[-1]["timestamp"],
                "last_sha256": sha256_file(last_dst),
            })
        exported.append(entry)
    return exported


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--target", choices=TARGETS, default="generic")
    parser.add_argument("--mode", choices=MODES, default=None, help="Generation mode: t2v (default), i2v, or flf2v")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    spec_path = args.spec.resolve()
    data = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    errors = validate(data)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1

    mode = args.mode or data.get("intent", {}).get("generation_mode") or "t2v"
    output_dir = args.output_dir.resolve()
    if output_dir.exists() and any(output_dir.iterdir()) and not args.overwrite:
        parser.error(f"output directory is not empty: {output_dir}; use --overwrite deliberately")
    output_dir.mkdir(parents=True, exist_ok=True)
    visual_evidence = compile_visual_evidence(data, output_dir)
    keyframes = export_keyframes(data, visual_evidence, output_dir, mode)

    profile_path = Path(__file__).resolve().parent.parent / "references" / "model_profiles.json"
    profiles = json.loads(profile_path.read_text(encoding="utf-8"))
    profile = profiles[args.target]

    chinese_positive = compile_chinese_positive(data, mode=mode)
    chinese_negative_raw = negative_text(data["negative_constraints"]).strip()
    chinese_negative = (chinese_negative_raw + "\n") if chinese_negative_raw else ""

    english_positive = data["english_prompt"]["positive"].strip() + "\n"
    english_negative_raw = data["english_prompt"].get("negative", "").strip()
    english_negative = (english_negative_raw + "\n") if english_negative_raw else ""

    chinese_sections = [("中文正面提示词", chinese_positive)]
    if chinese_negative:
        chinese_sections.append(("中文负面提示词", chinese_negative))
    english_sections = [("English Positive Prompt", english_positive)]
    if english_negative:
        english_sections.append(("English Negative Prompt", english_negative))

    chinese_bundle = language_prompt(chinese_sections)
    english_bundle = language_prompt(english_sections)
    native, native_warning = native_prompt(data, args.target, profile, chinese_positive, english_positive, mode)

    (output_dir / "prompt_zh.txt").write_text(chinese_bundle, encoding="utf-8")
    (output_dir / "prompt_en.txt").write_text(english_bundle, encoding="utf-8")
    (output_dir / "prompt_native.txt").write_text(native, encoding="utf-8")
    if chinese_negative:
        (output_dir / "negative_prompt.txt").write_text(chinese_negative, encoding="utf-8")
    (output_dir / "timeline.md").write_text(timeline_markdown(data), encoding="utf-8")

    spec_copy = (output_dir / "generation_spec.json").resolve()
    if spec_copy != spec_path:
        shutil.copy2(spec_path, spec_copy)

    plan = {
        "target": args.target,
        "generation_mode": mode,
        "task_mode": data.get("intent", {}).get("task_mode", "recreate"),
        "content_policy": data.get("intent", {}).get("content_policy"),
        "supports_negative_prompt": bool(profile.get("supports_negative_prompt", True)),
        "negative_prompt_mode": (
            "separate_negative_prompt"
            if profile.get("supports_negative_prompt", True)
            else "positive_constraints_recommended"
        ),
        "profile_version": profiles["profile_version"],
        "profile": profile,
        "duration_seconds": data["source"]["duration_seconds"],
        "aspect_ratio": aspect_ratio(data["source"]),
        "keyframes": keyframes,
        "native_prompt_warning": native_warning,
        "execution_parameters": data.get("execution_parameters", {}).get(args.target, {}),
    }
    (output_dir / "generation_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest = {
        "manifest_version": "1.1",
        "source_sha256": data["source"]["sha256"],
        "spec_sha256": hashlib.sha256(spec_path.read_bytes()).hexdigest(),
        "generation_mode": mode,
        "prompt_zh_bundle_sha256": sha256_text(chinese_bundle),
        "prompt_en_bundle_sha256": sha256_text(english_bundle),
        "prompt_zh_positive_sha256": sha256_text(chinese_positive),
        "prompt_zh_negative_sha256": sha256_text(chinese_negative) if chinese_negative else None,
        "prompt_en_positive_sha256": sha256_text(english_positive),
        "prompt_en_negative_sha256": sha256_text(english_negative) if english_negative else None,
        "prompt_zh_sha256": sha256_text(chinese_positive),
        "prompt_native_sha256": sha256_text(native),
        "visual_evidence": [
            {"id": item["id"], "shot_id": item["shot_id"], "timestamp": item["timestamp"], "sha256": item["sha256"]}
            for item in visual_evidence
        ],
        "keyframes": keyframes,
        "target": args.target,
        "profile_version": profiles["profile_version"],
        "uncertainties": data["uncertainties"],
    }
    (output_dir / "reproducibility.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(output_dir)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
