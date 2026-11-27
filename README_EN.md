<div align="center">

<img src="assets/hero-banner.jpg" alt="Video Prompt Reverse — Reverse-Engineer Reference Videos into Multi-Shot Prompts and Keyframes" width="100%" />

# Video Prompt Reverse

**Reverse-engineer reference videos into time-coded shot specs, timestamped evidence frames, and model-ready prompts across T2V, I2V, and first-last-frame workflows**

[简体中文](README.md) · English

[![Agent Skill](https://img.shields.io/badge/Agent_Skill-Codex_%7C_Claude_Code-2ea44f)](#quick-start) [![Targets](https://img.shields.io/badge/Models-7_Video_Targets-4f46e5)](#supported-video-models) [![Modes](https://img.shields.io/badge/Modes-T2V_%7C_I2V_%7C_FLF2V-orange)](#four-task-modes--three-generation-modes) [![Tests](https://img.shields.io/badge/Tests-15_Cases_Passing-brightgreen)](#validation--automated-tests) [![License: MIT](https://img.shields.io/badge/License-MIT-lightgrey)](LICENSE)

*More than a video summary — runs deterministic FFmpeg shot probing and timestamped contact sheets, compiles clean bilingual prompts for Seedance, Kling, MiniMax, Veo, Wan, and Sora, and pairs naturally with `$image-prompt-reverse` for I2V pipelines.*

[Why This Tool](#why-not-use-a-plain-video-summary-as-a-prompt) · [Modes](#four-task-modes--three-generation-modes) · [Supported Models](#supported-video-models) · [Architecture](#deterministic-pipeline--architecture) · [Two-Skill Synergy](#two-skill-synergy-with-image-prompt-reverse) · [Quick Start](#quick-start) · [Tests](#validation--automated-tests)

</div>

---

## Why Not Use a Plain Video Summary as a Prompt?

Asking a general vision model to "write a prompt for this video" usually drops cut timings, blurs subject motion with camera motion, and wastes I2V token budget repeating static details already locked in the opening frame. `video-prompt-reverse` pairs deterministic probing scripts with a strict shot contract:

| Common Failure Mode | Plain Video Summary / Single Prompt | **Video Prompt Reverse** |
| :--- | :--- | :--- |
| **Missed Cuts & Pacing** | Broad plot recap with no timestamps or transition beats | **FFmpeg Shot Probing + Contact Sheets**: Detects scene cuts, builds timestamped grid sheets, and maps candidate shot intervals |
| **Subject vs. Camera Blur** | Mixes subject movement with camera push/pan | **Structured Shot Contract**: Separates opening state, motion trajectory, camera speed, lighting shift, and audio cues per shot |
| **Wasted I2V Budget** | Repeats clothing and static scenery even with a first frame | **T2V / I2V / FLF2V Split**: Drops static anchors in I2V/FLF2V and automatically exports clean per-shot keyframes |
| **Model Mismatches** | Forces one prompt format and dumps negatives everywhere | **7 Target Profiles**: Adapts language, audio emphasis, and `supports_negative_prompt` per model |
| **Hard-to-Fix Drifts** | Rewriting the whole prompt breaks shots that already worked | **Interactive Repair + Bounded Loop**: Supports both web-UI side-by-side patching and CLI multi-round weighted optimization |
| **Unverifiable Output** | Invents lens specs and off-screen details without evidence | **SHA-256 Evidence Ledger**: Displays unedited source frames, flags uncertainties, and never claims to recover an "original prompt" |

---

## Four Task Modes & Three Generation Modes

### 1. Pick a Task Mode

| Task Mode | Example Request | How the Skill Handles It |
| :--- | :--- | :--- |
| **Recreate** (default) | `Use $video-prompt-reverse on this clip and compile prompts for Google Veo.` | Produces a full time-coded shot table, visual evidence gallery, and aligned Chinese + English prompt packs |
| **Transfer** | `Borrow the camera push-in rhythm and warm/cool lighting from this ad, but swap the subject to a barista.` | Strips original people, brands, logos, and plot while transferring camera choreography, pacing, and lighting grammar |
| **Interactive Repair** | `Here is the reference clip and my Kling render. Shot 2 pans the wrong way — revise only that shot.` | Probes both clips at matching timestamps, isolates the 1–2 root-cause deviations, and patches only the affected clauses |
| **Bounded Loop** | Configure `closed_loop.py` with local GPU (e.g., Wan 2.2) or API CLI adapters | Runs deterministic multi-round generation with 7-dim weighted scoring, plateau early stopping, and secret redaction |

### 2. Pick a Generation Mode (`--mode`)

- **`t2v` (Text-to-Video, default)**: Complete description covering subject anchors, wardrobe, environment layers, lighting, palette, shot actions, camera motion, and audio.
- **`i2v` (Image-to-Video)**: Assumes the opening reference frame locks static appearance; focuses strictly on **motion trajectory, expression/lighting changes, camera movement, and audio**, and exports `keyframes/S01_first.jpg`.
- **`flf2v` (First-Last-Frame-to-Video)**: Describes the **transition path, intermediate beats, and camera choreography** connecting the opening frame to the closing frame, exporting both `S01_first.jpg` and `S01_last.jpg`.

---

## Supported Video Models

| `--target` | Platform / Model | Native Language | Recommended Modes | Dedicated Negatives | Adapter Focus |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `seedance` | **Seedance (即梦)** | ZH / EN | `t2v / i2v / flf2v` | No (positive cues) | Chronological motion beats, pacing, and optional `@image1 / @video1` asset binding |
| `kling` | **Kling (可灵 AI)** | ZH / EN | `t2v / i2v / flf2v` | Yes | Multi-shot storyboard blocks, identity/element anchors, and ordered native dialogue |
| `minimax` | **MiniMax Hailuo (海螺 / H3)** | EN / ZH | `t2v / i2v` | No (positive cues) | Grounded camera-move choreography (≤2–3 combined moves/shot) and motion-first I2V |
| `veo` | **Google Veo** | EN | `t2v / i2v / flf2v` | No (positive cues) | Cinematic prose, ~8s coherent units, and first-class **Dialogue / SFX / Ambience** cues |
| `wan` | **Wan (通义万相)** | EN / ZH | `t2v / i2v / flf2v` | Yes | Action/camera-first ordering, strict I2V de-duplication, and 100-word English budget warning |
| `sora` | **OpenAI Sora** | EN | `t2v / i2v` | No (positive cues) | Chronological narrative prose emphasizing physical realism and atmospheric depth |
| `generic` | **Universal Target** | ZH + EN | `t2v / i2v / flf2v` | Optional | Semantically aligned bilingual prompt bundles plus full shot breakdown table |

---

## Deterministic Pipeline & Architecture

<div align="center">
  <img src="assets/architecture-workflow.svg" alt="Video Prompt Reverse deterministic pipeline and multi-model architecture" width="100%" />
</div>

Rather than asking an LLM to guess timestamps blindly, the Skill ships with four **Python standard-library scripts** (only `probe_video.py` calls system `ffmpeg` / `ffprobe`):

1. **[`scripts/probe_video.py`](scripts/probe_video.py)** — Hashes the source video, samples regular intervals + scene cuts, builds **timestamped grid contact sheets** (`--contact-sheet`), extracts candidate `shot_intervals`, and optionally exports 16 kHz mono WAV audio.
2. **[`scripts/validate_spec.py`](scripts/validate_spec.py)** — Validates shot contract invariants (non-overlapping intervals, 64-char hex SHA-256, chronological evidence frames, `task_mode` / `generation_mode`, and negative-prompt rules).
3. **[`scripts/compile_prompt.py`](scripts/compile_prompt.py)** — Compiles paste-ready `prompt_zh.txt`, `prompt_en.txt`, `prompt_native.txt`, `timeline.md`, `evidence_gallery.md`, `keyframes/` (for I2V/FLF2V), `generation_plan.json`, and `reproducibility.json`.
4. **[`scripts/closed_loop.py`](scripts/closed_loop.py)** — Runs bounded generator-evaluator-rewriter loops with locked configs, deterministic seeds, early stopping, and automatic CLI secret redaction.

<details>
<summary><b>Preview: Compiled output directory and T2V vs. I2V compilation difference</b></summary>

#### Typical Compiled Output Directory
```text
output/
├── prompt_zh.txt           # Paste-ready Chinese positive (+ optional negative) bundle
├── prompt_en.txt           # Semantically aligned English positive (+ optional negative) bundle
├── prompt_native.txt       # Clean target-native prompt (zero meta-commentary prefixes)
├── timeline.md             # Chronological Markdown shot breakdown table
├── evidence_gallery.md     # Curated gallery of unedited source evidence frames
├── evidence_frames/        # Copied source evidence frames
├── keyframes/              # Exported per-shot first/last frames in I2V / FLF2V modes
├── generation_plan.json    # Target profile, mode, negative strategy, and warnings
└── reproducibility.json    # SHA-256 hashes for source, prompts, evidence, and keyframes
```

#### T2V vs. I2V Output Focus
- **`--mode t2v`**: Full scene anchors (visual style, subject archetype, wardrobe materials, environment depth, lighting, color palette) followed by chronological shot motion and audio.
- **`--mode i2v`**: Drops static wardrobe/environment anchors already fixed by the reference keyframe, leads immediately with motion trajectories, camera choreography, lighting transitions, and audio, and exports `keyframes/S01_first.jpg`.

</details>

---

## Two-Skill Synergy with `$image-prompt-reverse`

In production AI video workflows, **first-frame conditioning + I2V** consistently outperforms text-only T2V on visual fidelity and framing. This Skill pairs directly with [**`image-prompt-reverse`**](https://github.com/LunarXuan/image-prompt-reverse):

1. Run **`$video-prompt-reverse --mode i2v`** on the reference clip to export clean opening keyframes (`keyframes/S01_first.jpg`) and a motion-first I2V prompt.
2. Hand `S01_first.jpg` to [**`$image-prompt-reverse`**](https://github.com/LunarXuan/image-prompt-reverse) (using layout transfer or style transfer) to generate a clean, original opening frame with a new subject or aesthetic.
3. Feed the new opening frame + this Skill's `i2v` prompt into Seedance, Kling, MiniMax, Veo, or Wan to recreate the original camera choreography and pacing on brand-new content.

---

## Quick Start

### 1. Installation (Codex, Claude Code & Agent Skills Compatible)

**Option A: Install directly in Codex via `$skill-installer` (recommended)**

```text
Use $skill-installer to install video-prompt-reverse from the GitHub
repository LunarXuan/video-prompt-reverse. I will invoke $video-prompt-reverse
in a new task after installation.
```

**Option B: Clone into your local skills directory**

```bash
# OpenAI Codex (macOS / Linux)
git clone https://github.com/LunarXuan/video-prompt-reverse.git ~/.codex/skills/video-prompt-reverse

# OpenAI Codex (Windows PowerShell)
git clone https://github.com/LunarXuan/video-prompt-reverse.git "$env:USERPROFILE\.codex\skills\video-prompt-reverse"

# Claude Code (Open Agent Skills layout)
git clone https://github.com/LunarXuan/video-prompt-reverse.git ~/.claude/skills/video-prompt-reverse
```

> Install `ffmpeg` / `ffprobe` on your `PATH` to enable automatic frame sampling, scene-cut detection, and contact sheets. All Python scripts run on the **Python 3.9+ standard library** with zero `pip install` dependencies.

### 2. CLI Cheat Sheet

```bash
# 1. Probe video, detect cuts, and generate timestamped 4x3 contact sheet(s)
python scripts/probe_video.py reference.mp4 --output-dir work/probe --contact-sheet

# 2. Validate a structured shot specification (schema 1.2 / 1.3)
python scripts/validate_spec.py work/spec.json

# 3. Compile target-ready prompt packages (--target and --mode t2v/i2v/flf2v)
python scripts/compile_prompt.py work/spec.json --target veo --mode i2v --output-dir outputs/veo_i2v

# 4. Optional: Run a bounded automated optimization loop (start from references/closed_loop_config.example.json)
python scripts/closed_loop.py --config work/loop_config.json --reference reference.mp4 \
  --prompt outputs/veo_i2v/prompt_native.txt --output-dir outputs/loop_run
```

---

## Validation & Automated Tests

The repository includes **15 automated unit and integration tests** ([`scripts/test_video_prompt_reverse.py`](scripts/test_video_prompt_reverse.py)) covering schema validation, empty-label regression, clean `prompt_native.txt` compilation, all 7 model profiles, T2V/I2V/FLF2V keyframe exports, Wan word-budget warnings, secret redaction, mock closed-loop ledgers, and real FFmpeg probing with contact sheets:

```bash
python -B scripts/test_video_prompt_reverse.py
```

---

## Repository Structure

```text
video-prompt-reverse/
├── README.md                                  # Simplified Chinese README
├── README_EN.md                               # English README
├── SKILL.md                                   # Skill entry point: 4 task modes, T2V/I2V/FLF2V & synergy
├── LICENSE                                    # MIT License
├── agents/
│   └── openai.yaml                            # Codex invocation metadata
├── assets/
│   ├── hero-banner.jpg                        # Editorial hero architecture banner
│   └── architecture-workflow.svg              # Deterministic pipeline & multi-model SVG diagram
├── references/
│   ├── analysis-contract.md                   # Schema v1.3 shot contract & bilingual output rules
│   ├── model_profiles.json                    # 7 target model profiles & negative-prompt capabilities
│   ├── model-adapters.md                      # Model-native authoring & T2V/I2V/FLF2V guidelines
│   ├── optimization-loop.md                   # 7-dimension scoring & bounded loop protocol
│   └── closed_loop_config.example.json        # Sample adapter config for closed_loop.py
└── scripts/
    ├── probe_video.py                         # FFmpeg probing, cut intervals & timestamped contact sheets
    ├── validate_spec.py                       # Temporal & structural spec validation
    ├── compile_prompt.py                      # Multi-model, multi-mode prompt & keyframe compiler
    ├── closed_loop.py                         # Bounded optimization orchestrator with secret redaction
    └── test_video_prompt_reverse.py           # 15 unit & real FFmpeg integration tests
```

---

## Scope, Community & License

- **Scope Notice**: This tool produces evidence-backed **reverse-engineered generation specifications**, not a claim to recover a video's original prompt. Text prompts target semantic and cinematic fidelity; use I2V/FLF2V keyframes or structural controls when strict identity or pixel alignment is required.
- **Companion Skill**: Pair with [**image-prompt-reverse**](https://github.com/LunarXuan/image-prompt-reverse) for an end-to-end keyframe restyle/layout transfer → I2V motion workflow.
- **Community**: Visit [LINUX DO](https://linux.do/) to explore open-source tools, AI workflows, and community discussions.
- **License**: Released under the [MIT License](LICENSE).
