# Gemini 媒体工作室（gemini-media-studio）

把 Google Gemini 的三条多媒体生成能力打包成一个 Looma 插件：**生图、生成视频、生成音乐**。
三个技能共用同一套调用约定（Interactions API）、同一套鉴权、同一套产物回传与任务调度逻辑。

## 技能

| 技能 | 模型 | 能力 |
| --- | --- | --- |
| `gemini-image` | `gemini-nano-banana-3` | 文生图、参考图编辑、原生透明通道、图层分解、物体分割、硬蒙版编辑、直接放大到 8K、分层 SVG |
| `gemini-video` | `gemini-omni-1.2-flash` | 文生视频、图生视频、首尾帧插值、多轮有状态编辑、上传视频编辑、视频扩展，带原生音频 |
| `gemini-music` | `lyria-3.5` / `lyria-3-clip-preview` | 44.1 kHz 立体声音乐、曲式结构、自定义歌词、图生音乐、纯器乐、多语言 |

## 安装与配置

插件不携带任何密钥，需要用户自行配置环境变量：

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `GEMINI_API_KEY` | 是 | Gemini API Key。缺失时回退读取 `GOOGLE_API_KEY` |
| `GEMINI_BASE_URL` | 否 | 服务地址，默认 `https://generativelanguage.googleapis.com` |
| `GEMINI_REQUEST_TIMEOUT` | 否 | 单次请求超时秒数，默认 300 |

```powershell
$env:GEMINI_API_KEY = "你的密钥"
```

## 目录结构

```text
gemini-media-studio/
├── .codex-plugin/plugin.json
├── assets/
│   ├── icon.svg          # Google 官方 Gemini 极光星光矢量源文件
│   └── icon.png          # 由 SVG 渲染的 256x256 透明 PNG，供市场展示
├── shared/
│   └── _gemini_client.py          # 三个技能共用的客户端（单一副本）
└── skills/
    ├── gemini-image/
    │   ├── SKILL.md
    │   ├── agents/openai.yaml
    │   ├── references/api.md
    │   ├── references/prompting.md
    │   └── scripts/generate_image.py
    ├── gemini-video/
    │   ├── SKILL.md
    │   ├── agents/openai.yaml
    │   ├── references/api.md
    │   └── scripts/generate_video.py
    └── gemini-music/
        ├── SKILL.md
        ├── agents/openai.yaml
        ├── references/api.md
        └── scripts/generate_music.py
```

共享客户端放在插件根目录的 `shared/` 下作为**单一副本**。三个能力共用同一个端点、
鉴权、响应解析与任务调度，拆成三份物理副本会带来版本漂移风险，因此刻意不复制。
技能脚本会逐级向上查找 `shared/_gemini_client.py`，找不到时给出明确报错而不是静默失败。

## 设计要点

- **零第三方依赖**：全部脚本只用 Python 标准库（`urllib`），不需要 `pip install`。
- **后台任务机制**：视频与完整歌曲生成常需数分钟，脚本把请求放到后台子进程执行，
  父进程最多等待 50 秒；未完成时返回 `job_id`，用同一个 `job_id` 继续轮询，
  避免单次脚本调用被宿主超时打断。
- **会话可见才算交付**：产物落盘后输出绝对路径，并附 `session_delivery_required` 标记，
  提示 Agent 必须把文件发回当前会话，而不是只报告本地路径。
- **密钥不落盘**：命令行传入的 `--api-key` 只通过子进程环境变量透传，不写进任务目录里的
  请求文件；仓库内不包含任何密钥。

## 已知边界

- 三个模型**都没有免费层**，图像与视频按 token 计费，音乐按请求计费，成本模型不同。
- Gemini Omni 1.2 Flash **不支持** Function calling、Structured outputs、URL context；
  这三个技能只能作为生成后端，不能充当 Agent 的工具调用通道。
- Lyria 不支持多轮编辑，只支持单轮生成。
- 部分能力有地区限制（如 EEA、瑞士、英国无法编辑上传的视频）。

## 贡献指南

给这个插件改代码前请先读完这一节。

### stdout 是宿主保留的进度通道

宿主会实时读取脚本的 stdout，把其中**单行 JSON** 当作进度事件，驱动**命令卡片**的进度
显示。完整协议见
[`docs/CREATE_PLUGIN.zh-CN.md` 的 stdout 进度协议](../../docs/CREATE_PLUGIN.zh-CN.md)。

注意这与 Looma 原生的「正在生成图片」**点阵卡片**是两套 UI：点阵属于 Codex 内置
`image_gen` 工具，宿主只有在会话里出现 `image_generation_call` item 时才渲染它，
**技能脚本无法自己产生这个 item**。所以本插件的生图不会显示那个点阵动效，
只会在命令卡片上显示上面这套进度。需要点阵动效请改用宿主内置生图工具。

改动脚本时务必守住这几条：

- **stdout 只允许出现两类内容**：单行的进度 JSON，和最终结果的缩进多行 JSON。
- 进度事件必须带 `task_status`、`task_progress`、`size`、`session_delivery_status`。
- **没有真实百分比就把 `task_progress` 置为 `null`**，不要伪造，界面会把假值显示出来。
- 人类可读的日志写 **stderr**。stderr 也会实时显示在终端卡片上，但不会干扰宿主解析。
- 父进程负责把进度转发到 stdout；后台子进程的 stdout 指向 `worker.log`，不要依赖它。

### 共享客户端是单一副本

`shared/_gemini_client.py` 是三个技能共用的**唯一一份**实现，放在插件根目录的 `shared/`
下，技能脚本逐级向上查找它。**不要**把它复制到各技能目录：三份副本必然出现版本漂移，
而漂移后的 bug 极难定位。改它的时候三个技能一起受益，只有一处要维护。

### 产物必须投递到会话

产物只落在临时目录里，用户在聊天窗口是拿不到的（带 Alpha 通道的 PNG 尤其如此，预览
渲染会丢掉透明信息）。`build_delivery_result()` 会把产物复制到
`~/.looma/assets/attachments/` 并在结果里给出 `attachment_paths`，Skill 文档要求
Agent 用 Markdown 逐个引用它们。新增能力线时不要绕过这一步。

### 改动后必须跑的验证

```powershell
python -m py_compile plugins/gemini-media-studio/shared/_gemini_client.py
python scripts/validate.py --all
python -m unittest discover -s tests -p "test_*.py"
```

改了请求体字段或响应解析，还要用真实 API Key 跑一遍对应技能——mock 服务端验证不了
字段名是否被 Gemini 接受。

## 相关文档

- [Gemini 图像生成](https://aistudio.google.com/docs/image-generation)
- [Gemini Omni Flash 视频](https://aistudio.google.com/docs/omni)
- [Lyria 3.5 音乐](https://aistudio.google.com/docs/music-generation)
- [Gemini API 定价](https://aistudio.google.com/docs/pricing)

## 许可证

[MIT](../../LICENSE)
