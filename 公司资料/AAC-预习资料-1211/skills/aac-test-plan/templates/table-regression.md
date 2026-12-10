<!--
待回归用例表（§3.2）模板。

用法：python plan_table.py -t regression -j regression.json -w test.md
JSON 顶层为 {"regression": [...]}，每条：tc_id / source / note。
无回归用例时整个 §3.2 可删掉，不填不算漏写。
-->
| TC-ID | 来源 | 说明 |
|-------|------|------|
| {{tc_id}} | {{source}} | {{note}} |
