---
name: gemini-video
description: Gemini Omni 1.2 Flash 视频生成与编辑技能。当用户要求生成视频、做短视频、图生视频、把静态图变成动态、把视频延长、修改已有视频的画面或声音、生成带原生音频和旁白的视频，或提到 Gemini、Gemini Omni、gemini-omni-1.2-flash、文生视频、图生视频、视频编辑时使用。生成成功后必须把视频主动发送到当前会话，而不是只报告本地路径。
---

# Gemini Video（Omni 1.2 Flash）

## 目标

用 **Gemini Omni 1.2 Flash**（`gemini-omni-1.2-flash`）生成或编辑视频，产出
**带同步原生音频**的成片，并主动发送到当前会话。

本模型的核心差异点：

- **多轮有状态编辑**：用 `previous_interaction_id` 接着上一轮改，模型记住画面上下文，
  只改你提到的部分，不必重新上传素材。
- **参考一致性**：最多 6 张参考图（最多 2 个角色、每个角色 3 张），跨镜头保持人物与道具一致。
- **原生音频**：人声、环境音、音乐随视频一起生成，不需额外配音。

## 环境准备

| 变量 | 说明 |
| --- | --- |
| `GEMINI_API_KEY` | 必填。缺失时回退读取 `GOOGLE_API_KEY` |
| `GEMINI_BASE_URL` | 可选。默认 `https://generativelanguage.googleapis.com` |
| `GEMINI_REQUEST_TIMEOUT` | 可选。单次请求超时秒数，默认 300；视频建议 600 |

密钥**只从环境变量读取**，不要写进 `SKILL.md`、命令行参数、聊天回复或仓库文件。

## 硬性要求：会话回传

脚本成功后会返回 JSON，其中 `attachment_paths` 是**已复制到会话附件目录**的视频路径，
`video_paths` 是临时缓存里的原始路径。

**必须**在回复里用 Markdown 引用 `attachment_paths`：

```markdown
![生成结果](C:/Users/you/.looma/assets/attachments/gemini-video-1.mp4)
```

路径必须用**正斜杠**且位于 `~/.looma/assets/attachments/` 下，反斜杠路径不会渲染。
**不要**只回复「已生成到 xxx 路径」——只报路径等于没交付。预览渲染不能替代交付，
用户要的是可下载的原始文件。仅当路径无效或文件不存在时，才说明失败原因。

## 后台任务与轮询

