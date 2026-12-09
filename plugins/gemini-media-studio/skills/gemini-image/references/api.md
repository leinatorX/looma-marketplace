# Nano Banana 3 接口速查

## 端点与请求头

```text
POST https://generativelanguage.googleapis.com/v1beta/interactions
```

| 请求头 | 值 |
| --- | --- |
| `x-goog-api-key` | API Key |
| `Content-Type` | `application/json` |
| `Api-Revision` | `2026-05-20` |

原生 Alpha 透明、图层分解、物体分割、直接放大、分层 SVG、硬蒙版编辑这几项能力
**只在 `v1beta` 上可用**。

## 请求体字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `model` | string | 固定 `gemini-nano-banana-3` |
| `input` | array | 内容块数组，见下 |
| `response_format` | object | 输出格式，见下 |
| `generation_config.thinking_level` | string | `minimal` / `medium`（默认）/ `high` |
| `generation_config.image_config.task` | string | `svg_layering` 或 `upscale` |
| `response_modalities` | array | 分层 SVG 需要 `["text", "image"]` |
| `previous_interaction_id` | string | 多轮续写的上一轮 id |
| `tools` | array | `[{"type": "google_search"}]` 启用搜索接地 |

### input 内容块

```json
{"type": "text", "text": "提示词"}
{"type": "image", "mime_type": "image/png", "data": "<base64>"}
{"type": "image", "mime_type": "image/png", "data": "<base64>",
 "annotations": [{"type": "image_metadata", "reference_type": "base_image"}]}
{"type": "image", "mime_type": "image/png", "data": "<base64>",
 "annotations": [{"type": "image_metadata", "reference_type": "mask"}]}
```

### response_format

| 字段 | 可选值 | 说明 |
| --- | --- | --- |
| `type` | `image` | 必填 |
| `mime_type` | `image/png`、`image/jpeg`、`image/webp` | 省略时由模型决定 |
| `aspect_ratio` | 见下表 | 省略时跟随输入图尺寸，没有输入则是 1:1 |
| `image_size` | `1K`、`2K`、`4K`、`8K` | 省略时跟随输入图尺寸 |
| `background` | `auto`（默认）、`transparent`、`opaque` | 仅 3.5/3.1/Pro Image 支持 |

`background` 与 `mime_type` 的组合约束：

| `background` | 行为 | 省略 `mime_type` 时的默认 MIME | 允许的 `mime_type` |
| --- | --- | --- | --- |
| `auto` | 按提示词与输入 Alpha 自选 | `image/png` 或 `image/jpeg` | `image/png`、`image/jpeg`、省略 |
| `transparent` | 强制透明 RGBA | `image/png` | `image/png` 或省略（写 `image/jpeg` 返回 400） |
| `opaque` | 强制不透明 | `image/jpeg` | `image/png`、`image/jpeg`、省略 |

## 宽高比与分辨率

| 宽高比 | 1K | 2K | 4K | 8K |
| --- | --- | --- | --- | --- |
| 1:1 | 1024x1024 | 2048x2048 | 4096x4096 | 8192x8192 |
| 1:4 | 512x2048 | 1024x4096 | 2048x8192 | 4096x16384 |
| 1:8 | 352x2816 | 704x5632 | 1408x11264 | 2816x22528 |
| 2:3 | 832x1248 | 1664x2496 | 3328x4992 | 6656x9984 |
| 3:2 | 1248x832 | 2496x1664 | 4992x3328 | 9984x6656 |
| 3:4 | 864x1152 | 1752x2336 | 3504x4672 | 7008x9344 |
| 4:1 | 2048x512 | 4096x1024 | 8192x2048 | 16384x4096 |
| 4:3 | 1152x864 | 2336x1752 | 4672x3504 | 9344x7008 |
| 4:5 | 895x1120 | 1817x2272 | 3634x4544 | 7268x9088 |
| 5:4 | 1120x895 | 2272x1817 | 4544x3634 | 9088x7268 |
| 8:1 | 2816x352 | 5632x704 | 11264x1408 | 22528x2816 |
| 9:16 | 756x1344 | 1530x2720 | 3060x5440 | 6120x10880 |
| 16:9 | 1344x756 | 2720x1530 | 5440x3060 | 10880x6120 |
| 21:9 | 1493x640 | 3061x1312 | 6122x2624 | 12244x5248 |

各档位的输出 token 数：1K 1120、2K 1680、4K 3780、8K 11340。

## 专项能力约束

**直接放大**（`task: "upscale"`）

