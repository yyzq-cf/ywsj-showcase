#!/bin/sh
# 降权运行：root时修复/data权限再切换appuser
if [ "$(id -u)" = '0' ]; then
    chown -R appuser:appgroup /data
    exec gosu appuser "$@"
fi
exec "$@"