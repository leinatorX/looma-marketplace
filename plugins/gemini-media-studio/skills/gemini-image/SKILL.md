---
name: gemini-image
description: Gemini Nano Banana 3 图像生成与编辑技能。当用户要求生图、出图、画图、改图、重绘、换风格、抠图、去背景、切图分层、放大提清晰度、生成海报/封面/插画/信息图/公众号配图/小红书封面/透明背景素材，或提到 Gemini、Gemini Nano Banana、gemini-nano-banana-3、文生图、图生图、AI 绘画时使用。生成成功后必须把图片主动发送到当前会话，而不是只报告本地路径。
---

# Gemini Image（Nano Banana 3）

## 目标

用 **Gemini Nano Banana 3**（`gemini-nano-banana-3`）为 Looma 生成与编辑图片，并把产物
**主动发送到当前会话**。本模型的价值不只是"出图"，而是 **原生透明通道、图层分解、
物体分割、硬蒙版编辑、直接放大、分层 SVG** 这几项工程化能力。

## 环境准备

只有一个前置条件：**API Key**。

| 变量 | 说明 |
| --- | --- |
| `GEMINI_API_KEY` | 必填。缺失时回退读取 `GOOGLE_API_KEY` |
| `GEMINI_BASE_URL` | 可选。默认 `https://generativelanguage.googleapis.com` |
| `GEMINI_REQUEST_TIMEOUT` | 可选。单次请求超时秒数，默认 300 |

密钥**只从环境变量读取**，不要写进 `SKILL.md`、命令行参数、聊天回复或仓库文件。

## 硬性要求：会话回传

脚本成功后会返回 JSON，其中 `attachment_paths` 是**已复制到会话附件目录**的图片路径，
`image_paths` 是临时缓存里的原始路径。

**必须**在回复里用 Markdown 逐张引用 `attachment_paths`，这是用户拿到交付物的唯一途径：

```markdown
![生成结果 1](C:/Users/you/.looma/assets/attachments/gemini-image-1.png)
![生成结果 2](C:/Users/you/.looma/assets/attachments/gemini-image-2.png)
```

注意事项：

- 路径用**正斜杠**，且必须是 `~/.looma/assets/attachments/` 下的路径。反斜杠路径
  （`C:\Users\...`）在 Markdown 里不会渲染成图片。
- **不要**只写「已生成到 xxx 路径」。只报路径等于没交付，用户在聊天窗口里拿不到文件。
- **不要**用 `view_image` 之类的预览工具代替交付。预览是给人看的，带 Alpha 通道的
  PNG 一旦经过预览渲染就丢了透明信息；用户要的是可下载的原始文件。
- 多张图要**逐张**引用，不要只给第一张。
- 宿主有时会自动挂载附件，但那并不可靠；Markdown 引用是兜底，两条路都走最稳。
- 仅当路径无效或文件不存在时，才说明失败原因；**不要假装已展示**。

本地文件只是缓存，**会话可见才算交付完成**。

## 后台任务与轮询

脚本内部把请求放到后台子进程执行，父进程最多等待 `--wait-seconds`（默认 50 秒）。

**等待期间脚本会向 stderr 输出实时进度**（如"请求生成中… 已等待 20 秒"），宿主会显示在
终端卡片上。这是技能脚本唯一能驱动的宿主进度通道，**不要打断它**。生成阶段还会写进
任务目录的 `progress.json`，`--job-id` 查询时会一并返回 `stage`。

**命令卡片的进度显示靠的是 stdout 上的单行 JSON**，协议如下（与本仓库 `image-generator` 技能一致）：

- 每次状态变化向 stdout 打印**一行** JSON（`json.dumps(report)` 不带缩进），并 `flush`。
- 字段：`task_status`（`QUEUED` / `IN_PROGRESS` / `SUCCESS` / `FAILURE`）、
  `task_progress`（**只在有真实百分比时填，其余一律 `null`**，避免界面出现假百分比）、
  `size`（目标比例，宿主据此渲染占位图尺寸）、`session_delivery_status`
  （保存产物时置 `downloading`，点阵会平滑推进到全亮）。
- 最终结果用**缩进**的多行 JSON 输出，与单行进度事件靠"单行 vs 多行"区分。
- **不要**往 stdout 打印任何非 JSON 的内容，否则会打断宿主的进度解析。

