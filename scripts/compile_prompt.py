#!/usr/bin/env python3
"""Compile a validated generation spec into model-targeted deliverables (t2v, i2v, flf2v)."""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import shutil
import sys
from dataclasses import dataclass
from math import gcd
from pathlib import Path
from urllib.parse import unquote, urlsplit

from validate_spec import GENERATION_MODES, validate


TARGETS = ("generic", "seedance", "minimax", "veo", "kling", "wan", "sora")
MODES = tuple(sorted(GENERATION_MODES))
_IMAGE_SUFFIX = r"\.(?:jpe?g|png|webp|bmp|tiff?|gif)"
_WINDOWS_ROOT = re.compile(r"^(?:[a-z]:[/\\]|[/\\]{2}|\\)", re.I)
_URI_ROOT = r"file://(?:(?:localhost)?/(?:[a-z]:/)?)?"
_ROOT = rf"(?:{_URI_ROOT}|[a-z]:[/\\]|[/\\]{{2}}|(?:\.{{1,2}}|~[\w.-]*)?[/\\])"
_NAME = r"[^/\s\\`“”‘’\"'<>（），。；！？、()\[\]{}【】,;:：=|]+"
_PATH_CHAR = r"[^/\r\n\\`“”‘’\"'<>（），。；！？、()\[\]{}【】,;:：=|]"
_RELATIVE_IMAGE = rf"(?:{_NAME}[/\\])+{_NAME}{_IMAGE_SUFFIX}"
_BARE_IMAGE = re.compile(rf"{_NAME}{_IMAGE_SUFFIX}", re.I)
_FILE_IMAGE = re.compile(rf"{_PATH_CHAR}+{_IMAGE_SUFFIX}", re.I)
_QUOTE_PAIRS = {"`": "`", '"': '"', "'": "'", "<": ">", "“": "”", "‘": "’"}
_QUOTED = r"""`[^`\r\n]+`|"[^"\r\n]+"|'[^'\r\n]+'|<[^>\r\n]+>|“[^”\r\n]+”|‘[^’\r\n]+’"""
_PATH_TOKENS = re.compile(
    rf"(?P<quote>{_QUOTED})|"
    rf"(?P<url>(?!file://)[a-z][a-z0-9+.-]*://[^\s<>（）()]+)|"
    rf"(?P<rooted>(?:(?<![\w/\\]){_ROOT}|(?<![a-z0-9/\\])(?:{_URI_ROOT}|[a-z]:[/\\]))"
    rf"(?:(?:{_PATH_CHAR}+[/\\])*{_PATH_CHAR}+?{_IMAGE_SUFFIX}(?![a-z0-9._-])"
    rf"|(?:{_NAME}[/\\])*{_NAME}))|"
    rf"(?P<relative>(?<![\w/\\]){_RELATIVE_IMAGE}(?![a-z0-9._-]))",
    re.I,
)
_REFERENCE_WORD = (
    r"(?<![a-z])(?:参考(?:帧|图|画面)?|详见|见|对应帧|关键帧|"
    r"首帧|起幅|起始帧|起始画面|尾帧|落幅|结束帧|结束画面|"
    r"reference(?:\s*frame)?|ref|see|(?:opening|ending)(?:\s*frame)?|"
    r"(?:first|last|start|end)\s*frame|frame)(?![a-z])"
)
_REF_LABEL = re.compile(_REFERENCE_WORD, re.I)
_REF_PUNCT = " \t\r\n`\"'“”‘’<>:：,，.。;；!！?？-—_|()（）[]【】{}"
_REF_GROUP = rf"[（(【\[]\s*{_REFERENCE_WORD}\s*[）)】\]]"
_PATH_MARK = "\x00"
_REMOVED_GROUP = re.compile(
    rf"[（(【\[]\s*(?:{_REFERENCE_WORD}\s*[:：]?\s*)?{_PATH_MARK}"
    rf"\s*(?:{_REFERENCE_WORD})?\s*[）)】\]]",
    re.I,
)
_REMOVED_CLAUSE = re.compile(
    rf"(?:[,，;；]\s*)?(?:{_REFERENCE_WORD}\s*[:：]?\s*)?{_PATH_MARK}(?:\s*{_REF_GROUP})?",
    re.I,
)


def _unwrap_quotes(text: str) -> str:
    text = text.strip()
    if len(text) > 1 and _QUOTE_PAIRS.get(text[0]) == text[-1]:
        return text[1:-1].strip()
    return text


def _path_key(value: str) -> tuple[str, bool, bool]:
    """Normalize a reference lexically in its own path syntax."""
    if value.lower().startswith("file://"):
        try:
            uri = urlsplit(value)
        except ValueError:
            return value, False, True
        value = unquote(uri.path)
        if uri.netloc and uri.netloc.lower() != "localhost":
            value = f"//{unquote(uri.netloc)}{value}"
        elif re.match(r"^/[a-z]:/", value, re.I):
            value = value[1:]
    windows = bool(_WINDOWS_ROOT.match(value))
    rooted = windows or value.startswith(("/", "~"))
    normalized = posixpath.normpath(value.replace("\\", "/"))
    return (normalized.casefold() if windows else normalized), windows, rooted


