# I01 按任务 ID 查询

收到时间为 2026-11-25 23:15（北京时间）。

## 学习者原始 SQL

```sql
SELECT title FROM i01_probe_tasks WHERE id = 'abc-123'
```

## AI 接入

查询正确。从 API 响应取出实际 ID，用 SQLAlchemy 参数 `:task_id` 传给同一查询，再断言查到的标题等于提交的标题。[集成测试](../../backend/tests/test_entry_probe.py)另验证响应状态和清理后的记录，运行结果待收集。
