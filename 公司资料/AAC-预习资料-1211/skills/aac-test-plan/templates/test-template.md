# 集成测试计划（test.md 骨架）

> 复制到 `{aac_root}/{change_id}/test.md`（缺省 `.aac/{change_id}/test.md`），替换 `{...}`。
> 两张表由脚本渲染写入标记对之间，手写内容会被整体覆盖。
> 读法：第一屏「先读这一段」给要确认计划的人看；用例细节在后，执行时按 §3.1 逐条跑。

## 先读这一段

> 给要确认这份计划的人看：验了多少条需求、有多少用例、要他确认哪三件事。
> 块内文字由 `plan_table.py -w` 在写表后按文档重算，**不要手改**。

<!-- plan-front:start -->
<!-- plan-front:end -->

## 1. 标识与确认记录

| 项 | 内容 |
|------------|----------------------------------------|
| 计划 ID | TP-{change_id} |
| 对应变更 | {change_id} |
| 关联 Spec | `{aac_root}/{change_id}/spec.md` |
| 关联宪法 | `{repo_root}/constitution.md`（若工程有） |
| 制定人 / 日期 | {author}（AI 预生成）/ {date} |
| 确认记录 | — |
| 末次修订 | {date} — v1 初稿 |

> `确认记录` 是一行日志，不是状态：`{date} {确认人}确认{确认了什么}`，多次确认追加，不覆盖旧行。
> **改过用例表或数据来源就追加一行新的，不要改写旧行**——旧行记录的是历史事实，改写它等于抹掉「谁看过哪一版」。
> 下游开工前须把用例表贴给用户、等到回应，不得以后面这一行替代确认动作。

## 2. 需求追溯

| AC-ID | 需求（原文摘要） | 覆盖用例 |
|-------|-----------------|---------|
| AC-{n} | {一句话} | TC-{MOD}-001, TC-{MOD}-002 |

> 每条 AC 至少 1 条用例。反向也看一次：用例表里有没有哪条的「AC」列是空的——空的说明这条用例在给没有需求支撑的东西做验收。

## 3. 用例清单

测试怎么跑沿用工程既有约定，本节只写本次的例外：

- 测试库：{如 `it` profile 连 `TEST_DB_URL` / 用 Testcontainers；无特殊写「同工程默认」}
- 外部依赖：{哪些用 Mock、哪些走真实}
- 本次不适用：{如「一致性：无缓存」「安全：内网接口」；没有就整行删掉}

### 3.1 用例表

> 由脚本渲染，禁止手写：
>
> ```bash
> python <skill>/scripts/plan_table.py -t cases -j qa/cases.json -w test.md
> ```
>
> 字段规范见 `references/plan-table.md`。

<!-- plan-table:cases:start -->
<!-- plan-table:cases:end -->

### 3.2 待回归用例

> 走同一路径的存量集成测试，只列集成测试，不含单测。没有就整节删掉，不算漏写。
>
> ```bash
> python <skill>/scripts/plan_table.py -t regression -j qa/regression.json -w test.md
> ```

<!-- plan-table:regression:start -->
<!-- plan-table:regression:end -->

**未决与风险**：{无 / spec 未明确的点 + 已上浮给谁 + 何时答复}
