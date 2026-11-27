# Target-model adapters

These profiles are compilation guidance, not permanent API truth. Before emitting executable API parameters, verify the selected model version against its current official documentation. Keep prompt text separate from request parameters.

## Choosing T2V vs I2V vs FLF2V

- **T2V (`--mode t2v`)**: Full scene description — subject anchors, wardrobe, environment, lighting, palette, shot progression, camera motion, and audio.
- **I2V (`--mode i2v`)**: Assume the opening reference frame already locks subject appearance, wardrobe, and static scenery. Spend the prompt budget on **motion, trajectory, expression change, camera choreography, lighting shift, and audio**.
- **FLF2V (`--mode flf2v`)**: Describe the **transition trajectory, intermediate beats, camera path, and pacing** connecting the opening frame cleanly to the ending frame.

## Generic

- Produce semantically aligned natural-language Chinese and English positive prompts plus a time-coded shot list.
- Put durable subject and scene anchors before shot-specific actions in `t2v`; lead directly with dynamics in `i2v`/`flf2v`.
- Express each shot as opening state, action path, camera path, ending state, and transition.
- Include matching Chinese and English negative prompts when the target tool supports a dedicated negative input and specific failure risks require exclusion.

## Seedance (即梦)

- **Native language**: Chinese or English (Chinese works natively for domestic Seedance / Jimeng workflows).
- **Prompt style**: Clear chronological shot beats with explicit shot size, camera movement, motion speed, subject action, lighting/color atmosphere, and native audio cues.
- **Multimodal references**: When the user explicitly plans to attach reference images or clips in Seedance 2.0/2.5, bind asset roles cleanly (e.g., `@图片1` for subject/first frame, `@视频1` for motion rhythm) and keep standalone text prompts usable when no assets are attached.
- **Negative constraints (`supports_negative_prompt: false`)**: Fold critical stability guards directly into positive visible phrasing (e.g., “人物面部与服装全程保持一致，画面无字幕与水印，镜头平稳不突兀缩放”) rather than relying on a separate negative box.

## MiniMax Hailuo (海螺 / H3)

- **Native language**: English or Chinese.
- **Prompt style**: Lead with clear subject motion and explicit, grounded camera-movement cues (push in, pull out, pan left/right, tilt up/down, truck left/right, orbit, static shot). Combine **at most 2–3 compatible camera moves** per shot to prevent jitter.
- **I2V discipline**: When using an input first frame, omit static appearance repetition and describe how the subject, clothing, camera, and lighting evolve from the initial state.
- **Negative constraints (`supports_negative_prompt: false`)**: Express stability, anatomy, and lighting consistency as positive visible outcomes.

## Google Veo

- **Native language**: English (paired with aligned Chinese bundle).
- **Prompt style**: Cinematic natural prose with explicit subject, action, context, camera language, style, temporal progression, and first-class audio cues (**Dialogue**, **SFX**, and **Ambience** when observable).
- **Unit sizing**: Prefer coherent ~8-second units per generation. For longer reference videos, split on shot or narrative boundaries and plan extensions or editorial assembly.
- **Conditioning & negatives (`supports_negative_prompt: false`)**: Recommend first/last-frame or reference-image conditioning when visual continuity matters; fold key avoidance rules into positive visible descriptions.
- Reference: https://ai.google.dev/gemini-api/docs/veo

## Kling (可灵 AI)

- **Native language**: Chinese (paired with aligned English bundle).
- **Prompt style**: Use explicit multi-shot storyboard blocks when the selected Kling version supports multi-shot generation. Include duration, shot size, perspective, narrative function, subject motion, and camera movement per shot.
- **Continuity & audio**: Keep subject/element references consistent; prefer reference assets for identity and environment lock. State dialogue order, language, delivery, and ambient sound clearly for audio-capable variants.
- **Negative constraints (`supports_negative_prompt: true`)**: Provide concise, failure-grounded negative prompts alongside the positive prompt. Do not emit camera-control JSON until the exact Kling endpoint and version are verified.
- Reference: https://ir.kuaishou.com/node/11216/pdf

## Wan (通义万相)

- **Native language**: English (or Chinese for Wan workflows; keep compact English native prompt ≤100 words when following official Wan2.2 prompt-extension style).
- **Prompt style**: Lead with dynamic content — subject action sequence, motion direction, expression change, and camera movement. In `i2v`/`flf2v`, do not waste prompt budget repeating static details fixed by the input image.
- **Reproducibility & negatives (`supports_negative_prompt: true`)**: Record task (`t2v`, `i2v`, `flf2v`/`ti2v`), checkpoint, resolution, frame count, sampler, steps, guidance scale, base seed, and prompt-extension setting; include targeted negative prompts.
- References:
  - https://github.com/Wan-Video/Wan2.2/blob/main/wan/utils/system_prompt.py
  - https://github.com/Wan-Video/Wan2.2/blob/main/generate.py

## OpenAI Sora

- **Native language**: English (paired with aligned Chinese bundle).
- **Prompt style**: Chronological cinematic prose emphasizing physical realism, fluid temporal continuity, camera choreography, lighting, texture, pacing, and audio intent.
- **Negative constraints (`supports_negative_prompt: false`)**: Convert key failure guards into positive physical/visual descriptions. Always verify active model/interface availability before emitting executable API calls.

## Shared negative constraint groups (when supported or requested)

For models with `supports_negative_prompt: true` (or when the user explicitly requests negative prompts), tailor constraints strictly to observed failure risks across both Chinese and English:

- **identity**: face drift, age drift, hairstyle drift, inconsistent body proportions;
- **anatomy**: extra fingers or limbs, fused hands, broken joints, malformed facial features;
- **wardrobe_props**: color or texture changes, disappearing accessories, duplicated props;
- **environment**: background flicker, moving architecture, inconsistent shadows or reflections;
- **motion_physics**: teleportation, sliding feet, discontinuous trajectories, impossible contact, object penetration;
- **camera_editing**: accidental zoom, horizon roll, focus pumping, unmotivated cuts, reversed screen direction;
- **rendering**: temporal shimmer, texture boiling, ghosting, compression artifacts, subtitles, logos, watermarks.
