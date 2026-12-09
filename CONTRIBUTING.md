# 贡献插件

1. 阅读 [`docs/CREATE_PLUGIN.zh-CN.md`](docs/CREATE_PLUGIN.zh-CN.md)。
2. 从 `templates/basic-plugin` 复制插件骨架到 `plugins/<plugin-name>`。
3. 完成 `.codex-plugin/plugin.json` 和至少一个 `SKILL.md`。
4. 在 `.agents/plugins/marketplace.json` 末尾追加插件条目。
5. 执行 `python scripts/validate.py --all` 与 `python -m unittest discover -s tests -p "test_*.py"`。
6. 提交 Pull Request，说明插件用途、外部依赖、权限需求和验证方式。
7. 带脚本的技能按
   [`docs/CREATE_PLUGIN.zh-CN.md` 的 stdout 进度协议](docs/CREATE_PLUGIN.zh-CN.md) 输出进度：
   状态变化时向 stdout 打单行 JSON，最终结果用缩进多行 JSON，不要往 stdout 打其他内容。

维护者会重点检查名称唯一性、Skill 触发描述、密钥泄露、危险命令、外部下载和
MCP 配置写入行为，以及技能脚本是否遵守 stdout 进度协议。插件不能绕过 Looma 的用户授权边界。
