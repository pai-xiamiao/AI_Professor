# I01 Python 预检

收到时间为 2026-11-25 22:41（北京时间）。

## 学习者回传的终端输出

```text
paipai@LxddeMacBook-Pro \~ % uv python find 3.12

/Users/paipai/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12'
```

## 结果

`uv` 返回了 Python 3.12 解释器路径。回传文本末尾的引号按原样保存，具体补丁版本待运行确认。下一步通过 [Docker 镜像检查命令](https://docs.docker.com/reference/cli/docker/image/inspect/)（2026-11-25 查阅）检查本地 PostgreSQL 17 镜像。
