# Lyria 3.5 接口速查

## 端点与请求头

```text
POST https://generativelanguage.googleapis.com/v1beta/interactions
```

| 请求头 | 值 |
| --- | --- |
| `x-goog-api-key` | API Key |
| `Content-Type` | `application/json` |
| `Api-Revision` | `2026-05-20` |

## 模型

| 模型 | Model ID | 用途 | 时长 | 输出 |
| --- | --- | --- | --- | --- |
| Lyria 3 Clip | `lyria-3-clip-preview` | 短片段、循环、试听 | 固定 30 秒 | MP3 |
| Lyria 3.5 | `lyria-3.5` | 带段落结构的完整歌曲 | 约几分钟，提示词可控 | MP3（可 WAV） |

Lyria RealTime（`lyria-realtime-exp`）与 Live Music API 已废弃，将于 **2026 年 12 月 15 日**
关停，且**不自动重定向**。请直接使用上面两个模型。

## 请求体字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `model` | string | `lyria-3.5` 或 `lyria-3-clip-preview` |
| `input` | array | 内容块数组 |
| `response_format` | object | `{"type": "audio"}`，WAV 时追加 `mime_type` |

### input 内容块

```json
{"type": "text", "text": "提示词"}
{"type": "image", "mime_type": "image/jpeg", "data": "<base64>"}
```

参考图最多 10 张。

### response_format

```json
{"type": "audio"}
{"type": "audio", "mime_type": "audio/wav"}
```

默认输出即 MP3，只有显式给出 `mime_type: "audio/wav"` 才产出无损 WAV，
且只有 `lyria-3.5` 支持 WAV。

## 响应结构

歌词（文本块）与音频（音频块）是**分开且可能交错**的 step，需要遍历 `steps` 才能拿到完整
时间线：

```json
{
  "id": "v1_...",
  "status": "completed",
  "model": "lyria-3.5",
  "steps": [
    {"type": "model_output", "content": [
      {"type": "text", "text": "[Verse 1]\nWalking through the neon glow..."},
      {"type": "audio", "mime_type": "audio/mpeg", "data": "<base64>"}
    ]}
  ]
}
```

SDK 的 `interaction.output_audio` 只返回**最后一个**音频块，`interaction.output_text`
返回文本。复杂交错输出必须手动遍历：

```python
for step in interaction.steps:
    if step.type == "model_output":
        for block in step.content:
            if block.type == "audio":
                audio_data = base64.b64decode(block.data)
            elif block.type == "text":
                lyrics.append(block.text)
```

## 定价（按请求计费，非按 token）

| 模型 | 场景 | 价格 | 免费层 |
| --- | --- | --- | --- |
| `lyria-3.5` | 完整歌曲 | $0.08 一首 | 无 |
| `lyria-3-clip-preview` | 30 秒片段 | $0.04 一首 | 无 |
| `lyria-3-pro-preview`（legacy） | 完整歌曲 | $0.08 一首 | 无 |

Standard 档位"用于改进产品"。

## 限制清单

- **不支持多轮编辑**：音乐生成是单轮的，无法迭代打磨，只能改提示词重跑。
- **不具确定性**：同一提示词多次调用结果会有差异。
- **安全过滤**：所有提示词都会过安全过滤。请求特定艺人音色或生成受版权保护歌词会被阻断。
- 所有音频带 SynthID 隐形水印。
- 模型内部使用 prompt rewriter，但**不暴露中间思考块或 thought signature**。
- Clip 时长固定 30 秒；3.5 的精确时长由提示词影响。

## 提示词指南要点

- 写明乐器、BPM、调性、情绪、曲式，模糊提示词出来的是平庸结果。
- 用 `[Verse]`、`[Chorus]`、`[Bridge]` 段落标签明确结构。
- 自定义歌词时把歌词与编曲指令分开写。
- 用时间码区间控制乐器进出：

```text
[0:00 - 0:10] Intro: soft lo-fi beat with muffled vinyl crackle.
[0:10 - 0:30] Verse 1: warm Rhodes piano and gentle vocals.
[0:30 - 0:50] Chorus: full band, upbeat drums, soaring synth leads.
[0:50 - 1:00] Outro: fade out with piano alone.
```

- 纯器乐：明确写 "Instrumental only, no vocals."。
- 歌词语言跟随提示词语言，模型会同步调整演唱风格与发音。
- 官方另有更详细的 [Lyria prompt guide](https://aistudio.google.com/docs/lyria-prompt-guide)。
