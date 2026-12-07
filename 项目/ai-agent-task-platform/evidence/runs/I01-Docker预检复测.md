# I01 Docker 预检复测

收到时间为 2026-11-25 22:36（北京时间）。

## 学习者回传的终端输出

```text
docker info --format '{{.ServerVersion}}'

29.7.2
```

## 结果

Docker CLI 已能连接引擎，服务端报告版本为 `29.7.2`。入口验证继续检查 Python 3.12，随后检查 PostgreSQL 镜像。Python 检查使用 [uv 官方命令参考](https://docs.astral.sh/uv/reference/cli/#uv-python-find)（2026-11-25 查阅，所用 uv 版本待登记）。
