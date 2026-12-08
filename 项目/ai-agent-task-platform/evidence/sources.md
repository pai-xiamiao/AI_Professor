# 第一期版本基线与外部来源索引

> 锁定时间：2026-12-08 15:00（北京时间）  
> 对应阶段：第一期 I02（工具链与项目骨架）  
> 项目根：`项目/ai-agent-task-platform/`

## 一、已锁定的运行与工具链版本

| 组件 | 实际版本 / 标识 | 说明 |
| --- | --- | --- |
| Python | `3.12.16` | `pyproject.toml` 约束 `>=3.12,<3.13` |
| uv | `0.13.9` | 统一管理虚拟环境与跨平台 `uv.lock` |
| Docker Server | `29.10.0`（云端复现）/ `29.7.2`（学习者 Mac） | 本地与云端均使用官方 `postgres:17` 镜像 |
| PostgreSQL 服务端 | `17.12 (Debian 17.12-1.pgdg13+1)` | 专用库 `ai_professor_probe` |
| PostgreSQL 镜像摘要 | `postgres@sha256:97fb53376be3e4fb1a8a61421daa69dcc3bf2fa39bda3259f5245f9a455af1a9` | 免登录拉取 |
| `fastapi` | `0.165.2` | 生产运行依赖 |
| `starlette` | `1.10.0` | `fastapi` 间接依赖 |
| `pydantic` | `2.14.4` | `fastapi` 间接依赖 |
| `SQLAlchemy` | `2.0.59` | 生产运行依赖（锁定 2.0 系列） |
| `psycopg` / `psycopg-binary` | `3.3.9` | 生产运行依赖（锁定 Psycopg 3 系列） |
| `pytest` | `9.2.0` | 开发/测试依赖（`dev` 组） |
| `httpx` | `0.29.0` | 开发/测试依赖（`dev` 组，学习者决定先保留已验证版本，暂不切换 `httpx2`） |

## 二、锁定文件摘要（SHA-256）

```text
19c96402718fe2c8339aa9a12bea55926ba6c47f78a68b5803b345a4ec025997  pyproject.toml
5a5b3167b152775b59c510a41d03cb60b9f6df310d655431b8b15064ddba648e  uv.lock
7c12978957b88ac740f271c4e0a406accd94faf56ebee4646c  backend/app/main.py
```

## 三、外部官方文档来源（已核对免登录）

| 编号 | 文档 | 访问日期 | 适用版本 | 当前用途 |
| --- | --- | --- | --- | --- |
| F1 | [FastAPI First Steps](https://fastapi.tiangolo.com/tutorial/first-steps/) | 2026-11-24 | FastAPI `0.165.2` | 最小应用工厂 `backend/app/main.py` |
| F2 | [FastAPI Testing](https://fastapi.tiangolo.com/tutorial/testing/) | 2026-11-24 | FastAPI `0.165.2` | `TestClient` 回归测试结构 |
| S1 | [SQLAlchemy 2.0 Engine & Transactions](https://docs.sqlalchemy.org/en/20/tutorial/dbapi_transactions.html) | 2026-11-24 | SQLAlchemy `2.0.59` | 引擎与显式事务块 |
| PG1 | [PostgreSQL 17 Constraints](https://www.postgresql.org/docs/17/ddl-constraints.html) | 2026-11-24 | PostgreSQL `17.12` | 数据库约束规范（I03/I04） |
| U1 | [uv Projects & Locking](https://docs.astral.sh/uv/concepts/projects/sync/) | 2026-12-08 | uv `0.13.9` | 单一跨平台 `uv.lock` 与依赖组管理 |
| D1 | [Postgres 官方镜像](https://hub.docker.com/_/postgres) | 2026-11-25 | `postgres:17` | 本地/云端一致数据库容器 |