def looks_like_file_path(text: str) -> bool:
    value = _unwrap_quotes(text)
    if re.match(_ROOT, value, re.I):
        return True
    if value != text.strip() and _FILE_IMAGE.fullmatch(value):
        return True
    return bool(_BARE_IMAGE.fullmatch(value) or re.fullmatch(_RELATIVE_IMAGE, value, re.I))


@dataclass(frozen=True)
class EvidenceCaption:
    identifier: str
    path: str
    windows: bool
    caption: str


def build_evidence_caption_map(data: dict) -> dict[str, list[EvidenceCaption]]:
    """Index captions by shot, retaining evidence IDs and paths for legacy references."""
    by_shot: dict[str, list[EvidenceCaption]] = {}
    for item in data.get("visual_evidence", []):
        path = _unwrap_quotes(str(item.get("path") or ""))
        normalized, windows, _ = _path_key(path) if path else ("", False, False)
        shot_id = item.get("shot_id") or ""
        caption = next((clean for caption in (item.get("caption_zh"), item.get("caption_en"))
                        if (clean := resolve_frame_description(caption))), "")
        by_shot.setdefault(shot_id, []).append(
            EvidenceCaption(item.get("id") or "", normalized, windows, caption)
        )
    return by_shot


def _matching_evidence(reference: str, entries: list[EvidenceCaption]) -> EvidenceCaption | None:
    ids = [item for item in entries if item.identifier == reference]
    if ids:
        return ids[0] if len(ids) == 1 else None

    path, windows, rooted = _path_key(reference)
    exact, suffix = [], []
    for item in entries:
        if not item.path:
            continue
        key = path.casefold() if item.windows else path
        if item.path == key and (not rooted or windows == item.windows):
            exact.append(item)
        elif not rooted and item.path.endswith(f"/{key}"):
            suffix.append(item)
    matches = exact or suffix
    return matches[0] if len(matches) == 1 else None


def _frame_text_and_references(value: object, entries: list[EvidenceCaption]) -> tuple[str, list[str]]:
    """Separate standalone references from prose and remove path annotations from prose."""
    text = str(value or "").strip()
    if not text:
        return "", []
    bare = _unwrap_quotes(text)
    if re.fullmatch(r"E\d{2,}", bare) or any(item.identifier == bare for item in entries):
        return "", [bare]

    parts, references = [], []
    cursor = 0
    for token in _path_matches(text):
        start, end, reference = token
        parts.extend((text[cursor:start], _PATH_MARK))
        references.append(reference)
        cursor = end
    if not references:
        return ("", [bare]) if looks_like_file_path(text) else (text, [])

    parts.append(text[cursor:])
    remainder = "".join(parts)
    shell = _REF_LABEL.sub("", remainder).replace(_PATH_MARK, "").strip(_REF_PUNCT)
    if not shell:
        return "", references

    remainder = _REMOVED_GROUP.sub("", remainder)
    remainder = _REMOVED_CLAUSE.sub("", remainder)
    return remainder.strip(" \t,，;；:："), []


def _path_matches(text: str):
    for token in _PATH_TOKENS.finditer(text):
        if token.lastgroup == "url":
            continue
        value = token.group()
        if token.lastgroup == "quote" and not looks_like_file_path(value):
            # Quotes can contain ordinary prose with an embedded path.
            for match in _PATH_TOKENS.finditer(value[1:-1]):
                if match.lastgroup in {"rooted", "relative"}:
                    yield token.start() + 1 + match.start(), token.start() + 1 + match.end(), match.group()
            continue
        yield token.start(), token.end(), _unwrap_quotes(value)


def resolve_frame_description(
    value: object, captions: dict[str, list[EvidenceCaption]] | None = None, *, shot_id: str | None = None,
) -> str:
    """Resolve an evidence reference or retain the cleaned frame description."""
    by_shot = captions or {}
    all_entries = [item for group in by_shot.values() for item in group]
    entries = all_entries if shot_id is None else by_shot.get(shot_id, [])
    prose, references = _frame_text_and_references(value, all_entries)
    if prose:
        return prose
    resolved = [_matching_evidence(ref, entries) for ref in references]
    return "；".join(dict.fromkeys(item.caption for item in resolved if item and item.caption))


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


