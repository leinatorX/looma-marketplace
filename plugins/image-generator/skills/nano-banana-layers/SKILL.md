---
name: nano-banana-layers
description: 当用户要求把一张已有图片拆成独立、可叠回原构图的 PNG 图层，如分离海报的背景、人物、标题和前景饰件，或指定 ZZAI Nano Banana 图层拆分时使用。不是普通生图、单主体抠图或 PSD 导出技能。
---

# Nano Banana Layers

使用 ZZAI `zhenzhen-image-nb-3-layer-decomposition` 拆分一张已有图片。返回 3–6 张对齐的 PNG：第一张是模型补全的背景，其余是透明前景；这不是 PSD，补全区域不保证与原图一模一样。确认进程可读取 `ZZAI_API_KEY`，不打印或传递密钥；未配置时提示用户配置。

- **输入**：`--image` 必须恰好一张，使用公开 HTTPS 直链或有权上传的本地 PNG、JPEG、WebP。不用 Data URL。`--prompt` 可省略，或用它说明拆分重点。
- **拆分顺序**：可传 `--num-layers` 指定 3–6 层（默认 4，含背景），或传 3–6 次 `--layer` 逐层描述，第一项写背景，其余按从下到上的顺序；两者同时传时数量必须一致。
- **画布**：默认 `2K`、`auto`（跟随原图比例）。按需传 `--resolution 1K|2K|4K`、`--aspect-ratio` 或整数 `--seed`；不请求显式输出格式或透明背景字段。

**在 Looma 中必须用 `exec_command` 执行，并显式设置工具参数 `"tty": false`。** 不要用交互终端，也不要捕获、重定向或重新格式化 stdout；硬换行会破坏点阵读取的进度 JSON。若返回进程会话 ID，用 `write_stdin` 传同一个会话 ID 和空 `chars` 继续等待，不要重新提交。

从本技能目录执行；在工作区使用时，将 `../../scripts/generate_image.py` 替换成插件共享脚本的绝对路径。按需选一条提交命令：

```text
python ../../scripts/generate_image.py nano-banana-layers --image "./poster.png" --num-layers 6
python ../../scripts/generate_image.py nano-banana-layers --image "./poster.png" --layer "补全的背景" --layer "人物" --layer "标题文字"
```

默认由脚本轮询并下载。同一任务只提交一次；若超时或下载失败，用 `nano-banana-layers --task-id "<同一个 task_id>"` 续查。知道原定层数时可同时传 `--num-layers` 以发现末尾缺层。任务失败报告 `task_error`；未收到提交确认时不要盲目重提。

按从下到上的顺序交付 `absolute_image_paths` 中的原文件。文件名和 `download_errors` / `local_only_images` 的编号从 1 开始（第 1 层是背景）。挂载后核对实际数量，有缺失就报出层号；超限原件只说明本地路径，不重编码或合并，也不要回显签名直链。
