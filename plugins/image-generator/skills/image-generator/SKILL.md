---
name: image-generator
description: Looma 图片生成技能 ImageGenerator。当用户要求出图、改图、图生图、封面、海报、信息图、透明背景 PNG/WebP、GIF 动图、SVG 矢量图，或明确指定此技能时使用。调用 ZZAI 的 zhenzhen-image-g-v2.6-sunburst；同一任务只提交一次，生成后把原文件作为会话附件交付。
---

# ImageGenerator

统一通过 ZZAI `zhenzhen-image-g-v2.6-sunburst` 生成和编辑静态图，或由文字生成 GIF / SVG。运行前确认进程可读取 `ZZAI_API_KEY`，只检查是否存在，不打印、复制、粘贴密钥，也不把密钥传为命令参数。缺失时提示用户配置，不猜测、不切换其他服务。版本 2 不再读取旧 T8 配置。

## 选择模式

- **普通静态图**：默认 PNG。可传 `--size 16:9` 等比例或精确尺寸，或用 `--resolution 1k|2k|4k`。需要保留参考图比例时，省略 `--size`。
- **透明背景**：传 `--background transparent --output-format png`，也可选 WebP；不能搭配 JPEG。不要只在提示词里写“透明”，也不要把棋盘格当透明。
- **参考图编辑**：每张图用一次 `--image`，按提示词引用顺序传入，最多 16 张。已有公网直链直接使用；本地 PNG/JPEG/WebP 会先上传到 ZZAI 换取 24 小时有效的直链，不接受 Data URL。不要上传未获授权的本地素材。
- **GIF**：纯文字，使用 `--output-format gif`；用 `--size` 指定单帧像素尺寸（不是宽高比），用 `--frame-count` 和 `--frame-duration-ms` 控制动画。
- **SVG**：纯文字，使用 `--output-format svg`；一次一张，脚本自动传 `svg.model`。如果用户提供参考图要求“转成 SVG”或“图生 GIF”，先说明该接口不支持参考图输入，不要静默丢弃参考图。

尺寸、状态及接口字段见 `references/api.md`。平台尺寸与中文提示词模板见 `references/prompting.md`。默认用简体中文写提示词，保留用户要求的原文和专名。

## 提交与轮询

以下示例从本技能目录执行。按需求选择**一条**提交命令，不要依次运行这些示例。**默认不要加 `--no-wait`**，也不要用 `Start-Sleep` / `sleep` 长时间干等后再单次查询——脚本会在单进程内默认每 3 秒轮询同一任务，并在状态或进度变化时实时逐行刷新 JSON 给界面展示，完成后自动下载原文件返回：

```text
python scripts/generate_image.py --prompt "居中的红色五角星" --quality low --output-format png --background transparent
python scripts/generate_image.py --prompt "红球原地弹跳，动作首尾衔接" --output-format gif --size 768x512 --frame-count 4 --frame-duration-ms 120
python scripts/generate_image.py --prompt "简洁的叶片矢量图标" --output-format svg --size 1536x1024
python scripts/generate_image.py --prompt "把茶壶改为蓝色，保留轮廓和构图" --image "./reference.png"
```

仅在脚本超时、网络中断，或明确需要手动接续已有 `task_id`（例如使用了 `--no-wait` 并发提交多任务）时，按每 3–5 秒续查同一个任务，不要重新提交：

```text
python scripts/generate_image.py --task-id "<同一个 task_id>"
```

`QUEUED`、`NOT_START`、`SUBMITTED`、`IN_PROGRESS` 都是等待状态。`SUCCESS` 后下载原文件；若下载失败或网络中断，保留并继续使用同一任务 ID。`FAILURE` 则报告 `task_error`，不自动重提。若未收到提交确认或 ID，也不要直接再发一次付费请求。工具轮次将尽时，把任务 ID 告知用户，不把未完成说成失败。

## 会话交付

- 成功且 `absolute_image_paths` 非空时，Looma 宿主会导入这些原文件并挂为会话附件；确认附件是否出现，不要用 `![](C:/...)` 冒充预览。
- 本地结果默认缓存于 `~/.looma/temp/image-generator`；如用户明确指定保存目录，在最终查询时也传 `--output-dir`。不裁切、重编码或丢弃 GIF 动画、PNG/WebP 透明度、SVG 矢量内容。
- 若只下载到本地、附件未挂载或 `download_errors` 非空，按实际结果说明，不要声称已展示。多张结果按实际交付数量报告；如接口返回 `usage`，可简短说明实扣金额。
