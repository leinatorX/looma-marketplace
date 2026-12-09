---
name: gemini-music
description: Gemini Lyria 3.5 音乐生成技能。当用户要求生成音乐、写歌、创作歌曲、编曲、生成 BGM、生成游戏或视频配乐、写歌词、做带人声的歌曲、生成纯器乐、按时长或段落控制音乐结构，或提到 Gemini、Lyria、lyria-3.5、lyria-3-clip-preview、AI 作曲、AI 写歌时使用。生成成功后必须把音频主动发送到当前会话，而不是只报告本地路径。
---

# Gemini Music（Lyria 3.5）

## 目标

用 **Lyria 3.5** 生成 **44.1 kHz 高保真立体声**音乐，并主动发送到当前会话。

本模型不只是生成伴奏：它理解 **Intro / Verse / Chorus / Bridge** 曲式结构，能输出
带人声、带时间轴歌词、带段落编排的完整歌曲。

## 选型

| 模型 | Model ID | 适用 | 时长 | 输出 |
| --- | --- | --- | --- | --- |
| Lyria 3 Clip | `lyria-3-clip-preview` | 短片段、循环、试听 | 固定 30 秒 | MP3 |
| Lyria 3.5 | `lyria-3.5` | 带段落的完整歌曲 | 约几分钟，提示词可控 | MP3，可 WAV |

**默认用 `lyria-3-clip-preview` 迭代提示词，定稿再用 `lyria-3.5`**：Clip 单价一半，
而且是官方推荐的迭代路径。Clip 的时长**固定 30 秒**，不能改；要更长就用 3.5。

## 环境准备

| 变量 | 说明 |
| --- | --- |
| `GEMINI_API_KEY` | 必填。缺失时回退读取 `GOOGLE_API_KEY` |
| `GEMINI_BASE_URL` | 可选。默认 `https://generativelanguage.googleapis.com` |
| `GEMINI_REQUEST_TIMEOUT` | 可选。单次请求超时秒数，默认 300；完整歌曲建议 600 |

密钥**只从环境变量读取**，不要写进 `SKILL.md`、命令行参数、聊天回复或仓库文件。

## 硬性要求：会话回传

脚本成功后会返回 JSON，其中 `attachment_paths` 是**已复制到会话附件目录**的音频路径，
`audio_paths` 是临时缓存里的原始路径，同一份 JSON 的 `text` 字段是模型返回的
**歌词与曲式说明**。

**必须**在回复里用 Markdown 引用 `attachment_paths`，并把 `text` 里的歌词一并展示：

```markdown
![生成结果](C:/Users/you/.looma/assets/attachments/gemini-music-1.mp3)
```

路径必须用**正斜杠**且位于 `~/.looma/assets/attachments/` 下，反斜杠路径不会渲染。
**不要**只回复「已生成到 xxx 路径」——只报路径等于没交付，用户拿不到音频文件。

## 后台任务与轮询

完整歌曲往往要数分钟。脚本内部把请求放到后台子进程，父进程最多等待
`--wait-seconds`（默认 50 秒）。

**等待期间脚本会向 stderr 输出实时进度**（如"请求生成中… 已等待 20 秒"），宿主会显示在
终端卡片上，**不要打断它**。生成阶段写进任务目录的 `progress.json`，`--job-id` 查询时
会一并返回 `stage`。

命令卡片的进度显示靠 stdout 上的**单行 JSON**（字段 `task_status` / `task_progress` / `size` /
`session_delivery_status`），最终结果用缩进多行 JSON 输出。详见 `gemini-image` 技能的
"后台任务与轮询"一节。**不要**往 stdout 打印非 JSON 内容。

Looma 原生的「正在生成图片」点阵卡片属于 Codex 内置 `image_gen` 工具，技能脚本不产生
该 item，**不会**触发那个点阵动效。

- **返回 `status: "ready"`**：拿到产物，直接回传。
- **返回 `status: "running"`**：仍在生成，用同一个 `job_id` 继续查询：

```bash
python scripts/generate_music.py --job-id "job-20260909-101010-abcdef12"
```

- **返回 `status: "failed"`**：把 `error` 原文告诉用户，**不要**自动重提。

完整歌曲建议用 `--wait-seconds 180` 或配合 `--server-async` 一次覆盖整个生成时长，
避免反复轮询。确实需要跨多轮时，每轮之间**向用户报一句当前阶段**。

## 快速流程

