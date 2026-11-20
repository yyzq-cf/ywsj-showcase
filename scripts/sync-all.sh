#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全量同步所有文件到容器并验证 i18n"""
import subprocess
import sys

def run(cmd, shell=True):
    r = subprocess.run(cmd, shell=shell, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"❌ {cmd}\n{r.stderr[:500]}")
        sys.exit(1)
    return r.stdout

# 1. 本地语法检查
run("cd /root/ywsj-showcase && python3 -m py_compile app.py i18n/translations.py")
print("✅ 本地语法 OK")

# 2. 重新生成前端 i18n.js
run("python3 /root/ywsj-showcase/scripts/sync-i18n-js.py")
print("✅ 前端 i18n.js 已同步");

# 3. 检查本地模板导航都是 t() 形式
for f in ['index.html', 'vps.html', 'social.html', 'contact.html']:
    out = run(f"grep -c 't(\"' /root/ywsj-showcase/templates/{f}")
    print(f"✅ {f}: {out.strip()} 处 i18n")

# 4. 同步所有模板 + i18n 到容器
files = {
    '/root/ywsj-showcase/app.py': '/app/app.py',
    '/root/ywsj-showcase/i18n/translations.py': '/app/i18n/translations.py',
    '/root/ywsj-showcase/static/js/i18n.js': '/app/static/js/i18n.js',
    '/root/ywsj-showcase/static/js/brand-icons.js': '/app/static/js/brand-icons.js',
    '/root/ywsj-showcase/static/css/style.css': '/app/static/css/style.css',
    '/root/ywsj-showcase/templates/index.html': '/app/templates/index.html',
    '/root/ywsj-showcase/templates/vps.html': '/app/templates/vps.html',
    '/root/ywsj-showcase/templates/social.html': '/app/templates/social.html',
    '/root/ywsj-showcase/templates/contact.html': '/app/templates/contact.html',
    '/root/ywsj-showcase/templates/admin.html': '/app/templates/admin.html',
    '/root/ywsj-showcase/templates/base.html': '/app/templates/base.html',
}
for src, dst in files.items():
    run(f"docker cp {src} showcase-test:{dst}")
print("✅ 全部文件已同步到容器")

# 5. 权限 + 重启
run("docker exec -u root showcase-test chown -R appuser:appgroup /app")
run("docker exec -u root showcase-test chmod -R 644 /app/app.py /app/templates /app/static /app/i18n 2>/dev/null || true")
run("docker restart showcase-test")
print("✅ 容器已重启")

run("sleep 4 && curl -s http://localhost:5299/health")
print("✅ 健康检查通过")