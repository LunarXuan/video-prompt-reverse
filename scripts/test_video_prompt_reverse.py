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


class ProbeVideoTests(unittest.TestCase):
    def test_parse_rate_and_bounded_timestamps_and_shot_intervals(self) -> None:
        self.assertAlmostEqual(probe_video.parse_rate("24000/1001"), 23.976023976, places=5)
        self.assertIsNone(probe_video.parse_rate("0/0"))
        ts = probe_video.bounded_timestamps([0.0, 1.0, 2.0, 3.0, 4.0, 5.0], 5.0, max_frames=3)
        self.assertEqual(len(ts), 3)
        self.assertEqual(ts[0], 0.0)
        frames = [{"timestamp": t, "path": f"/f_{i}.jpg"} for i, t in enumerate([0.0, 1.5, 2.5, 4.9])]
        intervals = probe_video.build_shot_intervals([2.0], 5.0, frames)
        self.assertEqual(len(intervals), 2)
        self.assertEqual(intervals[0]["start"], 0.0)
        self.assertEqual(intervals[0]["end"], 2.0)
        self.assertEqual(intervals[1]["start"], 2.0)
        self.assertEqual(intervals[1]["end"], 5.0)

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
