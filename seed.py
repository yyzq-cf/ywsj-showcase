#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量填充真实项目数据到 ywsj-showcase"""
import json, urllib.request, urllib.parse

B = 'http://localhost:5299'
COOKIE = '/tmp/sc_showcase.txt'
username, password = 'newadmin', 'CHANGE_ME'

# 登录
import http.cookiejar
cj = http.cookiejar.MozillaCookieJar(COOKIE)
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
data = urllib.parse.urlencode({'username': username, 'password': password}).encode()
req = urllib.request.Request(B + '/login', data=data)
opener.open(req)

def api(method, path, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(B + path, data=body, method=method)
    req.add_header('Content-Type', 'application/json')
    try:
        resp = opener.open(req)
        return json.load(resp)
    except Exception as e:
        # 读body
        try:
            return json.load(e.read())
        except:
            return {'error': str(e)}

projects = [
    {'title': 'ywsj-nginx-manager', 'description': 'Nginx WebUI 管理面板 — 可视化反向代理、SSL证书、多站点与负载均衡管理，支持19家DNS提供商签发证书', 'category': 'self-hosted', 'tutorial_url': '', 'youtube_url': 'https://youtube.com/@SunnyAfter', 'bilibili_url': '', 'icon': '🐳', 'color': '#0ea5e9', 'featured': 1, 'sort_order': 1},
    {'title': 'ywsj-audio-to-subtitle', 'description': '免费音频/视频转字幕工具，支持必剪 + Groq + OpenAI 多引擎，自动智能断句分配时间码', 'category': 'ai-tools', 'tutorial_url': '', 'youtube_url': 'https://youtube.com/@SunnyAfter', 'bilibili_url': '', 'icon': '🎙️', 'color': '#f59e0b', 'featured': 1, 'sort_order': 2},
    {'title': 'stream-live', 'description': 'RTMP 推流直播平台，基于 nginx-rtmp，支持直播录制与回放', 'category': 'video', 'tutorial_url': '', 'youtube_url': 'https://youtube.com/@SunnyAfter', 'bilibili_url': '', 'icon': '📺', 'color': '#ef4444', 'featured': 0, 'sort_order': 3},
    {'title': 'mirror-relay', 'description': 'Self-hosted Docker registry 中继缓存，加速 ghcr/gcr 镜像拉取','category': 'self-hosted','tutorial_url': '', 'youtube_url': 'https://youtube.com/@SunnyAfter','bilibili_url': '', 'icon': '📦', 'color': '#22c55e', 'featured': 0, 'sort_order': 4},
    {'title': 'ywsj-tts-studio', 'description': '字幕转语音工具（edge-tts + Flask + Docker），支持多音轨','category': 'ai-tools','tutorial_url':'', 'youtube_url':'https://youtube.com/@SunnyAfter','bilibili_url':'','icon':'🎙️','color':'#a855f7','featured':0,'sort_order':5},
    {'title': 'video-downloader', 'description': '视频下载 Web UI，基于 yt-dlp，支持抖音等平台高清解析','category':'dev-tools','tutorial_url':'','youtube_url':'https://youtube.com/@SunnyAfter','bilibili_url':'','icon':'🎬','color':'#06b6d4','featured':0,'sort_order':6},
    {'title': 'tg-group-guard', 'description': 'Telegram 群组管理机器人，入群验证 + 垃圾信息智能拦截','category':'dev-tools','tutorial_url':'','youtube_url':'https://youtube.com/@SunnyAfter','bilibili_url':'','icon':'🤖','color':'#3b82f6','featured':0,'sort_order':7},
    {'title': 'ywsj-kms', 'description': '轻量级 KMS 激活服务 + Web 监控面板（vlmcsd + Flask + Docker）','category':'self-hosted','tutorial_url':'','youtube_url':'https://youtube.com/@SunnyAfter','bilibili_url':'','icon':'🗝️','color':'#eab308','featured':0,'sort_order':8},
]

added = 0
for p in projects:
    r = api('POST', '/api/projects', p)
    if 'id' in r:
        added += 1
        print(f"  ✅ {p['title']} [id={r['id']}]")
    else:
        print(f"  ❌ {p['title']}: {r}")

print(f"\n共添加 {added} 个项目")
print("当前项目列表:", [p['title'] for p in api('GET', '/api/projects')])