视频生成通常需要数分钟。脚本内部把请求放到后台子进程，父进程最多等待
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
python scripts/generate_video.py --job-id "job-20260909-101010-abcdef12"
```

- **返回 `status: "failed"`**：把 `error` 原文告诉用户，**不要**自动重提。

视频建议用 `--wait-seconds 180` 或配合 `--server-async` 一次覆盖整个生成时长，
避免反复轮询。确实需要跨多轮时，每轮之间**向用户报一句当前阶段**。

## 快速流程

1. 确认 `GEMINI_API_KEY` 已配置。
2. 提取需求：镜头内容、运镜、光线、情绪、时长、宽高比、分辨率、是否要人声与音乐。
3. 调用 `scripts/generate_video.py`。
4. 按上面的会话回传规则交付视频。

## 场景速查

| 用户想要 | 参数组合 |
| --- | --- |
| 文生视频 | `--prompt "..." --duration 8` |
| 竖版短视频 | `--prompt "..." --aspect-ratio 9:16 --duration 10` |
| 图生视频 | `--prompt "turn this into realistic footage..." --image sketch.png` |
| 首尾帧插值 | `--first-image a.png --last-image b.png --prompt "..."` |
| 保持人物一致 | `--prompt "..." --image char1.png --image char2.png` |
| 编辑上传的视频 | `--prompt "..." --video clip.mp4` |
| 接着上一轮改 | `--prompt "把镜子做成液态涟漪" --previous-interaction-id "v1_..."` |
| 高清交付 | `--prompt "..." --resolution 1080p --delivery uri` |

## 参数选择

- **时长**：`--duration` 取 3 到 15 秒的整数，不填默认 10 秒。**首尾帧插值最长 10 秒**，
  超过会被接口拒绝。
- **宽高比**：只有 `16:9`（默认）和 `9:16`。
- **分辨率**：`360p`、`720p`（默认）、`1080p`、`4k`。**1080p 与 4K 都是上采样**，
  1080p 约 $0.104 每秒、4K 约 $0.209 每秒，720p 只要 $0.07 每秒。默认用 720p。
- **`--delivery uri`**：成片大于 4MB 时必须用，否则请求体超限。用 URI 交付时脚本会自动
  轮询文件状态直到 `ACTIVE` 再下载。
- **`--task`**：**先靠自然语言提示**，只有提示词无法命中目标模式时才用。`task` 会加上
  严格约束（限制输入数量、锁死多素材组合方式）。
- **`--no-store`**：不落库、同步返回更快，但**成片无法在后续轮次用
  `--previous-interaction-id` 继续编辑**，也不能和 `--delivery uri` 同用。
- **`--server-async`**：把任务放到服务端异步执行并轮询取回。视频生成常常超过
  标准 HTTP 连接限制，长视频建议加上。它要求服务端落库，与 `--no-store` 冲突。
- **`--max-retries`**：瞬时连接故障的重试次数，默认 3。密集调用时服务端偶尔会
  重置连接，客户端会自动退避重试。

## 素材传入规则

- **图片**：直接内联传入，最多 6 张。
- **视频**：脚本会自动先走 Files API 上传再以 URI 传入。单个输入视频必须不超过 15 秒。
- **参考视频数量**：3 到 10 秒的成片最多 3 个参考视频，11 到 15 秒最多 1 个，每个不超过 3 秒。
- **不要**在提示词里写 `<FIRST_FRAME>`、`<LAST_FRAME>`、`<IMAGE_REF_0>` 这类控制标签，
  它们**已废弃**。用自然语言说明每个素材的用途。

## 提示词规范

- **单场景**：模型默认会自己切多个镜头。要单镜头必须明说
  "in a single continuous shot"、"no scene cuts"。
- **去元素**：把否定写进提示词，如 "No dialogue"、"No extra sound effects"。
- **编辑要简短**：提示词越简单越好，复杂描述反而引发意外改动。改局部时补一句
  "Keep everything else the same"。
- **音频**：想指定音乐就写清楚，如 "Include calm background music"、"high energy techno beat"。
- **时间点**：可用自然语言或时间码区间，如 "After 3 seconds, a woman enters the scene"、
  `[0-5s] ... [5-10s] ...`。
- **视频内文字**：模型能渲染可读文字，招牌、字幕可指定内容。
- 默认用**简体中文**描述内容，保留必须出现在画面中的英文原文。

## 限制与边界

- **不支持**：`system instructions`、`temperature`、`top_p`、stop sequences、**negative prompts**。
  否定词要写进普通提示词（例如 "Do not do X"）。
- **不支持**多视频推理、音频输入或音频参考、voice editing、YouTube 视频作为素材源、
  Provisioned throughput。
- **地区限制**：EEA、瑞士、英国无法编辑或扩展**上传**的视频，也无法上传含未成年人的图像；
  含特定可识别人物的图像不支持。模型自己生成的视频在所有可用地区都能编辑与扩展。
- **扩展限制**：只能从末尾追加，每轮 3 到 10 秒，总长不超过 30 秒；取输入视频最后 10 秒作
  上下文，之前出现过的元素需在提示词里重申或用参考图补上。
- **对白限制**：不能给"正在说话"的**上传**视频扩展出额外对白（保持静音可以）；
  走 `--previous-interaction-id` 多轮扩展则可以生成对白。
- 生成耗时随时长与分辨率变化，**没有 SLA**，同步调用要预留超时余量。
- 所有成片带 **SynthID 隐形水印**；内容安全过滤按地区生效。
- 除英语外的语言未做完整评测，可能可用但效果不稳。
- **不要**在未收到失败结果与用户明确指示前重复提交同一需求。

## 常用命令

```bash
# 文生视频
python scripts/generate_video.py --prompt "纸飞机飞过喧闹图书馆的连续跟拍镜头" --duration 8

# 图生视频
python scripts/generate_video.py --image sketch.png \
  --prompt "turn this into realistic footage, using the drawing only as a guide for movement"

# 首尾帧插值
python scripts/generate_video.py --first-image a.png --last-image b.png \
  --prompt "从清晨的绿色森林平滑过渡到星空下的雪夜森林"

# 编辑上传的视频
python scripts/generate_video.py --video clip.mp4 \
  --prompt "人物碰到镜子的瞬间，让镜子像液体一样泛起涟漪"

# 接着上一轮改
python scripts/generate_video.py --previous-interaction-id "v1_..." --prompt "让小提琴消失"

# 查询后台任务
python scripts/generate_video.py --job-id "job-20260909-101010-abcdef12"
```