def shot_sentence(shot: dict, mode: str = "t2v", captions: dict[str, list[EvidenceCaption]] | None = None) -> str:
    time_range = f"{float(shot['start']):.2f}-{float(shot['end']):.2f}秒"
    camera_desc = compact([shot.get("camera_motion"), shot.get("camera_speed")], "，")
    audio_desc = compact([shot.get("speech_function"), shot.get("sound_and_music")], "，")
    opening_desc = resolve_frame_description(shot.get("opening_frame"), captions, shot_id=shot.get("id"))
    ending_desc = resolve_frame_description(shot.get("ending_frame"), captions, shot_id=shot.get("id"))

    if mode == "i2v":
        framing = compact([shot.get("shot_size"), shot.get("camera_angle")], "，")
        progression = compact([
            labeled("动作", shot.get("subject_action")),
            labeled("轨迹", shot.get("motion_trajectory")),
            labeled("表情变化", shot.get("expression_change")),
            labeled("运镜", camera_desc),
            labeled("光线变化", shot.get("lighting_change")),
            labeled("收尾状态", ending_desc),
            labeled("声音", audio_desc),
            labeled("转场", shot.get("transition_out")),
        ])
        body = compact([framing, progression], "。")
        return f"[{shot.get('id')}｜{time_range}] {body}。" if body else f"[{shot.get('id')}｜{time_range}]"

    if mode == "flf2v":
        progression = compact([
            labeled("起幅衔接", opening_desc),
            labeled("过程动作", shot.get("subject_action")),
            labeled("运动路径", shot.get("motion_trajectory")),
            labeled("表情过渡", shot.get("expression_change")),
            labeled("运镜轨迹", camera_desc),
            labeled("光线过渡", shot.get("lighting_change")),
            labeled("落幅目标", ending_desc),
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
        labeled("起始画面", opening_desc),
        labeled("主体动作", shot.get("subject_action")),
        labeled("运动轨迹", shot.get("motion_trajectory")),
        labeled("表情变化", shot.get("expression_change")),
        labeled("运镜", camera_desc),
        labeled("光线变化", shot.get("lighting_change")),
        labeled("结束画面", ending_desc),
        labeled("声音", audio_desc),
        labeled("衔接", shot.get("transition_out")),
    ])
    body = compact([visual, progression], "。")
    return f"[{shot.get('id')}｜{time_range}] {body}。" if body else f"[{shot.get('id')}｜{time_range}]"


def compile_chinese_positive(
    data: dict, mode: str = "t2v", *, captions: dict[str, list[EvidenceCaption]] | None = None,
) -> str:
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
    if captions is None:
        captions = build_evidence_caption_map(data)
    shots = "\n".join(shot_sentence(shot, mode=mode, captions=captions) for shot in data["shots"])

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


def export_keyframes(
    data: dict, visual_evidence: list[dict], output_dir: Path, mode: str,
    captions: dict[str, list[EvidenceCaption]],
) -> list[dict]:
    """Export per-shot first/last keyframe assets for I2V / FLF2V conditioning workflows."""
    if mode not in {"i2v", "flf2v"}:
        return []
    keyframes_dir = output_dir / "keyframes"
    keyframes_dir.mkdir(exist_ok=True)
    by_shot: dict[str, list[dict]] = {}
    by_id = {item["id"]: item for item in visual_evidence}
    for item in visual_evidence:
        by_shot.setdefault(item["shot_id"], []).append(item)

    exported: list[dict] = []
    for shot in data["shots"]:
        shot_id = shot["id"]
        frames = sorted(by_shot.get(shot_id, []), key=lambda x: x["timestamp"])
        if not frames:
            continue
        entries = captions.get(shot_id, [])

        def explicit_frame(field: str) -> dict | None:
            _, refs = _frame_text_and_references(shot.get(field), entries)
            if len(refs) == 1 and (match := _matching_evidence(refs[0], entries)):
                return by_id[match.identifier]
            return None

        first = explicit_frame("opening_frame") or frames[0]
        last = explicit_frame("ending_frame") or frames[-1]
        first_src = Path(first["path"])
        first_dst = (keyframes_dir / f"{shot_id}_first{first_src.suffix}").resolve()
        shutil.copy2(first_src, first_dst)
        entry: dict = {
            "shot_id": shot_id,
            "first_frame": str(first_dst),
            "first_timestamp": first["timestamp"],
            "first_sha256": sha256_file(first_dst),
        }
        if mode == "flf2v":
            last_src = Path(last["path"])
            last_dst = (keyframes_dir / f"{shot_id}_last{last_src.suffix}").resolve()
            shutil.copy2(last_src, last_dst)
            entry.update({
                "last_frame": str(last_dst),
                "last_timestamp": last["timestamp"],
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
    captions = build_evidence_caption_map(data)
    visual_evidence = compile_visual_evidence(data, output_dir)
    keyframes = export_keyframes(data, visual_evidence, output_dir, mode, captions)

    profile_path = Path(__file__).resolve().parent.parent / "references" / "model_profiles.json"
    profiles = json.loads(profile_path.read_text(encoding="utf-8"))
    profile = profiles[args.target]

    chinese_positive = compile_chinese_positive(data, mode=mode, captions=captions)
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
