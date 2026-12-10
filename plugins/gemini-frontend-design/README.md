# Gemini Frontend Design · 前端视觉设计

> **原作者与来源**
>
> 本插件收录自 Google Gemini 团队维护的开源项目 Gemini DemoLab：
> <https://github.com/google-gemini/demolab/tree/main/skills/gemini-frontend-design>
>
> 上游 Skill 版本 `1.0.0`（见上游 frontmatter `metadata.version`），取自上游 `main` 分支提交
> `482f4ef68d6faf4daca4443aca7a63d073f8f21d`。许可为 Apache-2.0，已随插件保留 `LICENSE`。
>
> 本市场条目仅做 Codex / Looma 清单格式对齐、触发边界收敛与工具名称本地化；设计规范正文完整保留上游内容。

## 能力范围

本插件包含 **1 个 Skill**：

| 目录 | 加载后 Skill ID | 职责 |
| --- | --- | --- |
| `gemini-frontend-design` | `plugin:gemini-frontend-design:gemini-frontend-design` | 为网站与 Web 应用确立明确视觉方向：首屏构图与是否使用 hero、字体家族与字号层级纪律、配色与主题变量、定制图像、滚动与交互动效，以及交付前的整页视觉复核清单 |

## 与 modern-web-guidance 的分工

两个 Skill 都会在「做网页」时命中，边界已在 `SKILL.md` 第 0 节写明：

- **本插件**负责视觉方向：版式、首屏、字体层级、配色、图像、动效与视觉自检。
- **`modern-web-guidance`** 负责平台与工程正确性：HTML/CSS/JS 现代 API、无障碍语义、表单、性能（LCP/INP/CLS）、安全与兼容回退。
- 同一任务同时涉及两者时，先按 `modern-web-guidance` 检索平台规范，再用本插件的视觉约束落地，不得用视觉偏好覆盖平台规范。

## Looma 适配说明

1. **Frontmatter 收敛**：Looma 市场校验脚本 `scripts/validate.py` 要求 `SKILL.md` frontmatter 只包含 `name` 与 `description`，已移除上游的 `license` 与 `metadata` 字段；许可与作者信息移入 `.codex-plugin/plugin.json` 与 `LICENSE`。
2. **触发边界**：在 `description` 中补充中文触发词（落地页、官网、首屏、视觉风格、配色、字体、动效）并显式声明工程规范交给 `modern-web-guidance`，避免两个 Skill 抢占同一触发面。
3. **工具名称本地化**：上游第 3 节写死的 `generate_image` 改为「可用的图片生成能力」，并点名 Looma 侧的 `image-generator` 插件；第 5 节的 browser/screenshot 表述改为浏览器工具或本地无头截图流程，保留桌面首屏、首屏以下与 `390x844` 移动端三张截图的检查要求。
4. **新增第 0 节**：写明职责范围与交接规则，后端、基础设施与数据类任务不触发本 Skill。

## 运行要求

- 无脚本、无外部网络依赖、无 MCP、无 Hooks，纯提示词型 Skill。
- 若需要生成定制图像，依赖用户已安装的图片生成插件；未安装时按正文要求退回内联 SVG / CSS / Canvas 方案。