- 只能传图，**不能带文字提示词**；不能指定 `aspect_ratio`，两者都会返回 400。
- 输入单边 16 到 16384 像素，总像素不超过 8192x8192，宽高比在 1:8 到 8:1 之间。
- 8K 要求输入至少是 2K 档；1K 图要先放到 2K 再放到 8K。
- 不支持搜索接地，`thinking_level` 不生效，建议超时设 300 秒以上。

**图层分解**

- `background` 留空或设 `auto`，设 `transparent` 会连背景层一起强制透明。
- `mime_type` 设 `image/png`，否则背景层会是 JPEG。
- 返回多个图片块即 z 序：第 0 块是补全背景，之后是透明前景层。
- 复杂拆分可能耗时数分钟。

**分层 SVG**

- 只能单轮，不支持 `previous_interaction_id`，不支持任何工具。
- 返回一个 `image/svg+xml` 与一张扁平 PNG 预览。
- 按标准文本与图像费率计费，没有独立价格档。

**硬蒙版编辑**

- 蒙版必须是 `image/png`，且与底图的 EXIF 方向校正后尺寸完全一致。
- 白色像素（大于 127）为可编辑区，黑色像素（小于等于 127）保留原样。
- 底图尺寸在 512x512 到 2K 档之间，宽高比不超过 8:1。

## 参考图上限

最多 14 张参考图：10 张高保真物体 + 4 张角色一致性图。

## 定价（Standard 档，每 1M token）

| 项目 | 价格 |
| --- | --- |
| 输入（文本 / 图像 / 视频） | $1.50 |
| 输出（文本与思考） | $7.50 |
| 输出（图像） | $30.00 |

折算到单张图：1K $0.0336、2K $0.0504、4K $0.113、8K $0.3402。
Batch 档为标准档的一半。**没有免费层**。

搜索接地每月有 5000 次免费请求额度（与 Gemini 3 及更新模型共享），超出后每 1000 次
$14，每日上限 1500 次。检索回的上下文不计输入 token。

## 响应结构

```json
{
  "id": "v1_...",
  "status": "completed",
  "model": "gemini-nano-banana-3",
  "steps": [
    {"type": "user_input", "content": [{"type": "text", "text": "..."}]},
    {"type": "model_output", "content": [
      {"type": "image", "mime_type": "image/png", "data": "<base64>"}
    ]}
  ]
}
```

SDK 的 `interaction.output_image` 只返回最后一个图片块。要拿全部图层必须遍历 `steps`。

## 模型能力矩阵

| 能力 | 状态 |
| --- | --- |
| 图像生成 | 支持 |
| Thinking | 支持 |
| Google 搜索接地 | 支持 |
| Batch API | 支持 |
| Function calling | 不支持 |
| Structured outputs | 不支持 |
| URL context | 不支持 |
| Context caching | 不支持 |
| Live API | 不支持 |
| Flex / Priority inference | 不支持 |

因此本模型只能作为**纯图像后端**使用，不能充当 Agent 的工具调用或结构化输出通道。

## 长任务与连接稳定性

**图层分解、4K/8K 输出这类任务耗时可达数分钟**，非流式请求会超出标准 HTTP 连接
限制而被服务端断链（表现为 `SSLEOFError` / `RemoteDisconnected`）。两种应对方式：

- **`background: true`（脚本的 `--server-async`）**：任务在服务端异步执行，
  创建后立即返回 interaction id，再轮询 `GET /v1beta/interactions/{id}` 直到
  状态为 `completed`。该模式要求服务端落库（`store` 不能为 false），
  交互在付费层保留 55 天。
- **客户端退避重试（脚本的 `--max-retries`，默认 3）**：密集新建连接时，服务端边缘
  节点偶尔会在 TLS 握手阶段直接重置连接。这类瞬时故障是可重试的，退避间隔为
  3 / 8 / 20 秒。参数错误一类的 4xx 不会重试。

大响应体（图层分解的三张 PNG 加思考签名可达十几 MB）建议用分块读取，
服务端发完数据后可能不发送 TLS close_notify 就关闭连接，Python 的 ssl 模块会抛
`UNEXPECTED_EOF_WHILE_READING`，此时按块累积的已收字节仍是完整响应。

## 响应体积参考

| 场景 | 响应体大小 |
| --- | --- |
| 1 张 1K 图片 | 约 1.1 MB（含思考签名） |
| 3 张 1K 图层 | 约 16–22 MB |
| 1 张 2K 图片 | 约 4 MB |

响应体只落盘剥离过 base64 与签名的精简版（通常 1 KB 内），原图单独存放在 `media/`。
