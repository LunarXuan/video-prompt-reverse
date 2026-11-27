<div align="center">

<img src="assets/hero-banner.jpg" alt="Video Prompt Reverse — Reverse-Engineer Reference Videos into Multi-Shot Prompts and Keyframes" width="100%" />

# Video Prompt Reverse · 视频反推提示词

**把参考视频拆解为逐镜头规格、带时间戳证据帧与适配主流视频模型的成品提示词（支持 T2V / I2V / 首尾帧）**

简体中文 · [English](README_EN.md)

[![Agent Skill](https://img.shields.io/badge/Agent_Skill-Codex_%7C_Claude_Code-2ea44f)](#快速开始) [![Targets](https://img.shields.io/badge/Models-7_Video_Targets-4f46e5)](#支持的目标模型与适配策略) [![Modes](https://img.shields.io/badge/Modes-T2V_%7C_I2V_%7C_FLF2V-orange)](#四大交互模式与三种生成形态) [![Tests](https://img.shields.io/badge/Tests-15_Cases_Passing-brightgreen)](#验证与自动化测试) [![License: MIT](https://img.shields.io/badge/License-MIT-lightgrey)](LICENSE)

*不是泛泛的视频剧情总结——用 FFmpeg 抽取带时间戳接触表与分镜关键帧，编译适配 Seedance / 可灵 / 海螺 / Veo / Wan / Sora 的中英提示词包，并支持成片定点修词与 `$image-prompt-reverse` 双 Skill 联动。*

[核心差异](#为什么不用普通视频总结直接当提示词) · [模式速查](#四大交互模式与三种生成形态) · [支持模型](#支持的目标模型与适配策略) · [流水线架构](#确定性脚本流水线与架构) · [双 Skill 联动](#与-image-prompt-reverse-的双-skill-联动) · [快速开始](#快速开始) · [自动化测试](#验证与自动化测试)

</div>

---

## 为什么不用“普通视频总结”直接当提示词？

直接让大模型看一段视频“帮我写个生视频提示词”，往往会漏掉切镜时间、分不清主体移动还是机位移动，甚至在图生视频（I2V）场景里把大量字数浪费在重复描述首帧外观上。`video-prompt-reverse` 用确定性脚本和结构化契约解决这些问题：

| 常见痛点 | 普通视频总结 / 单段 Prompt | **Video Prompt Reverse** |
| :--- | :--- | :--- |
| **漏掉切镜** | 笼统概括剧情，丢失具体时间轴和转场节点 | **FFmpeg 镜头探测 + 接触表**：自动检测转场、导出带时间戳网格图与候选分镜区间 |
| **运镜混淆** | 把人物走近和镜头推近混为一谈 | **逐镜头结构化契约**：强制分离起始画面、主体轨迹、运镜速度、光线变化与音频线索 |
| **I2V 冗长** | 图生视频时仍大段复述服装和背景，导致画面漂移 | **T2V / I2V / FLF2V 分流**：I2V 剥离静态外观聚焦动态与运镜，并自动导出干净首尾帧 |
| **语法错配** | 一套提示词通吃，给无负面词模型硬塞负面清单 | **7 大目标模型适配**：按模型语言、音频能力与 `supports_negative_prompt` 自动切换写法 |
| **难定点改** | 生成跑偏后只能整段重写，好不容易对的镜头又崩了 | **轻量人机修词 + 自动化闭环**：既支持贴回成片定点改句，也支持 CLI 多轮加权打分闭环 |
| **难以溯源** | 无证据帧、无校验，容易脑补焦段和画面外动作 | **SHA-256 证据溯源**：展示未修改原视频证据帧，显式标注不确定项，拒绝宣称还原“原提示词” |

---

## 四大交互模式与三种生成形态

### 1. 按你的任务选交互模式

| 任务模式 | 典型调用示例 | 核心处理方式 |
| :--- | :--- | :--- |
| **整片复现**<br/><sub>默认</sub> | `用 $video-prompt-reverse 反推这段视频，输出适配即梦 Seedance 的分镜和提示词。` | 完整拆解时间轴、镜头语言、动作与声音，输出中英双语提示词包与证据帧画廊 |
| **风格迁移** | `借用这段广告的推镜节奏和冷暖打光，把主体换成手冲咖啡师。` | 剥离原视频的人物、品牌、Logo 与具体剧情，仅保留镜头调度、节奏与视觉语法 |
| **成片修词** | `这是原视频和我用可灵生成的成片，第 2 镜推镜方向反了，请只修这一镜。` | 对两段视频抽同时间戳对比帧，定位 1–2 处根因偏差，保住已生效段落只改问题句 |
| **自动闭环** | 配置 `closed_loop.py` 接入本地 GPU（如 Wan 2.2）或 API 脚本 | 按 7 维加权评分（语义/构图/运动/运镜/风格/一致性/音频）自动多轮生成并防死循环 |

### 2. 按生成形态选 `--mode`

- **`t2v`（文生视频，默认）**：完整输出主体外观、服装材质、环境层次、光线色彩、逐镜头动态与音效。
- **`i2v`（首帧图生视频）**：假设首帧已锁定静态外观，提示词聚焦 **动作轨迹、表情与光线变化、运镜与音效**，并自动导出每镜 `keyframes/S01_first.jpg`。
- **`flf2v`（首尾帧图生视频）**：聚焦起幅与落幅之间的 **过渡路径、中段动作与运镜衔接**，并自动导出 `S01_first.jpg` 与 `S01_last.jpg`。

---

## 支持的目标模型与适配策略

| 目标参数 | 对应平台/模型 | 原生语言 | 推荐模式 | 负面词策略 | 专项适配重点 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `seedance` | **Seedance（即梦）** | 中文 / 英文 | `t2v / i2v / flf2v` | 正向约束 | 结构化时间节拍、运动节奏与可选 `@图片1/@视频1` 参考素材角色绑定 |
| `kling` | **Kling（可灵 AI）** | 中文 / 英文 | `t2v / i2v / flf2v` | 独立负面词 | 多镜头分镜块（时长/景别/视角/运镜）、主体锚点与原生音频对白顺序 |
| `minimax` | **MiniMax Hailuo（海螺 / H3）** | 英文 / 中文 | `t2v / i2v` | 正向约束 | 显式运镜语法（单镜限制 ≤2–3 组兼容运镜）与 I2V 动态优先描述 |
| `veo` | **Google Veo** | 英文 | `t2v / i2v / flf2v` | 正向约束 | 电影感长句、约 8 秒连贯单元切分，将 **Dialogue / SFX / Ambience** 作为一等要素 |
| `wan` | **Wan（通义万相）** | 英文 / 中文 | `t2v / i2v / flf2v` | 独立负面词 | 动态与运镜前置、I2V 严控静态重复，提供 100 词精简英文原生词预警 |
| `sora` | **OpenAI Sora** | 英文 | `t2v / i2v` | 正向约束 | 强调物理真实感、空间连贯与氛围的时间顺序电影感叙述 |
| `generic` | **通用视频模型** | 中文 + 英文 | `t2v / i2v / flf2v` | 按需可选 | 语义严格对齐的双语通用提示词包与完整分镜表 |

---

## 确定性脚本流水线与架构

<div align="center">
  <img src="assets/architecture-workflow.svg" alt="Video Prompt Reverse 确定性脚本与多模型编译架构图" width="100%" />
</div>

本 Skill 不靠纯大模型“凭感觉猜时间戳”，而是内置 4 个零第三方依赖的 **Python 标准库脚本**（仅 `probe_video.py` 调用系统 `ffmpeg / ffprobe`）：

1. **[`scripts/probe_video.py`](scripts/probe_video.py)**：计算原视频 SHA-256，按固定步长 + 场景切换阈值抽帧，自动生成 **带时间戳角标的网格接触表**（`--contact-sheet`）、候选镜头区间（`shot_intervals`）及可选 `16kHz` 单声道音频。
2. **[`scripts/validate_spec.py`](scripts/validate_spec.py)**：校验逐镜头 JSON 契约（非重叠时间轴、置信度范围、64 位十六进制 SHA-256、证据帧时间顺序、`task_mode` / `generation_mode` 与无负面词规则）。
3. **[`scripts/compile_prompt.py`](scripts/compile_prompt.py)**：按 `--target` 和 `--mode` 编译纯净无污染的 `prompt_zh.txt`、`prompt_en.txt`、`prompt_native.txt`、`timeline.md`、`evidence_gallery.md`、`keyframes/`（I2V/FLF2V）与带全文件哈希的 `reproducibility.json`。
4. **[`scripts/closed_loop.py`](scripts/closed_loop.py)**：面向自动化实验的有界闭环编排器，锁定配置与随机种子，支持目标分早停、平台期早停与 CLI 密钥自动脱敏。

<details>
<summary><b>展开查看编译输出示例（T2V vs I2V 差异与输出目录）</b></summary>

#### 典型编译输出目录
```text
output/
├── prompt_zh.txt           # 直接可复制的中文正向（+可选负面）提示词包
├── prompt_en.txt           # 语义对齐的英文正向（+可选负面）提示词包
├── prompt_native.txt       # 按目标模型原生语言输出的纯净提示词（无中文元前缀）
├── timeline.md             # 逐镜头 Markdown 分镜表
├── evidence_gallery.md     # 精选未修改原视频证据帧画廊
├── evidence_frames/        # 归档后的证据帧图片
├── keyframes/              # I2V / FLF2V 模式下自动导出的各镜首帧/尾帧
├── generation_plan.json    # 目标模型、模式、负面词策略与告警信息
└── reproducibility.json    # 原视频、各提示词段与全部证据帧的 SHA-256 账本
```

#### T2V 与 I2V 编译侧重对比
- **`--mode t2v`**：`约 4.00 秒、16:9 画幅视频。写实电影摄影质感；穿深蓝雨衣的行人；服装与材质：哑光深蓝防水布料；雨夜狭窄石板巷……[S01｜0.00-4.00秒] 中近景，平视……缓慢向前推镜……`
- **`--mode i2v`**：`基于参考首帧生成约 4.00 秒的动态视频，保持首帧的主体外观、服装与场景结构不变，重点驱动以下动作与运镜：[S01｜0.00-4.00秒] 中近景，平视。动作：缓慢抬头望向左上方；轨迹：身体原地保持稳定，头部由下向上匀速抬起；运镜：缓慢向前推镜，低速平稳……`（自动剥离服装/环境等静态描述，同时导出 `keyframes/S01_first.jpg`）

</details>

---

## 与 `$image-prompt-reverse` 的双 Skill 联动

在真实 AI 视频制作中，**纯靠文字（T2V）往往难以兼顾极高画质与精准运镜**；实测还原度最高的工作流是 **“新首帧图 + I2V 动态驱动”**。本 Skill 与同系列项目 [**`image-prompt-reverse`**](https://github.com/LunarXuan/image-prompt-reverse) 天然上下游衔接：

1. 用 **`$video-prompt-reverse --mode i2v`** 拆解参考视频，自动导出干净的首帧 `keyframes/S01_first.jpg` 与纯动态/运镜提示词；
2. 将 `S01_first.jpg` 交给 [**`$image-prompt-reverse`**](https://github.com/LunarXuan/image-prompt-reverse)（借构图换主体，或借画风重绘），生成一张无原片 IP/版权冲突的新首帧；
3. 将新首帧 + 本 Skill 生成的 `i2v` 提示词送入即梦 / 可灵 / 海螺 / Veo / Wan，即可在保留原片高级运镜与节奏的前提下产出全新原创视频。

---

## 快速开始

### 1. 安装（支持 Codex、Claude Code 及兼容 Agent Skills 标准的环境）

**方式 A：在 Codex 中通过 `$skill-installer` 安装（推荐）**

```text
使用 $skill-installer，从 GitHub 仓库 LunarXuan/video-prompt-reverse 安装
video-prompt-reverse。安装后我会在新任务里调用 $video-prompt-reverse。
```

**方式 B：克隆到本地技能目录**

```bash
# OpenAI Codex（macOS / Linux）
git clone https://github.com/LunarXuan/video-prompt-reverse.git ~/.codex/skills/video-prompt-reverse

# OpenAI Codex（Windows PowerShell）
git clone https://github.com/LunarXuan/video-prompt-reverse.git "$env:USERPROFILE\.codex\skills\video-prompt-reverse"

# Claude Code（兼容开放 Agent Skills 目录规范）
git clone https://github.com/LunarXuan/video-prompt-reverse.git ~/.claude/skills/video-prompt-reverse
```

> 建议在环境中安装 `ffmpeg` / `ffprobe`（位于 `PATH`）以启用自动抽帧、场景切点检测与接触表生成；所有 Python 脚本仅依赖 **Python 3.9+ 标准库**，无需额外 `pip install`。

### 2. 常用脚本命令速查

```bash
# 1. 探测视频、检测切点并生成带时间戳的 4x3 接触表（可选 --extract-audio 抽音轨）
python scripts/probe_video.py reference.mp4 --output-dir work/probe --contact-sheet

# 2. 校验生成的逐镜头规格书（schema 1.2 / 1.3）
python scripts/validate_spec.py work/spec.json

# 3. 编译面向目标模型的提示词包（支持 --target 与 --mode t2v/i2v/flf2v）
python scripts/compile_prompt.py work/spec.json --target seedance --mode i2v --output-dir outputs/seedance_i2v

# 4. 可选：运行自动化有界闭环优化（需先复制并填写 references/closed_loop_config.example.json）
python scripts/closed_loop.py --config work/loop_config.json --reference reference.mp4 \
  --prompt outputs/seedance_i2v/prompt_native.txt --output-dir outputs/loop_run
```

---

## 验证与自动化测试

项目内置 **15 项自动化单元与集成测试**（[`scripts/test_video_prompt_reverse.py`](scripts/test_video_prompt_reverse.py)），涵盖 Schema 边界校验、空标签回归防复发、`prompt_native.txt` 纯净输出、7 大目标模型画像一致性、T2V / I2V / FLF2V 关键帧导出、Wan 100 词预警、连字符/等号密钥脱敏、`closed_loop.py` 闭环账本，以及 **真实 FFmpeg 合成视频探测（含中文文件名）与接触表生成**：

```bash
python -B scripts/test_video_prompt_reverse.py
```

---

## 仓库结构

```text
video-prompt-reverse/
├── README.md                                  # 简体中文主页
├── README_EN.md                               # English README
├── SKILL.md                                   # Skill 主入口：四模式、三生成形态与联动规则
├── LICENSE                                    # MIT License
├── agents/
│   └── openai.yaml                            # Codex 调用界面与默认提示配置
├── assets/
│   ├── hero-banner.jpg                        # 项目架构视觉头图
│   └── architecture-workflow.svg              # 确定性流水线与多模型架构图
├── references/
│   ├── analysis-contract.md                   # v1.3 逐镜头分析契约与双语交付规范
│   ├── model_profiles.json                    # 7 大目标模型配置与负面词能力清单
│   ├── model-adapters.md                      # 各模型原生写法与 T2V/I2V/FLF2V 指南
│   ├── optimization-loop.md                   # 7 维评分与有界闭环协议
│   └── closed_loop_config.example.json        # 闭环适配器配置模板
└── scripts/
    ├── probe_video.py                         # FFmpeg 探测、抽帧、镜头切分与接触表生成
    ├── validate_spec.py                       # 规格书时间轴与结构完整性校验
    ├── compile_prompt.py                      # 多模型、多模式提示词与关键帧编译器
    ├── closed_loop.py                         # 有界闭环编排与密钥脱敏账本
    └── test_video_prompt_reverse.py           # 15 项单元与 FFmpeg 集成测试
```

---

## 声明、友链与开源许可

- **边界声明**：本工具生成的是基于视频画面证据的**逆向生成规格与复现提示词**，不宣称能够恢复原视频的原始提示词；纯文字提示词侧重语义与电影感复现，需要人物/构图高度一致时请结合 I2V / 首尾帧或控制网络工作流。
- **相关项目**：配合 [**image-prompt-reverse**](https://github.com/LunarXuan/image-prompt-reverse) 使用可组成完整的“首帧构图/画风迁移 → I2V 动态还原”双 Skill 视觉工作流。
- **社区友链**：欢迎访问 [LINUX DO](https://linux.do/)，交流开源工具、AI 工作流与最新技术主题。
- **开源许可**：本项目基于 [MIT License](LICENSE) 开源。
