<!--
用例表（§3.1）模板。

用法：python plan_table.py -t cases -j cases.json -w test.md
含 {{...}} 的行是行模板（每条用例渲染一行），其余行为固定表头。
请勿改动列顺序与列名：check_tc.py 按列名读取，改列名会让已有计划解析失败。
字段语义见 references/plan-table.md。
-->
| TC-ID | 场景 | 步骤 | 预期 | 证据 | AC | 优先级 | 数据准备 |
|------|------|------|------|------|----|--------|---------|
| {{tc_id}} | {{endpoint}} {{title}} | {{test_steps}} | {{expected}} | {{evidence}} | {{ac}} | {{priority}} | {{data_prep}} |
