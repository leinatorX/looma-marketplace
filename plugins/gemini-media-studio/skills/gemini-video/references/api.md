# Omni 1.2 Flash 接口速查

## 端点与请求头

```text
POST https://generativelanguage.googleapis.com/v1beta/interactions
```

| 请求头 | 值 |
| --- | --- |
| `x-goog-api-key` | API Key |
| `Content-Type` | `application/json` |
| `Api-Revision` | `2026-05-20` |

## 请求体字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `model` | string | 固定 `gemini-omni-1.2-flash` |
| `input` | array | 内容块数组 |
| `response_format` | object | 输出格式，见下 |
| `generation_config.video_config.task` | string | 强制生成模式 |
| `previous_interaction_id` | string | 多轮编辑的上一轮 id |
| `store` | boolean | 设为 false 可加快同步返回，但不能多轮编辑 |

### input 内容块

```json
{"type": "text", "text": "提示词"}
{"type": "image", "mime_type": "image/png", "data": "<base64>"}
{"type": "video", "uri": "https://generativelanguage.googleapis.com/v1beta/files/xxx"}
```

视频必须先通过 Files API 上传拿到 `uri`。上传走可续传协议：

```text
POST {base}/upload/v1beta/files
  X-Goog-Upload-Protocol: resumable
  X-Goog-Upload-Command: start
  X-Goog-Upload-Header-Content-Length: <字节数>
  X-Goog-Upload-Header-Content-Type: <MIME>

-> 响应头 X-Goog-Upload-URL

POST <X-Goog-Upload-URL>
  X-Goog-Upload-Command: upload, finalize
  X-Goog-Upload-Offset: 0
  Content-Length: <字节数>

-> {"file": {"uri": "...", "name": "files/xxx", "state": "ACTIVE"}}
```

### response_format

| 字段 | 可选值 | 说明 |
| --- | --- | --- |
| `type` | `video` | 必填 |
| `aspect_ratio` | `16:9`（默认）、`9:16` | 竖版用 `9:16` |
| `resolution` | `360p`、`720p`（默认）、`1080p`、`4k` | 1080p 与 4K 是上采样 |
| `duration` | `3s` 到 `15s` | 默认 `10s` |
| `delivery` | `uri` | 成片大于 4MB 时必须用 |

### task 取值

`text_to_video`、`image_to_video`、`reference_to_video`、`edit`、`extend`。

默认由模型从自然语言提示里推断模式。**`task` 只当兜底**，它会加上严格约束。
`<FIRST_FRAME>`、`<LAST_FRAME>`、`<IMAGE_REF_0>`、`<VIDEO_REF_0>` 等控制标签已废弃，
不要写进提示词。

## 时长与素材上限

| 场景 | 时长 | 参考视频 | 参考图 |
| --- | --- | --- | --- |
| 单图生视频 | 3 到 15 秒 | 3 到 10 秒时最多 3 个，11 到 15 秒最多 1 个，每个不超过 3 秒 | 最多 6 张 |
| 首尾帧插值 | 3 到 10 秒 | 同上 | 首帧 + 尾帧 |
| 视频扩展 | 每轮 3 到 10 秒，总长不超过 30 秒 | 同上 | 最多 6 张 |

上传或生成的输入视频必须不超过 15 秒。扩展只取输入视频**最后 10 秒**作上下文。

## 限制清单

- 首尾帧插值超过 10 秒返回 400 参数错误。
- 不支持 `system instructions`、`temperature`、`top_p`、stop sequences、negative prompts。
- 不支持多视频推理、音频输入或音频参考、voice editing、YouTube 视频作为素材源、
  Provisioned throughput。
- 参考视频只对生成新视频有效，编辑与扩展时不支持，且参考视频里的音频会被忽略。
- 不能给"正在说话"的**上传**视频扩展出额外对白；走 `previous_interaction_id` 多轮扩展可以。
- 扩展只能从末尾追加，不能前插或改中间。
- 语音编辑（voice editing）不支持。
- EEA、瑞士、英国：无法编辑或扩展上传的视频，含未成年人的图像与部分可识别人物的图像不支持。
- 所有成片带 SynthID 水印。内容安全过滤按地区生效。
- 除英语外的语言未做完整评测。

## 定价（Standard 档，每 1M token）

| 项目 | 价格 |
| --- | --- |
| 输入（文本 / 图像 / 视频） | $1.50 |
| 输出（文本，含 thinking） | $9.00 |
| 输出（视频） | $12.00 |

视频按输出 token 计费，720p 每秒 5792 token，折算约 $0.07 每秒：

| 分辨率 | token / 秒 | 折算价 |
| --- | --- | --- |
| 360p | 1931 | $0.023 每秒 |
| 720p | 5792 | $0.07 每秒 |
| 1080p（上采样） | 8688 | $0.104 每秒 |
| 4K（上采样） | 17376 | $0.209 每秒 |

参考量级：10 秒 720p 约 $0.70，15 秒 720p 约 $1.04。**没有免费层**。

## 版本迁移

`gemini-omni-1.1-flash` 仅剩 4 周过渡期。**2026 年 12 月 3 日起**，所有指向 1.1 的请求
自动路由到 `gemini-omni-1.2-flash`，并按 1.2 的费率计费，代码无需改动。

## 响应结构

```json
{
  "id": "v1_...",
  "status": "completed",
  "model": "gemini-omni-1.2-flash",
  "steps": [
    {"type": "model_output", "content": [
      {"type": "video", "mime_type": "video/mp4", "data": "<base64>"}
    ]}
  ]
}
```

`interaction.output_video` 是 SDK 专属便捷字段，直接调 REST 时要从 `steps` 数组里取。
用 `delivery: "uri"` 时，`data` 换成 `uri`，且只在创建响应或 SSE 流里保证存在。

## URI 交付的轮询

```text
GET {base}/v1beta/files/{file_id}?key=...   -> 等待 state 变为 ACTIVE
GET {base}/v1beta/files/{file_id}:download?alt=media&key=...
```

服务托管的 URI 交付要求 `store=true`（除非写入自有的 `gcs_uri`）。
若把 `store` 设为 false，成片将无法在后续轮次用 `previous_interaction_id` 编辑。

## 提示词指南要点

- 单场景：明说 "in a single continuous shot"、"no scene cuts"。
- 去除元素："No dialogue"、"No embellishments"、"No extra sound effects"。
- 编辑：提示词越简单越好，改局部时加 "Keep everything else the same"。
- 时间点：`After 3 seconds, a woman enters the scene.` 或 `[0-5s] ... [5-10s] ...`。
- 扩展视频时，0 秒指的是**扩展段**起点而非原视频起点。
