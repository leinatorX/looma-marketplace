# pstack for Looma

[简体中文](#简体中文) · [English](#english)

## 简体中文

`pstack for Looma` 是 Lauren Tan（poteto）的 [pstack](https://github.com/cursor/plugins/tree/main/pstack) 的精简适配版。选择 `pstack-mode` 技能后，描述目标和可验收的结果；不需要另配模型、MCP 或安装脚本。

- **适用场景**：只读代码调查、疑难 Bug、新功能、保行为重构、代码评审和性能优化。
- **验收方式**：用和问题匹配的真实入口验证，报告通过、失败或未验证，并区分自动检查与实机验证。
- **默认边界**：不会自行委派、提交、推送、开 PR 或合并。不移植 Cursor 的 Bugbot、Benny、专用模型配置或 `cursor-team-kit` 工具。

**示例**：选中 `pstack-mode`，输入「设置页切换语言后标题没更新。先复现，再修复；在原页面验证中英文切换，不提交。」

## English

`pstack for Looma` is a focused adaptation of Lauren Tan (poteto)'s [pstack](https://github.com/cursor/plugins/tree/main/pstack). Select the `pstack-mode` skill and describe the goal and acceptance criteria. No extra model configuration, MCP server, or setup script is required.

- **Use for:** read-only code investigation, difficult bugs, features, behavior-preserving refactors, code review, and performance work.
- **Verification:** exercise the real entry point and report what passed, failed, or could not be checked. Distinguish automated checks from hands-on verification.
- **Defaults:** no automatic delegation, commits, pushes, PR creation, or merging. Cursor Bugbot, Benny, model configuration, and `cursor-team-kit` tools are not bundled.

**Example:** Select `pstack-mode` and ask: “The Settings title does not update after switching languages. Reproduce it first, fix it, and verify both languages on the same screen. Do not commit.”

## Upstream / 上游来源

- Lauren Tan, [pstack v0.15.51 source](https://github.com/cursor/plugins/tree/8b41f6814e682e6c9614ab8537724a0dc72bdc3a/pstack).
- This Looma adaptation has its own version and is not a drop-in port. See [LICENSE](LICENSE) for the original MIT notice.
- 图标来源 / Icon source: Lauren Tan 的 [GitHub 头像 / GitHub avatar](https://github.com/poteto)。头像仅标识上游作者，不代表其维护或认可此适配版。 / The avatar identifies the upstream author and does not imply maintenance or endorsement of this adaptation.
