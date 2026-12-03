# NL2SQL 过程展示

给一道 BIRD 题（或自己输入问题并选择数据库），让模型按一个分阶段的 nl2sql Skill 一步步做题。每完成一个阶段，后端就把结构化结果推给页面，页面马上把这一步画出来：

1. **读懂问题**：在原句上高亮起作用的片段，并列出类型和含义；说明答案的形状；列出要到库里确认的疑问。
2. **对上数据库**：只画出用到的表和列，用线把片段连到列上，表之间画出连接。每个对应都附有依据：模型给的理由、列说明、库里实际存的值及行数、取值分布，以及**考虑过但没选的候选和原因**。
3. **拼出条件**：给出连接路径，并按“筛选 / 计算 / 输出”分组列出条件卡片。点卡片里的片段，原句中对应的位置会闪一下。
4. **写出并验证 SQL**：SQL 各段的颜色和第 3 步的卡片一一对应，鼠标移上去能看到这一段来自原句的哪里。下面依次是尝试记录、模型自检、实际执行结果，以及和标准答案的对比。

每一步都有一份可以折叠的“过程记录”，里面是模型实际调用的工具和查询。

## 目录

```
contract/          接口契约：nl2sql.schema.json（唯一来源）、types.d.ts（生成）、README.md（说明）
fixtures/          示例数据：四个阶段各一份，加上一整场的事件流 demo_run.jsonl
frontend/          页面：index.html / style.css / app.js，不需要构建
backend/
  nl2sql_showcase/ 后端，只用 Python 标准库（3.11+）
  vendor/executor/ Skill Repository 的 executor，原样复制（调用 Pi 的方式与主项目相同）
  env/tools/       数据库工具 db_schema / db_columns / db_query（复制自主项目）
  skill/           schema-grounded-sql-querying Skill（复制自主项目）
scripts/           gen_types.py / build_fixtures.py / check_contract.py
config.example.toml
```

## 只看界面（不调用模型、不需要数据）

```bash
cd backend
python -m nl2sql_showcase --port 8766
```

打开 <http://127.0.0.1:8766/>，点“看示例”。示例是 minidev-195（financial 库），里面的取值、行数和结果都是从服务器上的真实数据库读出来的。勾选“示例逐步播放”后，每一步要点“下一步”才继续，适合现场讲解。

## 在服务器上运行（真正调用模型）

服务器 `115.156.79.2`，放在一个**独立目录**里（例如 `/home/amax/ky/nl2sql-showcase`），不要放进 Skill-Repository。

1. 把本项目复制到这个目录。
2. 复制配置：`cp config.example.toml config.toml`，然后填写 `[model]` 的 `name`、`base_url`、`api_key`。其余项默认已经指向服务器上的路径：
   - `executor.pi_dir`：复用主项目的 `external/pi`（只读，不会改动它）。
   - `data.split_dir`：主项目的 `data/bird_split`；数据库目录从其中的 `split_manifest.json` 读取（`/data/ky-data/bird/dev/dev_databases`）。
   - 端口为 `8766`（主项目占用 8765）。
3. 启动（用主项目的 conda 环境即可，它有 Python 3.11 和 PyYAML，不需要再装别的包）：

```bash
cd /home/amax/ky/nl2sql-showcase/backend
nohup /home/amax/anaconda3/envs/skill-repo/bin/python -m nl2sql_showcase > ../server.log 2>&1 &
```

启动时会打印数据和模型是否可用；不能真跑时会写明原因，此时页面上仍然可以看示例。

4. 打开 <http://115.156.79.2:8766/>。

每次运行会在 `runs/<run_id>/` 下留下工作目录，其中 `.trace/` 是 Pi 的完整轨迹，可以随时删除。

## 模型怎么被调用

和 Skill Repository 完全相同：`PiExecutor` 通过 JSONL RPC 启动 Pi（node），模型的循环和工具都在 Pi 里运行。数据库只能通过 `db_*` 工具访问（只读），Skill 自带的 `profile_column` 也会注册进去。工作目录里只有 Skill 和 `task.md`，不含标准答案。

四个阶段是同一个 Pi 会话中的四轮对话，后面的阶段能看到前面的结论。每一轮都要求模型读取对应的阶段说明（`skill/stages/0N-*.md`），最后输出一个 `<stage_output>{...}</stage_output>`。后端解析这个输出，补上能自己核对的部分（见 `contract/README.md`），按契约校验后推给页面。输出格式不对时，会让模型重新给一次；仍然不对，这一步就算失败，页面上会写明原因。

## 改接口时

```bash
python scripts/gen_types.py        # schema → types.d.ts
python scripts/build_fixtures.py   # 重写示例数据并校验
python scripts/check_contract.py   # 检查示例数据、事件顺序、types.d.ts 是否和 schema 一致
```
