# ZZAI Sunburst 接口速查

模型固定为 `zhenzhen-image-g-v2.6-sunburst`。服务地址为 `https://api.seedance.nz`；API 请求使用 `Authorization: Bearer <ZZAI_API_KEY>`，下载结果时不携带此头。按官方鉴权要求使用独立的 `User-Agent: Looma-ImageGenerator/2.0`，避免被识别为 `urllib` 默认客户端。参考：[模型参数](https://api.seedance.nz/models/zhenzhen-image-g-v2.6-sunburst) · [完整接口文档](https://api.seedance.nz/docs/llms.txt)。

## 端点与响应

| 方法与端点 | 作用 |
| --- | --- |
| `POST /v1/files/upload` | 可选，上传本地参考图，multipart 字段 `file`，取顶层 `url`。单文件不超过 50 MiB，链接约 24 小时有效。已有公网 HTTP(S) 图片直链就跳过。 |
| `POST /v1/image/generations` | 以 JSON 提交异步任务，保存顶层 `task_id`，若没有该字段则用 `id`。 |
| `GET /v1/image/generations/{id}` | 每 3–5 秒查一次 `data.status`。`SUCCESS` 使用 `data.result_url` 或多图响应的 `data.data.content.image_urls`，`FAILURE` 使用 `data.fail_reason`。`data.usage` 是终态结算信息（如有）。 |

结果链接可能过期，应及时下载。任务排队或网络中断时只续查同一 ID，不重新提交。插件不使用旧的 `/v1/images/generations`、`/v1/images/tasks/{id}` 或 `response_format`。

## 请求体

所有模式均需顶层 `model` 与 `prompt`。提示词最多 32000 字符。可选 `quality` 为 `auto`、`low`、`medium`、`high`、`xhigh`、`max`。

| 模式 | 顶层参数与限制 |
| --- | --- |
| 静态图 | `output_format` 为 `png`、`jpeg` 或 `webp`；`n` 为 1–4；`resolution` 为 `1k`、`2k`、`4k`，精确像素尺寸优先；`complexity` 为 `low`、`medium`、`high`。 |
| 透明背景 | `background: "transparent"` 搭配 `output_format: "png"` 或 `"webp"`。`background` 不是 `metadata` 字段，与 JPEG 不兼容。 |
| 参考图编辑 | `images` 按顺序传最多 16 张公网直链；`mask_url`、`markup_url` 二选一且与第一张图对齐；省略 `size` 可保留参考图比例。 |
| GIF | `output_format: "gif"`，纯文生图；单帧 `size` 为 `auto` 或像素尺寸。`frame_count` 为 2–16，默认 9；`frame_duration_ms` 至少 20，须是 10 的倍数，默认 200。插件一次请求一份，不传参考图、背景或压缩参数。 |
| SVG | `output_format: "svg"`，纯文生图，`n: 1`，须有 `svg: {"model":"gpt-5.4-mini"}`，可选 `svg.reasoning.effort`。不传参考图、背景或压缩参数。 |

- 静态图和 SVG：支持 `auto`、常见比例（如 `16:9`）或精确像素（如 `1536x1024`）。精确尺寸宽高为 16 的正倍数、单边不超过 3840、面积 655360–8294400 像素、长宽比不超过 3:1。
- GIF：宽高为 16 的正倍数，不接收比例名。整张拼图单边不超过 3840、面积不超过 8294400 像素、长宽比不超过 3:1。拼图网格分别为 2–8 帧 `4×2`、9 帧 `3×3`、10–12 帧 `4×3`、13–16 帧 `4×4`，可互换行列；空格也算面积。
- `output_compression` 仅 JPEG / WebP 可用，范围 0–100。

## 会话交付契约

脚本只从成功任务下载，按文件内容识别 PNG、JPEG、WebP、GIF 或 SVG，保留原始字节和正确后缀。输出 `task_id`、`task_status`、`absolute_image_paths`、`image_paths`、`download_errors` 及 `session_delivery_*`，供 Looma 导入。超过会话附件上限的原文件写入 `local_only_images`，不尝试挂载。轮询时不输出 API Key 或结果直链；下载失败与生成失败分别报告。