注意这与 Looma 原生的「正在生成图片」**点阵卡片**是两套 UI：点阵属于 Codex 内置
`image_gen` 工具，宿主只有在会话里出现 `image_generation_call` item 时才渲染它，
**技能脚本无法自己产生这个 item**。所以本技能生图不会显示点阵动效，
只会在命令卡片上显示上面这套进度。

- **返回 `status: "ready"`**：已经拿到产物，直接回传。
- **返回 `status: "running"`**：还在生成，JSON 里带 `job_id`。用同一个 `job_id` 继续查询：

```bash
python scripts/generate_image.py --job-id "job-20260909-101010-abcdef12"
```

- **返回 `status: "failed"`**：把 `error` 原文告诉用户，**不要**自动重提。同一需求未收到
  用户明确指示前，只轮询、不要重复提交。

把 `--wait-seconds` 调大到覆盖整个生成时长（例如 120），一次调用就能拿到结果，
不必反复轮询。确实需要跨多轮时，每轮之间**向用户报一句当前阶段**（比如"图层分解中，
已等待 40 秒"），避免用户以为卡死。

## 快速流程

1. 确认 `GEMINI_API_KEY` 已配置，缺失就先让用户配置，不要猜测。
2. 从需求里提取：场景、主体、风格、宽高比、分辨率、是否需要透明背景、参考图。
   提示词写法见 `references/prompting.md`，完整 API 字段见 `references/api.md`。
3. 调用 `scripts/generate_image.py`。
4. 按上面的会话回传规则交付图片。

## 场景速查

| 用户想要 | 参数组合 |
| --- | --- |
| 普通出图 | `--prompt "..."` |
| 横版封面 | `--prompt "..." --aspect-ratio 16:9 --image-size 2K` |
| 竖版手机海报 | `--prompt "..." --aspect-ratio 9:16 --image-size 2K` |
| 透明背景素材 | `--prompt "..." --background transparent --mime-type image/png` |
| 改图（保留主体） | `--prompt "把黄铜换成做旧铜绿" --image ref.png` |
| 抠出单个物体 | `--prompt "Segment and extract only the espresso machine..." --image scene.jpg --background transparent` |
| 拆成多图层 | `--prompt "Decompose this image into 3 separate full-canvas registered layers..." --image poster.png --thinking high` |
| 局部重绘（保留其他像素） | `--prompt "..." --base-image base.png --mask mask.png` |
| 放大提清晰度 | `--image small.png --image-size 4K --task upscale` |
| 可编辑分层 SVG | `--prompt "..." --task svg_layering --image-size 2K` |
| 需要真实数据 | `--prompt "..." --google-search` |
| 接着上一轮改 | `--prompt "..." --previous-interaction-id "v1_..."` |

## Nano Banana 3 专有能力

这几项是本模型相对普通生图模型的增量，按需使用，不要平白浪费。

**原生透明通道**：`--background transparent` 输出真正的 RGBA PNG，编辑时 Alpha 通道会被保留。
提示词里**不要**写 "checkerboard"、"white background"、"solid background"，这类描述会被
画进 RGB 像素或留下描边；只描述主体本身即可。

**图层分解**：一次请求把画面拆成 3–6 个全画布栅格图层。第 0 层是补全背景，其余是
透明前景。返回多个图片块，脚本按返回顺序以 `<时间戳>-1`、`<时间戳>-2` 命名落盘，即 z 序，
第 1 个文件就是背景层。
此时**不要**设 `--background transparent`，否则背景层也被强制透明。

图层分解的可用配方（实测通过）：

```bash
python scripts/generate_image.py \
  --prompt "把这张图片拆分为 3 个独立的全画布图层，每个元素都必须保持在原图完全相同的像素坐标与缩放上，不要重新居中、放大或裁切任何一层，按顺序返回：(1) ...；(2) ...；(3) ..." \
  --image source.png --aspect-ratio 3:4 --image-size 1K \
  --mime-type image/png --thinking high --timeout 600
```

