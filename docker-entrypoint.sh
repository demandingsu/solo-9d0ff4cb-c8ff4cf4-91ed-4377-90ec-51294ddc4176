#!/bin/sh
# 容器启动入口：先在单进程中完成建表/示例数据初始化，再起 gunicorn，
# 避免多 worker 并发初始化 SQLite。
set -e

export KNIT_DB="${KNIT_DB:-/data/knitting.db}"
python -m app.initdb

exec gunicorn --bind 0.0.0.0:8000 --workers 2 --timeout 60 "wsgi:app"
