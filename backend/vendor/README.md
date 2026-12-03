# vendor/executor

从 Skill Repository 的 `src/executor/` 原样复制（2026-12-03），没有改动：
`__init__.py config.py runtime.py rpc.py skill_tools.py skill_env.py trace.py usage.py limits.ts usage.ts skill_tools.ts`。

调用模型的方式和主项目完全一样：Python 通过 JSONL RPC 启动 Pi（node），模型和工具循环都在 Pi 里；
数据库工具（`backend/env/tools`，同样复制自 `src/domains/bird/env/tools`）和 Skill 自带的工具由 `skill_tools.ts` 注册。

主项目的 executor 更新后，如需同步，重新复制这几个文件即可。
