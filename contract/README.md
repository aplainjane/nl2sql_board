# 接口契约

**唯一来源：[`nl2sql.schema.json`](nl2sql.schema.json)**（JSON Schema）。

- 后端：每条事件、每个 JSON 响应在发出前都用它校验（`backend/nl2sql_showcase/contract.py`）。不符合的阶段结果不会发给前端，而是变成一条 `stage_failed`。
- 前端：类型来自 [`types.d.ts`](types.d.ts)，由 `python scripts/gen_types.py` 从 schema 生成，不要手改。`frontend/app.js` 开了 `// @ts-check`，用编辑器打开时会按这些类型检查。
- 示例数据：`fixtures/` 下的文件由 `python scripts/build_fixtures.py` 生成并校验。
- 改字段的步骤：改 schema → `python scripts/gen_types.py` → 改前后端 → `python scripts/check_contract.py`。

## 接口

| 请求 | 返回 |
|---|---|
| `GET /api/meta` | `Meta`：能否真跑模型、能否读到数据，不能时给出原因 |
| `GET /api/questions` | `QuestionList`：题目（不含标准答案）和数据库列表 |
| `GET /api/run?question_id=minidev-195` | SSE 流，每条是一个 `RunEvent` |
| `GET /api/run?db_id=financial&question=...&evidence=...` | 同上，自己输入的问题（没有标准答案可比） |
| `GET /fixtures/demo_run.jsonl` | 一场完整示例，每行一个 `RunEvent`，和 SSE 的内容完全一样 |

SSE 每条：`event: <type>`，`data: <RunEvent 的 JSON>`。前端断开连接即停止这场运行。

## 事件顺序

```
run_started
  stage_started(parse) → stage_trace × n → stage_completed(parse, ParsePayload)
  stage_started(link)  → stage_trace × n → stage_completed(link,  LinkPayload)
  stage_started(plan)  → stage_trace × n → stage_completed(plan,  PlanPayload)
  stage_started(sql)   → stage_trace × n → stage_completed(sql,   SqlPayload)
run_finished
```

任何阶段出错时，发 `stage_failed`，后面的阶段不再进行，直接 `run_finished(status=failed)`。`seq` 从 1 递增。

## 四个阶段各自回答什么

| 阶段 | 回答的问题 | 主要字段 |
|---|---|---|
| `parse` 读懂问题 | 题目到底要什么 | `mentions`（原句片段、类型、位置）、`answer_shape`（输出列 / 行数 / 排序）、`ambiguities`（要到库里确认的疑问） |
| `link` 对上数据库 | 每个词落在哪张表、哪一列，库里实际存什么 | `tables`（只含用到的列）、`joins`、`links`（证据 `evidence` + 放弃的候选 `rejected`）、`resolutions`（回答第 1 步的疑问） |
| `plan` 拼出条件 | 怎么连表、怎么筛、怎么算 | `clauses`：每条有 SQL 片段、说明、来自原句的哪些片段 |
| `sql` 写出并验证 | SQL 能跑吗，结果对吗 | `parts`（SQL 按条件切段，拼起来就是 `sql`）、`attempts`、`checks`、`result`（后端实际执行）、`gold`（和标准答案的对比） |

哪些是模型给的，哪些是后端自己核对的：

- 模型给：片段及含义、对应关系和理由、放弃的候选、条件、SQL 及分段、尝试记录、自检。
- 后端补：片段在原句中的位置；列的类型、主键和说明（来自 `database_description`）；连接是否为库中声明的外键；取值在库中有几行、该列的取值分布；SQL 的执行结果；与标准答案的对比（按 BIRD 规则，比较结果行的集合）。

位置 `start`/`end` 按 Unicode 码点计，左闭右开；原句里找不到的片段，位置为 `null`。