1. 确认 `GEMINI_API_KEY` 已配置。
2. 提取需求：风格、乐器、BPM、调性、情绪、时长、人声与否、歌词语言。
3. 选模型：先用 Clip 试提示词，定稿再上 3.5。
4. 调用 `scripts/generate_music.py`。
5. 回传音频，并把 `text` 里的歌词一并展示给用户。

## 场景速查

| 用户想要 | 参数组合 |
| --- | --- |
| 短循环 / 试听 | `--model lyria-3-clip-preview --prompt "..."` |
| 完整歌曲 | `--model lyria-3.5 --prompt "create a 2-minute song about ..."` |
| 纯器乐 BGM | `--prompt "... Instrumental only, no vocals."` |
| 自定义歌词 | `--prompt "用 [Verse]/[Chorus] 标签写自己的词"` |
| 图生音乐 | `--prompt "..." --image dusk.jpg` |
| 无损 WAV | `--format wav`（仅 3.5 支持） |

## 参数选择

- **格式**：默认 MP3；`--format wav` 请求无损 WAV，只有 `lyria-3.5` 支持。
- **时长**：Clip 固定 30 秒；3.5 的时长由提示词决定，写 "create a 2-minute song" 即可。
- **参考图**：最多 10 张，模型会依据画面情绪与色彩配乐。
- **价格**：按请求计费而非按 token。Lyria 3.5 完整歌曲 $0.08 一首，
  Lyria 3 Clip 30 秒 $0.04 一首。**没有免费层**。
- **`--server-async`**：把任务放到服务端异步执行并轮询取回。完整歌曲生成常常超过
  标准 HTTP 连接限制，建议加上。
- **`--max-retries`**：瞬时连接故障的重试次数，默认 3。

## 提示词规范

- **具体**：写明乐器、BPM、调性、情绪、曲式，模糊提示词出来的是平庸结果。
- **段落标签**：`[Verse]`、`[Chorus]`、`[Bridge]` 是模型对齐结构的主要依据，务必写上。
- **歌词与编曲指令分开**：自定义歌词时把词和编曲要求分段写，别混成一段。
- **时间轴**：用时间码区间精确控制乐器进出与歌词位置，这是最有效的质量杠杆。

```text
[0:00 - 0:10] Intro: Begin with a soft lo-fi beat and muffled vinyl crackle.
[0:10 - 0:30] Verse 1: Add a warm Fender Rhodes piano melody and gentle vocals.
[0:30 - 0:50] Chorus: Full band with upbeat drums and soaring synth leads.
[0:50 - 1:00] Outro: Fade out with the piano melody alone.
```

- **纯器乐**：明确写 "Instrumental only, no vocals."。
- **多语言**：歌词语言跟随提示词语言，想出法语歌就用法语写提示词，模型会同步调整
  演唱风格与发音。

## 限制与边界

- **不支持多轮编辑**：音乐生成是**单轮**的，无法像视频那样反复打磨。要迭代只能改提示词
  重跑，所以务必先用便宜的 Clip 迭代。
- **不具确定性**：同一提示词多次调用结果会有差异，不能用于需要复现的场景。
- **安全过滤会拦提示词**：请求特定艺人音色、生成受版权保护歌词都会被阻断，
  写提示词时要避开这类表述。
- 所有音频带 **SynthID 隐形水印**，人耳不可感知。
- 模型内部有 prompt rewriter，但**不暴露中间思考块**，别指望拿到推理过程做审计。
- Lyria RealTime 与 Live Music API 已废弃并将于 2026 年 12 月 15 日关停且不自动重定向，
  本技能只用 `lyria-3.5` 与 `lyria-3-clip-preview`。
- **不要**在未收到失败结果与用户明确指示前重复提交同一需求。

## 常用命令

```bash
# 先用 Clip 迭代提示词
python scripts/generate_music.py --model lyria-3-clip-preview \
  --prompt "一段轻快的 lo-fi 器乐，温暖 Rhodes 电钢与柔和鼓组，85 BPM"

# 定稿出完整歌曲
python scripts/generate_music.py --model lyria-3.5 \
  --prompt "Create a 2-minute dreamy indie pop song about city lights at night."

# 纯器乐
python scripts/generate_music.py --model lyria-3-clip-preview \
  --prompt "A bright chiptune melody in C Major, retro 8-bit style. Instrumental only, no vocals."

# 图生音乐
python scripts/generate_music.py --model lyria-3.5 --image dusk.jpg \
  --prompt "An atmospheric ambient track inspired by the mood and colors in this image."

# 无损输出
python scripts/generate_music.py --model lyria-3.5 --format wav --prompt "..."

# 查询后台任务
python scripts/generate_music.py --job-id "job-20260909-101010-abcdef12"
```
