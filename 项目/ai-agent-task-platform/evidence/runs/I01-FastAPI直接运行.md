# I01 FastAPI 示例直接运行

收到时间为 2026-11-25 23:10（北京时间）。

## 学习者回传的终端输出

```text
uv run python 01_Projects/AI_Professor/项目/ai-agent-task-platform/spikes/entry_probe/app.py
Traceback (most recent call last):
  File "/Users/paipai/Documents/PARA/01_Projects/AI_Professor/项目/ai-agent-task-platform/spikes/entry_probe/app.py", line 3, in <module>
    from fastapi import FastAPI
ModuleNotFoundError: No module named 'fastapi'
```

## AI 诊断

Python 已找到示例文件。当前运行环境缺少 FastAPI，前一个连接探针的内联依赖只用于该探针。示例定义 `create_app(engine)`，完整实验会在测试里调用该函数，再用 TestClient 发送请求。待接入查询后，在同一运行命令中为测试提供依赖。参考 [uv 脚本依赖](https://docs.astral.sh/uv/guides/scripts/#declaring-script-dependencies)和 [FastAPI TestClient](https://fastapi.tiangolo.com/tutorial/testing/#using-testclient)（2026-11-25 查阅）。

## 待复测的集成验证

在项目根执行：

```bash
I01_DB_PASSWORD=i01-local-only uv run --no-project --python 3.12 \
  --with fastapi --with httpx --with pytest \
  --with 'SQLAlchemy>=2.0,<2.1' --with 'psycopg[binary]>=3,<4' \
  python -m pytest -q backend/tests/test_entry_probe.py::test_create_probe_persists
```

pytest 通过 TestClient 调用 FastAPI，再用独立事务按响应 ID 查询 PostgreSQL，核对标题并清理本次生成的记录。涉及版本为 Python 3.12、SQLAlchemy 2.0 系列、Psycopg 3 系列和 PostgreSQL 17.12。临时依赖的确切版本待在运行环境验证后登记。参考 [uv run](https://docs.astral.sh/uv/reference/cli/#uv-run)、[SQLAlchemy 2.0 参数传递](https://docs.sqlalchemy.org/en/20/tutorial/dbapi_transactions.html#sending-parameters)（2026-11-25 查阅）。

## 2026-11-25 23:19（北京时间）复测通过

> 确实1 pass了

学习者报告集成验证通过。测试覆盖成功响应、按实际 ID 在独立事务中读到正确标题，以及清理后原 ID 不再存在。完整 pytest 输出未回传，实际包版本和镜像摘要待在 I02 记录。

版本标识为 I01 通过快照。项目根的三个文件 SHA-256：

```text
d07ef8de148898f26ca81bd5213bdca7e4314e649d932211d2ab038449eb4fd2  backend/tests/test_entry_probe.py
253efe2fd2eacd485c782517462e15bf564c0f7e0d28663d772c34ac35767377  spikes/entry_probe/app.py
8c6f16abf9fdc318466ec2cec92a1b1243d91ddb6023987a6bbe2c115ee3fc35  spikes/entry_probe/check_db.py
```
