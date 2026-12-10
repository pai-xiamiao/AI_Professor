# 用例 JSON 字段规范

`test.md` 的两张表由 `scripts/plan_table.py` 从 JSON 渲染，**不手写**。手写 8 列表会错列，
单元格混进 `|` 或换行时下游解析失败，还很难定位。

```bash
python <skill>/scripts/plan_table.py -t cases      -j qa/cases.json      -w test.md
python <skill>/scripts/plan_table.py -t regression -j qa/regression.json -w test.md
```

去掉 `-w` 打印到标准输出，先看效果再落盘。`-w` 只替换 `<!-- plan-table:cases:start -->`
与 `…:end -->` 之间的内容，标记缺失直接报错，不猜位置；脚本幂等，可反复重跑。

## cases.json

```json
{
  "cases": [
    {
      "tc_id": "TC-ORD-001",
      "title": "创建订单-正流程",
      "endpoint": "POST /api/order",
      "test_steps": "1. 调创建订单接口 2. 查 order 表",
      "expected": "HTTP 200 且 code=\"SUCCESS\" ← AC-1；order 表新增 1 条 status=CREATED ← spec §3.2 order.status",
      "data_prep": "预置用户 U001 与商品 P001（SQL 插入，teardown 清理）",
      "ac": "AC-1",
      "priority": "P0",
      "evidence": "响应+库"
    }
  ]
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `tc_id` | 是 | `TC-模块[-子模块]-编号`，末段至少 3 位数字，全局唯一 |
| `title` | 是 | 场景名，一句话。**不含端点**，端点写在 `endpoint` |
| `test_steps` | 是 | 单行书写：`1. 做 A 2. 查 B`。步数不设下限，一件事能断言清就写一步 |
| `expected` | 是 | 确定性断言，见下 |
| `data_prep` | 是 | 前置数据的来源与值。人工输入的，**值写在这一列** |
| `endpoint` | 否 | `POST /api/order`。与 `title` 渲染进同一列 |
| `ac` | 否 | 关联 AC，多条用 `AC-1, AC-3` |
| `priority` | 否 | `P0`–`P3`，缺省 `P2` |
| `evidence` | 否 | `响应` / `响应+库` / `响应+库+日志`，缺省 `响应` |

就这九个字段。没有 `description`、`behavior`、`depends_on`、`side_effects`——前两个
和 `title` 重复，后两个没有消费方。用例间不该有依赖，有依赖就说明前置没写清。

### expected 的三条要求

1. **确定**：具体状态码、具体字段值、具体副作用。不出现"正常""成功""正确"。
2. **可执行**：照它就能直接写出断言。
3. **带出处**：`← AC-3` 或 `← spec §2.2 错误表 ORDER_DUPLICATED`。

```
HTTP 409 且 reasonCode="ORDER_DUPLICATED" ← AC-3 / spec §2.2 错误表
pay_order 表该 order_no 仍为 1 条 ← spec §3.2 pay_order.order_no 唯一约束
```

没有出处时标 `N/A` 加原因，或上浮澄清。**不要自拟错误码。**

### evidence 怎么选

| 取值 | 何时用 | 要落的文件 |
|---|---|---|
| `响应` | 纯查询、只判返回 | `response.json` |
| `响应+库` | 写库、改状态的默认选择 | 加 `before.json` + `after.json` |
| `响应+库+日志` | 需证明没打敏感信息，或日志是验收面 | 再加 `app.log` |

纯查询用例不必为凑"证据齐全"硬造一次 DB 断言——那是噪音，不是严格。

## regression.json

```json
{ "regression": [ { "tc_id": "TC-DOC-002", "source": "DocumentIT#upload_TC_DOC_002", "note": "改动涉及仓储层" } ] }
```

`source` 写清是哪段存量测试，`note` 写清为什么会被本次变更波及。只列集成测试。

## 校验规则

一次性汇总全部问题，不 fail-fast。阻断项：JSON 语法（报错定位到行列）、顶层结构、
必填字段缺失或空串、字段类型非字符串、未识别字段（给拼写建议，防字段名被静默丢弃）、
`tc_id` 格式与唯一、`priority` / `evidence` 枚举、单元格含 `|` 或换行。

`expected` 无出处锚点只提示不阻断——出处是否成立只能人看。

```
cases 数据校验失败：共 2 条记录，发现 2 处问题。
  - cases[0]（PAY-1） 字段 tc_id 格式不合法（实际 'PAY-1'），期望 TC-模块[-子模块]-编号，如 TC-ORD-001
  - cases[1]（TC-ORD-002） 字段 evidence 取值非法（实际 'db'），可选：响应 / 响应+库 / 响应+库+日志
```

按提示改 JSON 后重跑，不用猜失败原因。
