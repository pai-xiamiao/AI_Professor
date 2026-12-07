# I01 PostgreSQL 镜像预检

收到时间为 2026-11-25 22:43（北京时间）。

## 学习者回传的终端输出

```text
docker image inspect postgres:17 --format '{{json .RepoDigests}}'

Error response from daemon: No such image: postgres:17
```

## 结果

Docker 引擎已响应，本地没有 `postgres:17` 镜像。下一步拉取镜像并记录摘要。参考 [PostgreSQL 官方镜像](https://hub.docker.com/_/postgres) 和 [Docker 拉取命令](https://docs.docker.com/reference/cli/docker/image/pull/)（2026-11-25 查阅）。

## 2026-11-25 22:57（北京时间）拉取反馈

> 好了镜像拉取了。

学习者报告拉取成功。摘要待保存，AI 会话无法访问 Docker socket。可用 `docker image inspect postgres:17 --format '{{json .RepoDigests}}'` 获取。

## 待执行的启动和验证

使用专用练习库，数据库端口只发布到本机。用户名使用镜像默认值 `postgres`，命令中的密码为此练习库专用的示例值。

```bash
docker run -d --pull=never --name ai-professor-i01-pg \
  -p 127.0.0.1:55432:5432 \
  -e POSTGRES_PASSWORD=i01-local-only \
  -e POSTGRES_DB=ai_professor_probe \
  postgres:17
```

容器启动后执行：

```bash
docker exec ai-professor-i01-pg psql -U postgres -d ai_professor_probe -Atc 'SHOW server_version;'
```

验收输出为 PostgreSQL 17 的服务端版本，或保留首个报错。参考 [PostgreSQL 17 官方镜像](https://hub.docker.com/_/postgres)、[Docker 端口发布](https://docs.docker.com/engine/network/port-publishing/) 和 [PostgreSQL 17 psql](https://www.postgresql.org/docs/17/app-psql.html)（2026-11-25 查阅）。

## 2026-11-25 23:01（北京时间）容器内 SQL 验证

学习者回传：

```text
docker exec ai-professor-i01-pg psql -U postgres -d ai_professor_probe -Atc 'SHOW server_version;'

17.12 (Debian 17.12-1.pgdg13+1)
```

容器内 SQL 验证通过，服务端为 17.12。镜像摘要待补。

## 主机 Python 到数据库的连接探针

AI 准备 [check_db.py](../../spikes/entry_probe/check_db.py)，从 Mac 通过 `127.0.0.1:55432` 执行同一条只读 SQL。学习者运行结果待记录。脚本使用 Python 3.12、SQLAlchemy 2.0 系列与 Psycopg 3 系列，具体依赖版本在运行后记录。

```bash
I01_DB_PASSWORD=i01-local-only uv run spikes/entry_probe/check_db.py
```

从项目根执行。参考 [uv 脚本依赖](https://docs.astral.sh/uv/guides/scripts/#declaring-script-dependencies)、[SQLAlchemy 2.0 连接示例](https://docs.sqlalchemy.org/en/20/tutorial/dbapi_transactions.html) 和 [Psycopg 3 方言](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html#module-sqlalchemy.dialects.postgresql.psycopg)（2026-11-25 查阅）。

## 2026-11-25 23:05（北京时间）主机连接验证

学习者回传：

```text
cd '/Users/paipai/Documents/PARA/01_Projects/AI_Professor/项目/ai-agent-task-platform'

I01_DB_PASSWORD=i01-local-only uv run spikes/entry_probe/check_db.py

Installed **4 packages** in 11ms

PostgreSQL 17.12 (Debian 17.12-1.pgdg13+1)
```

主机到练习库的连接、认证与只读查询均成功。AI 准备 [FastAPI 写入示例](../../spikes/entry_probe/app.py)。写入示例使用独立的探针表和 SQLAlchemy 2.0 参数化执行方式，待接入学习者的查询和测试。参考 [FastAPI TestClient 示例](https://fastapi.tiangolo.com/tutorial/testing/#using-testclient) 与 [PostgreSQL 17 查询教程](https://www.postgresql.org/docs/17/tutorial-select.html)（2026-11-25 查阅）。
