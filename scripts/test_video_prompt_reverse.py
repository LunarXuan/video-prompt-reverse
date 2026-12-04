#!/usr/bin/env python3
"""Automated unit & integration tests for video-prompt-reverse scripts."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import closed_loop
import compile_prompt
import probe_video
import validate_spec


HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def make_dummy_jpg(path: Path) -> Path:
    # Minimal valid JPEG SOI/EOI payload sufficient for file-copy & hashing tests.
    path.write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9")
    return path


def make_valid_spec(frame_a: Path, frame_b: Path | None = None) -> dict:
    evidence = [
        {
            "id": "E01",
            "shot_id": "S01",
            "timestamp": 0.0,
            "path": str(frame_a),
            "role": "opening",
            "caption_zh": "S01起始画面",
            "caption_en": "Opening frame of S01",
        }
    ]
    if frame_b is not None:
        evidence.append(
            {
                "id": "E02",
                "shot_id": "S01",
                "timestamp": 3.5,
                "path": str(frame_b),
                "role": "ending",
                "caption_zh": "S01结束画面",
                "caption_en": "Ending frame of S01",
            }
        )
    return {
        "schema_version": "1.2",
        "source": {
            "path": "demo.mp4",
            "sha256": "a" * 64,
            "duration_seconds": 4.0,
            "fps": 24.0,
            "width": 1280,
            "height": 720,
            "has_audio": False,
            "sampling_timestamps": [0.0, 2.0, 3.9],
        },
        "intent": {
            "content_policy": "transform-only",
            "target_models": ["generic"],
            "fidelity": "cinematic",
        },
        "global": {
            "subject_archetype": "穿深蓝雨衣的行人",
            "identity_anchors": [],
            "wardrobe_material_anchors": ["哑光深蓝防水布料"],
            "environment": "雨夜狭窄石板巷",
            "foreground_midground_background": "前景雨滴与伞沿，中景行人，背景霓虹招牌虚化",
            "time_and_weather": "夜间小雨",
            "lighting": {
                "type": "冷暖混合街灯",
                "direction": "右后侧轮廓光",
                "intensity": "中低照度",
                "color_temperature": "",
                "contrast": "高对比",
            },
            "palette_and_materials": "冷蓝阴影与暖橙倒影",
            "visual_style": "写实电影摄影质感",
            "narrative_logic": "行人停步抬头观察霓虹灯",
            "pacing_logic": "前慢后稳",
            "continuity_invariants": ["深蓝雨衣", "潮湿地面反光"],
        },
        "shots": [
            {
                "id": "S01",
                "start": 0.0,
                "end": 4.0,
                "shot_size": "中近景",
                "camera_angle": "平视",
                "focal_length": "",
                "composition": "人物位于画面右三分之一",
                "depth_of_field": "浅景深",
                "opening_frame": "行人低头站立在雨巷右侧",
                "subject_action": "缓慢抬头望向左上方",
                "motion_trajectory": "身体原地保持稳定，头部由下向上匀速抬起",
                "expression_change": "",
                "camera_motion": "缓慢向前推镜",
                "camera_speed": "低速平稳",
                "lighting_change": "",
                "ending_frame": "镜头停在人物抬眼后的半身特写",
                "transition_in": "cut",
                "transition_out": "cut",
                "speech_function": "",
                "subtitle_function": "",
                "sound_and_music": "细密雨声与远处低频环境音",
                "effects": "",
                "continuity_anchors": ["右后侧霓虹轮廓光"],
                "confidence": 0.9,
                "evidence_timestamps": [0.0, 3.5],
            }
        ],
        "visual_evidence": evidence,
        "negative_constraints": {
            "identity": ["人物脸型漂移"],
            "anatomy": [],
            "wardrobe_props": ["雨衣变色"],
            "environment": [],
            "motion_physics": ["脚步打滑"],
            "camera_editing": ["画面突然缩放"],
            "rendering": ["字幕水印"],
        },
        "english_prompt": {
            "positive": (
                "A 4-second 16:9 cinematic live-action shot in a narrow rain-slicked alley at night. "
                "A pedestrian in a matte dark-blue raincoat stands in the right third, slowly lifting their gaze "
                "toward the upper left as the camera executes a smooth, slow push-in."
            ),
            "negative": "face drift, raincoat color change, sliding feet, sudden zoom, subtitles or watermarks",
        },
        "uncertainties": ["无法可靠判断原始镜头焦距"],
    }


def run_script(script_name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script_name), *args],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )


class ValidateSpecTests(unittest.TestCase):
    def test_valid_spec_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            frame = make_dummy_jpg(Path(tmp) / "f0.jpg")
            spec = make_valid_spec(frame)
            self.assertEqual(validate_spec.validate(spec), [])

    def test_detects_bad_sha256_overlapping_shots_and_bad_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            frame = make_dummy_jpg(Path(tmp) / "f0.jpg")
            spec = make_valid_spec(frame)
            spec["source"]["sha256"] = "z" * 64
            spec["intent"]["generation_mode"] = "invalid_mode"
            shot2 = dict(spec["shots"][0], id="S02", start=2.0, end=4.0)
            spec["shots"].append(shot2)
            errors = validate_spec.validate(spec)
            self.assertTrue(any("hex digest" in e for e in errors))
            self.assertTrue(any("generation_mode" in e for e in errors))
            self.assertTrue(any("overlaps" in e for e in errors))

    def test_allows_empty_negative_when_all_negative_groups_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            frame = make_dummy_jpg(Path(tmp) / "f0.jpg")
            spec = make_valid_spec(frame)
            for key in spec["negative_constraints"]:
                spec["negative_constraints"][key] = []
            spec["english_prompt"]["negative"] = ""
            self.assertEqual(validate_spec.validate(spec), [])

    def test_requires_english_negative_when_constraints_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            frame = make_dummy_jpg(Path(tmp) / "f0.jpg")
            spec = make_valid_spec(frame)
            spec["english_prompt"]["negative"] = "   "
            errors = validate_spec.validate(spec)
            self.assertTrue(any("english_prompt.negative" in e for e in errors))


class CompilePromptTests(unittest.TestCase):
    def test_no_dangling_empty_labels_and_no_hardcoded_meta_disclaimer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            frame = make_dummy_jpg(Path(tmp) / "f0.jpg")
            spec = make_valid_spec(frame)
            compiled = compile_prompt.compile_chinese_positive(spec, mode="t2v")
            # Regression: empty fields must NOT leave dangling labels
            self.assertNotIn("身份锚点：", compiled)
            self.assertNotIn("表情变化：", compiled)
            self.assertNotIn("光线变化：", compiled)
            # Regression: no hardcoded negative meta-instruction inside video prompt
            self.assertNotIn("不复刻具体人物", compiled)
            self.assertIn("缓慢向前推镜", compiled)

    def test_native_prompt_has_no_chinese_meta_prefix_for_english_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            frame = make_dummy_jpg(tmp_path / "f0.jpg")
            spec = make_valid_spec(frame)
            spec_path = tmp_path / "spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            out_dir = tmp_path / "out_veo"

            res = run_script("compile_prompt.py", str(spec_path), "--target", "veo", "--output-dir", str(out_dir))
            self.assertEqual(res.returncode, 0, res.stderr)
            native = (out_dir / "prompt_native.txt").read_text(encoding="utf-8")
            self.assertNotIn("保留自然语言", native)
            self.assertTrue(native.startswith("A 4-second 16:9 cinematic"))

    def test_i2v_and_flf2v_modes_omit_static_anchors_and_export_keyframes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            f0 = make_dummy_jpg(tmp_path / "f0.jpg")
            f1 = make_dummy_jpg(tmp_path / "f1.jpg")
            spec = make_valid_spec(f0, f1)
            spec_path = tmp_path / "spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")

            # I2V mode
            out_i2v = tmp_path / "out_i2v"
            res = run_script("compile_prompt.py", str(spec_path), "--mode", "i2v", "--output-dir", str(out_i2v))
            self.assertEqual(res.returncode, 0, res.stderr)
            zh_i2v = (out_i2v / "prompt_zh.txt").read_text(encoding="utf-8")
            self.assertIn("基于参考首帧", zh_i2v)
            self.assertNotIn("哑光深蓝防水布料", zh_i2v)
            self.assertIn("缓慢向前推镜", zh_i2v)
            self.assertTrue((out_i2v / "keyframes" / "S01_first.jpg").is_file())
            self.assertFalse((out_i2v / "keyframes" / "S01_last.jpg").exists())

            # FLF2V mode
            out_flf = tmp_path / "out_flf"
            res2 = run_script("compile_prompt.py", str(spec_path), "--mode", "flf2v", "--output-dir", str(out_flf))
            self.assertEqual(res2.returncode, 0, res2.stderr)
            zh_flf = (out_flf / "prompt_zh.txt").read_text(encoding="utf-8")
            self.assertIn("首帧与尾帧之间", zh_flf)
            self.assertTrue((out_flf / "keyframes" / "S01_first.jpg").is_file())
            self.assertTrue((out_flf / "keyframes" / "S01_last.jpg").is_file())
            plan = json.loads((out_flf / "generation_plan.json").read_text(encoding="utf-8"))
            self.assertEqual(plan["generation_mode"], "flf2v")
            self.assertEqual(len(plan["keyframes"]), 1)

    def test_authored_chinese_prompt_override_and_positive_only_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            f0 = make_dummy_jpg(tmp_path / "f0.jpg")
            spec = make_valid_spec(f0)
            spec["chinese_prompt"] = {"positive": "这是一段由模型直接撰写的流畅电影感中文提示词。"}
            for key in spec["negative_constraints"]:
                spec["negative_constraints"][key] = []
            spec["english_prompt"]["negative"] = ""
            spec_path = tmp_path / "spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")

            out_dir = tmp_path / "out_pos"
            res = run_script("compile_prompt.py", str(spec_path), "--output-dir", str(out_dir))
            self.assertEqual(res.returncode, 0, res.stderr)
            zh = (out_dir / "prompt_zh.txt").read_text(encoding="utf-8")
            en = (out_dir / "prompt_en.txt").read_text(encoding="utf-8")
            self.assertIn("流畅电影感中文提示词", zh)
            self.assertNotIn("中文负面提示词", zh)
            self.assertNotIn("English Negative Prompt", en)
            self.assertFalse((out_dir / "negative_prompt.txt").exists())

    def test_wan_word_budget_warning_surfaces_in_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            f0 = make_dummy_jpg(tmp_path / "f0.jpg")
            spec = make_valid_spec(f0)
            spec["english_prompt"]["positive"] = " ".join(["motion"] * 120)
            spec_path = tmp_path / "spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            out_dir = tmp_path / "out_wan"

            res = run_script("compile_prompt.py", str(spec_path), "--target", "wan", "--output-dir", str(out_dir))
            self.assertEqual(res.returncode, 0, res.stderr)
            plan = json.loads((out_dir / "generation_plan.json").read_text(encoding="utf-8"))
            self.assertIn("exceeding the 100-word guidance", plan["native_prompt_warning"])

    def test_all_targets_match_model_profiles_and_compile_cleanly(self) -> None:
        profiles = json.loads((SCRIPTS_DIR.parent / "references" / "model_profiles.json").read_text(encoding="utf-8"))
        for target in compile_prompt.TARGETS:
            self.assertIn(target, profiles)
            self.assertIn("supports_negative_prompt", profiles[target])
            self.assertIn("recommended_modes", profiles[target])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            f0 = make_dummy_jpg(tmp_path / "f0.jpg")
            spec = make_valid_spec(f0)
            spec["intent"]["task_mode"] = "transfer"
            spec_path = tmp_path / "spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")

            for target in ("seedance", "minimax", "kling"):
                out_dir = tmp_path / f"out_{target}"
                res = run_script("compile_prompt.py", str(spec_path), "--target", target, "--output-dir", str(out_dir))
                self.assertEqual(res.returncode, 0, res.stderr)
                plan = json.loads((out_dir / "generation_plan.json").read_text(encoding="utf-8"))
                self.assertEqual(plan["target"], target)
                self.assertEqual(plan["task_mode"], "transfer")
                expected_neg_mode = (
                    "separate_negative_prompt"
                    if profiles[target]["supports_negative_prompt"]
                    else "positive_constraints_recommended"
                )
                self.assertEqual(plan["negative_prompt_mode"], expected_neg_mode)

    def test_invalid_task_mode_rejected_by_validator(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f0 = make_dummy_jpg(Path(tmp) / "f0.jpg")
            spec = make_valid_spec(f0)
            spec["intent"]["task_mode"] = "unknown_task"
            errors = validate_spec.validate(spec)
            self.assertTrue(any("intent.task_mode" in e for e in errors))

    def test_chinese_prompt_resolves_frame_paths_and_never_leaks_paths(self) -> None:
        spec = {
            "source": {"duration_seconds": 6.0, "width": 1920, "height": 1080},
            "global": {"visual_style": "电影质感"},
            "visual_evidence": [
                {
                    "id": "E01", "shot_id": "S01", "timestamp": 0.0,
                    "path": "/private/tmp/work/probe/frames/frame_0001.jpg",
                    "role": "opening", "caption_zh": "暖橙霓虹招牌前的中景人物", "caption_en": "Medium shot under neon",
                },
                {
                    "id": "E02", "shot_id": "S01", "timestamp": 2.0,
                    "path": r"C:\Users\Alice\probe\frames\frame_0002.png",
                    "role": "ending", "caption_zh": "", "caption_en": "Character turns toward camera",
                },
            ],
            "shots": [
                {
                    "id": "S01", "start": 0.0, "end": 2.0, "shot_size": "中景", "camera_angle": "平视",
                    "opening_frame": "/private/tmp/work/probe/frames/frame_0001.jpg",
                    "ending_frame": "C:/Users/Alice/probe/frames/frame_0002.png",
                    "subject_action": "人物缓步前行", "transition_out": "cut",
                },
                {
                    "id": "S02", "start": 2.0, "end": 4.0, "shot_size": "特写", "camera_angle": "平视",
                    "opening_frame": "/unmapped/secret/path/frame_9999.jpg",
                    "ending_frame": r"D:\Private\secret_frame.webp",
                    "subject_action": "镜头推进", "transition_out": "cut",
                },
                {
                    "id": "S03", "start": 4.0, "end": 6.0, "shot_size": "远景", "camera_angle": "俯拍",
                    "opening_frame": "暖光/冷光交替的街角全景",
                    "ending_frame": "frame_orphan.jpg",
                    "subject_action": "车流穿过路口", "transition_out": "fade",
                },
            ],
        }
        self.assertFalse(compile_prompt.looks_like_file_path("暖光/冷光交替的街角全景"))
        self.assertFalse(compile_prompt.looks_like_file_path("50/50对称构图"))
        self.assertTrue(compile_prompt.looks_like_file_path("/private/tmp/frame.jpg"))
        self.assertTrue(compile_prompt.looks_like_file_path(r"C:\Users\Alice\frame.png"))
        self.assertTrue(compile_prompt.looks_like_file_path("frame_orphan.jpg"))

        for mode in ("t2v", "i2v", "flf2v"):
            compiled = compile_prompt.compile_chinese_positive(spec, mode=mode)
            for forbidden in ("/private/tmp", "C:/Users", r"C:\Users", "/unmapped", r"D:\Private", "frame_orphan.jpg", ".jpg", ".png", ".webp"):
                self.assertNotIn(forbidden, compiled)
            self.assertIn("Character turns toward camera", compiled)
            if mode in ("t2v", "flf2v"):
                self.assertIn("暖橙霓虹招牌前的中景人物", compiled)
                self.assertIn("暖光/冷光交替的街角全景", compiled)

    def test_wrapped_annotated_paths_directory_scoping_and_prose_filename_preservation(self) -> None:
        spec = {
            "source": {"duration_seconds": 6.0, "width": 1920, "height": 1080},
            "global": {"lighting": {}},
            "visual_evidence": [
                {
                    "id": "E01", "shot_id": "S01", "timestamp": 0.0,
                    "path": "C:/Users/Peregrine/work/A/evidence.jpg",
                    "role": "opening", "caption_zh": "A目录首帧雨夜霓虹街角", "caption_en": "Folder A neon street",
                },
                {
                    "id": "E02", "shot_id": "S01", "timestamp": 2.0,
                    "path": "C:/Users/Peregrine/work/frames/end_frame.jpg",
                    "role": "ending", "caption_zh": "人物驻足回望的收尾定格", "caption_en": "Ending freeze frame",
                },
            ],
            "shots": [
                {
                    "id": "S01", "start": 0.0, "end": 2.0, "shot_size": "中景", "camera_angle": "平视",
                    "opening_frame": "`C:/Users/Peregrine/work/A/evidence.jpg`",
                    "ending_frame": "参考：C:/Users/Peregrine/work/frames/end_frame.jpg（落幅）",
                    "subject_action": "主角向前行走", "transition_out": "cut",
                },
                {
                    "id": "S02", "start": 2.0, "end": 4.0, "shot_size": "近景", "camera_angle": "平视",
                    "opening_frame": "B/evidence.jpg",
                    "ending_frame": "参考：D:/Secret/unmapped_frame.png（落幅）",
                    "subject_action": "色调按 60/30/10 比例分布", "transition_out": "cut",
                },
                {
                    "id": "S03", "start": 4.0, "end": 6.0, "shot_size": "特写", "camera_angle": "俯视",
                    "opening_frame": "画面中央的屏幕显示 example.png",
                    "ending_frame": "人物在霓虹下驻足（参考：C:/Secret/leak.webp）",
                    "subject_action": "手指轻触触控板", "transition_out": "none",
                },
            ],
        }
        captions = compile_prompt.build_evidence_caption_map(spec)
        # Cross-directory same basename must NOT collide with A/evidence.jpg
        self.assertEqual(compile_prompt.resolve_frame_description("B/evidence.jpg", captions), "")
        self.assertEqual(compile_prompt.resolve_frame_description(r"B\evidence.jpg", captions), "")
        # Valid visual prose ending with an image filename must be preserved verbatim
        self.assertFalse(compile_prompt.looks_like_file_path("画面中央的屏幕显示 example.png"))
        self.assertEqual(
            compile_prompt.resolve_frame_description("画面中央的屏幕显示 example.png", captions),
            "画面中央的屏幕显示 example.png",
        )

        for mode in ("t2v", "i2v", "flf2v"):
            compiled = compile_prompt.compile_chinese_positive(spec, mode=mode)
            for forbidden in (
                "C:/Users", "D:/Secret", "C:/Secret", "evidence.jpg",
                "end_frame.jpg", "unmapped_frame.png", "leak.webp", "参考：（落幅）",
            ):
                self.assertNotIn(forbidden, compiled)
            self.assertIn("人物驻足回望的收尾定格", compiled)
            self.assertIn("人物在霓虹下驻足", compiled)
            self.assertIn("60/30/10", compiled)
            if mode in ("t2v", "flf2v"):
                # S01 gets A's caption; S02 (B/evidence.jpg) must NOT duplicate A's caption
                self.assertEqual(compiled.count("A目录首帧雨夜霓虹街角"), 1)
                self.assertIn("画面中央的屏幕显示 example.png", compiled)


    def test_frame_reference_scope_and_literal_prose(self) -> None:
        evidence = {"visual_evidence": [
            {"id": "E01", "shot_id": "S01", "path": "/用户/我的项目/首帧.jpg",
             "caption_zh": '标题显示 "60/30/10"，人物侧身（参考：/用户/我的项目/首帧.jpg）'},
            {"id": "E02", "shot_id": "S02", "path": r"\\Server\Share\我的项目\首帧.jpg",
             "caption_zh": "人物迎面走来"},
            {"id": "E03", "shot_id": "S02", "path": r"C:\Temp\Project One\end.png",
             "caption_zh": "C:/Temp/Project One/end.png", "caption_en": "Person looks back"},
        ]}
        captions = compile_prompt.build_evidence_caption_map(evidence)
        for shot, value, expected in (
            ("S01", "E01", '标题显示 "60/30/10"，人物侧身'),
            ("S02", "E01", ""),
            ("S01", "E99", ""),
            ("S01", "参考：/用户/我的项目/首帧.jpg（起幅）", '标题显示 "60/30/10"，人物侧身'),
            ("S01", "/用户/别的项目/首帧.jpg", ""),
            ("S02", "首帧.jpg", "人物迎面走来"),
            ("S02", "file://server/share/我的项目/首帧.jpg", "人物迎面走来"),
            ("S02", "file:///c:/temp/Project%20One/end.png", "Person looks back"),
            ("S01", "/Users/artist/Project One/ending frame.jpg", ""),
            ("S01", '人物说 "慢一点，见 /Users/artist/Project One/ending frame.jpg"', '人物说 "慢一点"'),
            ("S01", "画面中央显示 example.png，使用 UI/UX/AI 三个词", "画面中央显示 example.png，使用 UI/UX/AI 三个词"),
        ):
            with self.subTest(value=value, shot=shot):
                self.assertEqual(compile_prompt.resolve_frame_description(value, captions, shot_id=shot), expected)

    def test_cli_resolves_evidence_for_all_modes_and_keyframe_exports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = make_valid_spec(make_dummy_jpg(root / "首帧.jpg"), make_dummy_jpg(root / "尾帧.jpg"))
            spec["shots"][0].update(opening_frame="E01", ending_frame="E02")
            spec["visual_evidence"][0].update(timestamp=0.5, caption_zh='行人侧身，招牌写着 "60/30/10"')
            spec["visual_evidence"][1]["caption_zh"] = "人物回头（参考：/用户/我的项目/尾帧.jpg）"
            old_first = dict(spec["visual_evidence"][0], id="E00", timestamp=0.0,
                             path=str(make_dummy_jpg(root / "earlier.jpg")))
            spec["visual_evidence"].insert(0, old_first)
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            for mode in ("t2v", "i2v", "flf2v"):
                with self.subTest(mode=mode):
                    out = root / mode
                    result = run_script("compile_prompt.py", str(spec_path), "--mode", mode,
                                        "--target", "seedance", "--output-dir", str(out))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    for name in ("prompt_zh.txt", "prompt_native.txt"):
                        text = (out / name).read_text(encoding="utf-8")
                        self.assertNotIn("尾帧.jpg", text)
                        self.assertNotIn("E02", text)
                        self.assertIn("人物回头", text)
                        self.assertEqual("60/30/10" in text, mode != "i2v")
                    if mode != "t2v":
                        plan = json.loads((out / "generation_plan.json").read_text(encoding="utf-8"))
                        self.assertEqual(plan["keyframes"][0]["first_timestamp"], 0.5)
                        if mode == "flf2v":
                            self.assertEqual(plan["keyframes"][0]["last_timestamp"], 3.5)


class ProbeVideoTests(unittest.TestCase):
    def test_parse_rate_and_half_open_shot_intervals(self) -> None:
        self.assertAlmostEqual(probe_video.parse_rate("24000/1001"), 23.976023976, places=5)
        self.assertIsNone(probe_video.parse_rate("0/0"))
        frames = [{"timestamp": t, "path": f"/f_{i}.jpg"} for i, t in enumerate([0.0, 1.5, 2.0, 4.9])]
        intervals = probe_video.build_shot_intervals([2.0], 5.0, frames)
        self.assertEqual(len(intervals), 2)
        self.assertEqual(intervals[0]["start"], 0.0)
        self.assertEqual(intervals[0]["end"], 2.0)
        self.assertEqual(intervals[1]["start"], 2.0)
        self.assertEqual(intervals[1]["end"], 5.0)
        self.assertEqual(intervals[0]["ending_timestamp"], 1.5)
        self.assertEqual(intervals[1]["opening_timestamp"], 2.0)
        self.assertIsNone(probe_video.build_shot_intervals([2.0, 3.0], 5.0, frames[:2])[1]["opening_frame"])

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required for real video probing test")
    def test_probe_synthetic_video_with_contact_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            video_path = tmp_path / "测试视频.mp4"
            # Generate a 2-second 2-scene synthetic video (red then blue) with FFmpeg.
            gen = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=red:s=320x180:d=1:r=10",
                    "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=1:r=10",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                    "-map", "[v]", "-pix_fmt", "yuv420p", str(video_path),
                ],
                text=True, encoding="utf-8", errors="replace", capture_output=True,
            )
            self.assertEqual(gen.returncode, 0, gen.stderr)

            out_dir = tmp_path / "probe_out"
            res = run_script(
                "probe_video.py", str(video_path),
                "--output-dir", str(out_dir),
                "--interval", "0.5",
                "--contact-sheet",
                "--sheet-cols", "2",
                "--sheet-rows", "3",
                "--sheet-tile-width", "160",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            manifest = json.loads((out_dir / "video_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["source"]["width"], 320)
            self.assertGreaterEqual(len(manifest["frames"]), 4)
            self.assertGreaterEqual(len(manifest["contact_sheets"]), 1)
            self.assertTrue(Path(manifest["contact_sheets"][0]["path"]).is_file())
            self.assertGreaterEqual(len(manifest["shot_intervals"]), 2)

    def test_structural_similarity_invariance_and_micro_shot_merging(self) -> None:
        # Textured pattern vs brightness-lifted & scaled version -> ZNCC ~ 1.0
        base = bytearray()
        lifted = bytearray()
        inverted = bytearray()
        for i in range(probe_video.THUMB_W * probe_video.THUMB_H):
            v = 40 + ((i * 19) % 120)
            base.extend((v, v, v))
            lv = min(255, int(v * 1.35 + 40))
            lifted.extend((lv, lv, lv))
            iv = 255 - v
            inverted.extend((iv, iv, iv))

        sim_lift, metric_lift = probe_video.frame_structural_similarity(bytes(base), bytes(lifted))
        self.assertEqual(metric_lift, "zncc_luma")
        self.assertGreater(sim_lift, 0.98)

        sim_inv, _ = probe_video.frame_structural_similarity(bytes(base), bytes(inverted))
        self.assertLess(sim_inv, 0.0)

        # Flat solid red vs solid blue -> flat_rgb similarity must stay low so cut is preserved
        solid_red = bytes([220, 20, 20] * (probe_video.THUMB_W * probe_video.THUMB_H))
        solid_blue = bytes([20, 20, 220] * (probe_video.THUMB_W * probe_video.THUMB_H))
        sim_rb, metric_rb = probe_video.frame_structural_similarity(solid_red, solid_blue)
        self.assertEqual(metric_rb, "flat_rgb")
        self.assertLess(sim_rb, 0.6)

        # Metadata score parsing
        sample_meta = "frame:0 pts:6656 pts_time:0.433333\nlavfi.scene_score=1.000000\nframe:1 pts:7680 pts_time:0.5\nlavfi.scene_score=0.812500\n"
        parsed = probe_video.parse_scene_metadata(sample_meta)
        self.assertEqual(parsed, [
            {"pts": 6656, "timestamp": 0.433333, "scene_score": 1.0},
            {"pts": 7680, "timestamp": 0.5, "scene_score": 0.8125},
        ])

        # Micro-shot merging in build_shot_intervals
        frames = [{"timestamp": t, "path": f"/f_{i}.jpg"} for i, t in enumerate([0.0, 1.0, 2.0, 3.0, 4.9])]
        merged = probe_video.build_shot_intervals([0.43, 0.50, 2.0, 2.08, 2.16], 5.0, frames, min_shot_duration=0.30)
        self.assertEqual([(s["start"], s["end"]) for s in merged], [(0.0, 0.43), (0.43, 2.0), (2.0, 5.0)])

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required for flash-rejection integration test")
    def test_probe_rejects_exposure_flash_strobe_and_preserves_flash_to_cut(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 1) Issue #2 exact strobe repro: 1 continuous shot with white flash every 0.5s
            strobe = tmp_path / "strobe.mp4"
            gen1 = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=4",
                    "-vf", "geq=lum='if(gte(mod(T,0.5),0.42),255,90)':cb=128:cr=128",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(strobe),
                ],
                text=True, encoding="utf-8", errors="replace", capture_output=True,
            )
            self.assertEqual(gen1.returncode, 0, gen1.stderr)
            out1 = tmp_path / "out_strobe"
            res1 = run_script("probe_video.py", str(strobe), "--output-dir", str(out1))
            self.assertEqual(res1.returncode, 0, res1.stderr)
            m1 = json.loads((out1 / "video_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(m1["shot_intervals"]), 1)
            self.assertEqual(m1["sampling"]["scene_timestamps"], [])
            self.assertGreater(len(m1["sampling"]["scene_candidates"]), 0)
            self.assertTrue(all(not c["kept"] for c in m1["sampling"]["scene_candidates"]))

            # 2) Genuine cut hidden inside a 0.10s white flash -> 2 shots, 1 clean cut
            flash_cut = tmp_path / "flash_cut.mp4"
            gen2 = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1.8",
                    "-f", "lavfi", "-i", "color=c=white:s=320x180:r=30:d=0.10",
                    "-f", "lavfi", "-i", "smptebars=size=320x180:rate=30:duration=1.8",
                    "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
                    "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(flash_cut),
                ],
                text=True, encoding="utf-8", errors="replace", capture_output=True,
            )
            self.assertEqual(gen2.returncode, 0, gen2.stderr)
            out2 = tmp_path / "out_flash_cut"
            res2 = run_script("probe_video.py", str(flash_cut), "--output-dir", str(out2))
            self.assertEqual(res2.returncode, 0, res2.stderr)
            m2 = json.loads((out2 / "video_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(m2["shot_intervals"]), 2)
            self.assertEqual(len(m2["sampling"]["scene_timestamps"]), 1)
            self.assertAlmostEqual(m2["shot_intervals"][0]["ending_timestamp"], 53 / 30)
            self.assertAlmostEqual(m2["shot_intervals"][1]["opening_timestamp"], 57 / 30)

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required for fast-cut & pan+flash integration test")
    def test_fast_insert_cut_toggle_bypass_and_camera_pan_with_flashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # 1) Genuine 0.20s insert cut (A -> B 0.20s -> A): both cuts [1.2, 1.4] must survive
            fast_insert = tmp_path / "fast_insert_020s.mp4"
            gen_insert = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1.20",
                    "-f", "lavfi", "-i", "smptebars=size=320x180:rate=30:duration=0.20",
                    "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1.20",
                    "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
                    "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(fast_insert),
                ],
                text=True, encoding="utf-8", errors="replace", capture_output=True,
            )
            self.assertEqual(gen_insert.returncode, 0, gen_insert.stderr)

            out_default = tmp_path / "out_insert_default"
            res_default = run_script("probe_video.py", str(fast_insert), "--output-dir", str(out_default))
            self.assertEqual(res_default.returncode, 0, res_default.stderr)
            m_default = json.loads((out_default / "video_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m_default["sampling"]["scene_timestamps"], [1.2, 1.4])
            self.assertEqual(len(m_default["shot_intervals"]), 3)

            # Explicitly disabling both switches (--min-shot-duration 0 --flash-corr-threshold 1)
            # must preserve all raw FFmpeg cuts verbatim, even on a 2-frame (0.067s) micro-insert.
            micro_insert = tmp_path / "micro_insert_2frames.mp4"
            gen_micro = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1.00",
                    "-f", "lavfi", "-i", "color=c=white:s=320x180:rate=30:duration=0.067",
                    "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1.00",
                    "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
                    "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(micro_insert),
                ],
                text=True, encoding="utf-8", errors="replace", capture_output=True,
            )
            self.assertEqual(gen_micro.returncode, 0, gen_micro.stderr)

            out_bypass = tmp_path / "out_micro_bypass"
            res_bypass = run_script(
                "probe_video.py",
                str(micro_insert),
                "--output-dir", str(out_bypass),
                "--min-shot-duration", "0",
                "--flash-corr-threshold", "1",
            )
            self.assertEqual(res_bypass.returncode, 0, res_bypass.stderr)
            m_bypass = json.loads((out_bypass / "video_manifest.json").read_text(encoding="utf-8"))
            raw_ts = [c["timestamp"] for c in m_bypass["sampling"]["scene_candidates"]]
            self.assertGreaterEqual(len(raw_ts), 2)
            self.assertEqual(m_bypass["sampling"]["scene_timestamps"], raw_ts)
            self.assertEqual(len(m_bypass["shot_intervals"]), len(raw_ts) + 1)

            # 2) Continuous camera pan + two short exposure pulses (both eq boost & full whiteout) -> 1 shot
            for suffix, flash_vf in (
                ("eq_pulses", "eq=brightness=0.75:contrast=1.5:enable='between(t,1.00,1.05)+between(t,1.30,1.35)'"),
                ("whiteout_pulses", "geq=lum='if(between(T,1.00,1.05)+between(T,1.30,1.35),255,lum(X,Y))':cb=128:cr=128"),
            ):
                pan_clip = tmp_path / f"pan_{suffix}.mp4"
                vf = f"crop=320:180:x='(iw-320)*t/2.4':y=0,{flash_vf},format=yuv420p"
                gen_pan = subprocess.run(
                    [
                        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=size=960x180:rate=30:duration=2.40",
                        "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(pan_clip),
                    ],
                    text=True, encoding="utf-8", errors="replace", capture_output=True,
                )
                self.assertEqual(gen_pan.returncode, 0, gen_pan.stderr)
                out_pan = tmp_path / f"out_pan_{suffix}"
                res_pan = run_script("probe_video.py", str(pan_clip), "--output-dir", str(out_pan))
                self.assertEqual(res_pan.returncode, 0, res_pan.stderr)
                m_pan = json.loads((out_pan / "video_manifest.json").read_text(encoding="utf-8"))
                self.assertGreaterEqual(len(m_pan["sampling"]["scene_candidates"]), 4)
                self.assertEqual(m_pan["sampling"]["scene_timestamps"], [], f"Unexpected cut on {suffix}: {m_pan['sampling']}")
                self.assertEqual(len(m_pan["shot_intervals"]), 1)

            pan_slow = tmp_path / "slow_pan.mp4"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                "testsrc2=size=640x180:rate=30:duration=3", "-vf",
                r"crop=320:180:x=min(t*125\,320):y=0,"
                "eq=brightness=0.6:enable='between(t,1.0,1.10)+between(t,1.25,1.35)'",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(pan_slow),
            ], check=True, capture_output=True)
            out = tmp_path / "out_slow_pan"
            result = run_script("probe_video.py", str(pan_slow), "--output-dir", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((out / "video_manifest.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(manifest["sampling"]["scene_candidates"]), 4)
            self.assertEqual(manifest["sampling"]["scene_timestamps"], [])

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required for boundary frame integration test")
    def test_short_cut_and_exact_export_with_variable_frame_spacing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "vfr.mp4"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=red:s=320x180:r=10:d=1.2",
                "-f", "lavfi", "-i", "color=blue:s=320x180:r=10:d=0.2",
                "-f", "lavfi", "-i", "color=red:s=320x180:r=10:d=1.2",
                "-filter_complex", r"[0:v][1:v][2:v]concat=n=3:v=1:a=0,select=not(eq(n\,11)+eq(n\,13))[v]",
                "-map", "[v]", "-fps_mode", "passthrough", "-c:v", "libx264", str(source),
            ], check=True, capture_output=True)
            out = root / "probe"
            result = run_script("probe_video.py", str(source), "--output-dir", str(out), "--max-frames", "5")
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((out / "video_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["sampling"]["scene_timestamps"], [1.2, 1.4])
            self.assertEqual(manifest["sampling"]["scene_candidates"][1]["candidate_source"], "adjacent_frame_change")
            self.assertEqual(len(manifest["frames"]), 5)
            previous, insert, following = manifest["shot_intervals"]
            self.assertEqual(previous["ending_timestamp"], 1.0)
            self.assertEqual(insert["opening_timestamp"], 1.2)
            self.assertEqual(insert["ending_frame"], insert["opening_frame"])
            self.assertEqual(following["opening_timestamp"], 1.4)
            for frame, channel in ((previous["ending_frame"], 0), (insert["opening_frame"], 2),
                                   (following["opening_frame"], 0)):
                rgb = subprocess.run([
                    "ffmpeg", "-loglevel", "error", "-i", frame, "-vf", "scale=1:1,format=rgb24",
                    "-frames:v", "1", "-threads:v", "1", "-f", "rawvideo", "-",
                ], check=True, capture_output=True).stdout
                self.assertEqual(rgb.index(max(rgb)), channel)
            out_min = root / "minimum"
            result = run_script("probe_video.py", str(source), "--output-dir", str(out_min),
                                "--min-shot-duration", "0.3")
            self.assertEqual(result.returncode, 0, result.stderr)
            limited = json.loads((out_min / "video_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(limited["sampling"]["scene_timestamps"], [1.2])
            self.assertEqual([shot["start"] for shot in limited["shot_intervals"]], [0.0, 1.2])
            self.assertEqual(limited["sampling"]["scene_candidates"][1]["reason"], "below_min_shot_duration")

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required for fast-cut integration test")
    def test_preserves_short_textured_and_bright_inserts_and_similar_hard_cut(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, rate, outer, insert, expected in (
                ("low_fps", 10, "smptebars", "testsrc2", [1.2, 1.4]),
                ("graphic", 30, "smptebars", "color=c=white", [1.2, 1.4]),
                ("small_graphic", 30, "smptebars", "color=c=white", [1.2, 1.4]),
                ("reframe", 30, "nullsrc", "nullsrc", [1.2]),
            ):
                with self.subTest(name=name):
                    video = root / f"{name}.mp4"
                    def source_filter(kind: str, duration: float) -> str:
                        separator = ":" if "=" in kind else "="
                        return f"{kind}{separator}size=320x180:rate={rate}:duration={duration}"

                    if name == "reframe":
                        stripe = r",geq=lum='if(lt(mod(X\,28)\,14)\,220\,30)':cb=128:cr=128"
                        sources = [source_filter(outer, 1.2) + stripe,
                                   source_filter(insert, 1.2) + stripe.replace("mod(X", "mod(X+14")]
                    else:
                        middle = source_filter(insert, 0.2)
                        if insert.startswith("color="):
                            size = 12 if name == "small_graphic" else 48
                            middle += f",drawbox=x=146:y=64:w={size}:h={size}:color=black:t=fill"
                        sources = [source_filter(outer, 1.2), middle, source_filter(outer, 1.2)]
                    inputs = [arg for source in sources for arg in ("-f", "lavfi", "-i", source)]
                    streams = "".join(f"[{index}:v]" for index in range(len(sources)))
                    subprocess.run([
                        "ffmpeg", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex",
                        f"{streams}concat=n={len(sources)}:v=1:a=0[v]", "-map", "[v]",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video),
                    ], check=True, capture_output=True)
                    out = root / name
                    result = run_script("probe_video.py", str(video), "--output-dir", str(out))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    manifest = json.loads((out / "video_manifest.json").read_text(encoding="utf-8"))
                    self.assertEqual(manifest["sampling"]["scene_timestamps"], expected)


class ClosedLoopTests(unittest.TestCase):
    def test_secret_redaction_and_weighted_score_parsing(self) -> None:
        cmd = ["python", "gen.py", "--api-key", "sk-12345", "--token=secret99", "--seed", "42"]
        red = closed_loop.redacted(cmd)
        self.assertEqual(red, ["python", "gen.py", "--api-key", "<redacted>", "--token=<redacted>", "--seed", "42"])

    def test_closed_loop_reaches_target_score_with_mock_adapters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ref = tmp_path / "ref.mp4"
            ref.write_bytes(b"fake-video-bytes")
            prompt = tmp_path / "prompt.txt"
            prompt.write_text("初始提示词", encoding="utf-8")

            gen_script = tmp_path / "mock_gen.py"
            gen_script.write_text(
                "import sys; from pathlib import Path; Path(sys.argv[1]).write_bytes(b'cand')\n",
                encoding="utf-8",
            )
            eval_script = tmp_path / "mock_eval.py"
            eval_script.write_text(
                "import json, sys; from pathlib import Path; "
                "Path(sys.argv[1]).write_text(json.dumps({'scores': {"
                "'semantic': 0.9, 'composition': 0.9, 'motion': 0.9, 'camera': 0.9, "
                "'style': 0.9, 'temporal': 0.9, 'audio': 0.9}}), encoding='utf-8')\n",
                encoding="utf-8",
            )
            cfg = {
                "target": {"model": "wan2.2-t2v", "version": "test-v1"},
                "generator": {"candidate_extension": ".mp4", "command": [sys.executable, str(gen_script), "{candidate_path}"]},
                "evaluator": {"command": [sys.executable, str(eval_script), "{score_file}"]},
                "candidates_per_iteration": 1,
                "max_iterations": 2,
                "target_score": 0.85,
            }
            cfg_path = tmp_path / "cfg.json"
            cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
            out_dir = tmp_path / "loop_out"

            res = run_script(
                "closed_loop.py",
                "--config", str(cfg_path),
                "--reference", str(ref),
                "--prompt", str(prompt),
                "--output-dir", str(out_dir),
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            ledger = json.loads((out_dir / "ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger["status"], "complete")
            self.assertEqual(ledger["stop_reason"], "target_score_reached")
            self.assertAlmostEqual(ledger["best_aggregate"], 0.9, places=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
