---
name: nano-banana
description: 当用户明确指定本插件的 Nano Banana，或指定 ZZAI Nano Banana 生图、参考图编辑、换风格、海报或多参考图合成时使用。调用 ZZAI 标准版，不用于输出独立图层；明确指定其他服务商时不要用此技能替代。
---

# Nano Banana

使用 ZZAI `zhenzhen-image-nb-3` 标准版，每个任务返回一张图。确认进程可读取 `ZZAI_API_KEY`，不打印密钥或将它放进命令参数；未配置时提示用户配置，不自动切换模型。

- **文生图与编辑**：`--prompt` 必填，最多 10000 字符。编辑时用 `--image` 按顺序传入最多 14 张参考图，在提示词中明确每张图的用途和要保留的元素。只传公开 HTTPS 直链或有权上传的本地 PNG、JPEG、WebP；不使用 Data URL。
- **比例与分辨率**：按需指定 `--aspect-ratio`（如 `1:1`、`16:9`、`9:16`）和 `--resolution 1K|2K|4K|8K`。不传未指定的选项，不传 GPT Image 的透明背景、指定输出格式、种子或负面提示词字段。

**在 Looma 中必须用 `exec_command` 执行，并显式设置工具参数 `"tty": false`。** 不要用交互终端，也不要捕获、重定向或重新格式化 stdout；硬换行会破坏点阵读取的进度 JSON。若返回进程会话 ID，用 `write_stdin` 传同一个会话 ID 和空 `chars` 继续等待，不要重新提交。

从本技能目录执行；在工作区使用时，将 `../../scripts/generate_image.py` 替换成插件共享脚本的绝对路径。按需选一条提交命令：

```text
python ../../scripts/generate_image.py nano-banana --prompt "设计一张竖版咖啡新品海报" --aspect-ratio 4:5 --resolution 2K
python ../../scripts/generate_image.py nano-banana --prompt "用第一张的茶壶替换第二张的产品，保留第二张背景" --image "./teapot.png" --image "./scene.png"
```

默认由脚本轮询并下载。同一任务只提交一次；若超时或下载失败，用 `nano-banana --task-id "<同一个 task_id>"` 查询一次，再按需继续查询。任务失败报告 `task_error`；未收到提交确认时不要盲目重提。

只将 `absolute_image_paths` 列出的原文件作为会话附件交付，确认实际挂载情况。`local_only_images` 里的超限原件只报告本地路径；按实际情况说明 `download_errors`，不要回显签名直链或用本地路径假装预览。