要点：源图的宽高比要**对齐到最接近的标准比例**（3:4 覆盖多数竖构图），
`--mime-type image/png` 让背景层也输出 PNG，`--thinking high` 保证层间配准，
提示词里**逐层点名**并要求"保持原图像素坐标与缩放"。分解耗时可达数分钟，
务必加 `--timeout 600`；仍超时再加 `--server-async`。

**物体分割**：`--background transparent` + 明确的目标描述，一次可切多个物体。
场景里有相似物体时，用两张图（干净原图 + 标注了红框的副本）让模型按标记提取。

**直接放大**：`--task upscale` 把已有图升到 2K/4K/8K，**不能带文字提示词，也不能指定
宽高比**，两者都会返回 400。8K 要求输入至少是 2K 档；1K 图要先放到 2K 再放到 8K。

**分层 SVG**：`--task svg_layering` 返回可编辑的 `image/svg+xml`（带活的 `<text>` 与
`<g>` 分组）加一张扁平 PNG 预览。该模式**不支持多轮续写**，也不支持搜索接地。

**硬蒙版编辑**：`--base-image` + `--mask`（二值 PNG，白色可编辑、黑色保留）。蒙版必须是
PNG 且与底图尺寸一致，JPEG 蒙版会被拒绝。

## 参数选择

- 模型默认 `gemini-nano-banana-3`。**分辨率默认不指定**，让模型跟随参考图尺寸；
  没有参考图时按需求显式给 `--image-size`。
- **成本随分辨率陡增**：1K $0.0336、2K $0.0504、4K $0.113、8K $0.3402（每张）。
  默认用 1K 或 2K，需要大图时优先"先出 2K 再 `--task upscale`"，而不是一步到 8K。
- `--thinking` 默认 `medium`。复杂构图或图层分解用 `high`，快速试稿用 `minimal`。
- `--image` 最多 14 张（10 张物体 + 4 张角色）。超出会直接报错。
- `--mime-type` 默认由模型决定：输入有 Alpha 或提示词要求透明时返回 PNG，否则 JPEG。
  需要无损 PNG 时显式指定 `image/png`。
- **`--server-async`**：把任务放到服务端异步执行并轮询取回。生成耗时较长
  （图层分解、完整歌曲、4K/8K 输出）时用，避免长请求被 HTTP 连接限制掐断。
  注意它要求服务端落库，与 `--no-store` 冲突。
- **`--max-retries`**：瞬时连接故障的重试次数，默认 3。密集调用时服务端边缘节点
  偶尔会在 TLS 握手阶段重置连接，客户端会自动退避重试，**不要**因此手动重提。

## 提示词规范

- 默认用**简体中文**写提示词。技术名词、品牌名、模型名、画面里必须出现的英文原文保留英文。
- 图生图时说明"参考图用来做什么"，例如"只参考构图，不要把原图里的文字画进来"。
- 修改局部时明确写"保持其余部分不变"，模型对指令边界敏感。
- 需要文字排版（海报、信息图、菜单）时，把要出现的文案原文直接写进提示词。

## 限制与边界

- 本技能**不支持** Function calling、Structured outputs、URL context、Context caching，
  也不能作为 Agent 的工具调用模型使用。
- 图像生成的耗时随分辨率与思考级别上升。4K / 8K 与图层分解建议 `--timeout 300` 以上。
- 所有输出带 SynthID 水印（不可见，可被程序检测）。
- **不要**把 API Key 写入任何文件或回复；环境变量缺失时明确报错，不要猜测。
- **不要**在未收到失败结果与用户明确指示前重复提交同一需求。
- 用户要求生成违法、侵权、侵犯隐私的内容时拒绝该部分请求，并给出安全替代方案。

## 常用命令

```bash
# 普通出图
python scripts/generate_image.py --prompt "一张写实风格的未来城市夜景" --aspect-ratio 16:9

# 透明背景素材
python scripts/generate_image.py --prompt "一枚黄铜蒸汽朋克罗盘游戏图标，边缘清晰" \
  --background transparent --mime-type image/png --image-size 2K

# 改图
python scripts/generate_image.py --prompt "把黄铜换成做旧铜绿，保持原轮廓与透明度" \
  --image ref.png --background transparent --mime-type image/png

# 放大
python scripts/generate_image.py --image small.png --image-size 4K --task upscale

# 查询后台任务
python scripts/generate_image.py --job-id "job-20260909-101010-abcdef12"
```
