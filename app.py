#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ywsj-showcase — 个人主页 / 作品展示墙
个人主页系统：磁贴卡片墙展示作品，内置 VPS 推荐 / 社交媒体 / 联系 / 关于我 / TVBox 五个独立页面，带完整后台管理。
"""
import os
import io
import base64
import json
import ssl
import urllib.request
import urllib.error
import sqlite3
import time
import uuid
import random
import string
from functools import wraps
from datetime import datetime

import pyotp
import qrcode
from PIL import Image
from PIL import ImageOps

from flask import (Flask, g, request, session, redirect, url_for, render_template,
                   jsonify, send_from_directory, Response)
from werkzeug.security import generate_password_hash, check_password_hash

from i18n import init_i18n, t

# ── 基础配置 ──────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get('DATA_DIR', os.path.join(BASE_DIR, 'data'))
DB_PATH = os.path.join(DATA_DIR, 'showcase.db')
COVERS_DIR = os.path.join(DATA_DIR, 'covers')
AVATAR_DIR = os.path.join(DATA_DIR, 'avatars')
QR_DIR = os.path.join(DATA_DIR, 'qr')
ALLOWED_COVER_EXT = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.avif'}
MAX_COVER_SIZE = 10 * 1024 * 1024  # 10MB

# 密码：优先环境变量，否则自动生成(但在 /setup 后通过 SECRET_FILE 持久化)
SECRET_FILE = os.path.join(DATA_DIR, 'secret_key')
app = Flask(__name__)
if os.path.exists(SECRET_FILE):
    with open(SECRET_FILE, 'r') as f:
        app.secret_key = f.read().strip()
else:
    app.secret_key = os.environ.get('SECRET_KEY', ''.join(
        random.SystemRandom().choices(string.ascii_letters + string.digits, k=64)))
    # 尝试持久化 secret_key，保证会话在重启后仍有效
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(SECRET_FILE, 'w') as f:
            f.write(app.secret_key)
    except Exception:
        pass
app.config['SESSION_PERMANENT'] = True
app.permanent_session_lifetime = 7 * 24 * 3600  # 7天

# 防暴力破解
LOGIN_MAX_FAILS = 5
LOGIN_LOCK_SECONDS = 15 * 60
_login_fails = {}  # ip -> {'count': n, 'lock_until': ts}

# TOTP 2FA
_2FA_EXPIRE = 3 * 60  # 密码→TOTP 两阶段完成的时限(180s)
_2FA_MAX_ATTEMPTS = 5
TOTP_ISSUER = 'ywsj-showcase'

# 找回密码
RESET_EXPIRE = 15 * 60  # 重置链接有效期(15分钟)

init_i18n(app)

APP_VERSION = os.environ.get('APP_VERSION', 'dev')


# ── 数据库 ────────────────────────────────────────────────────────────
def get_db():
    if 'db' not in g:
        os.makedirs(DATA_DIR, exist_ok=True)
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db


def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


app.teardown_appcontext(close_db)


# ── 静态资源缓存 + gzip 压缩 ────────────────────────────────────────
STATIC_CACHE_EXTS = {'.css', '.js', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.ico'}


@app.after_request
def add_cache_and_gzip(resp):
    """静态资源加长缓存 + gzip压缩 (响应体>512B 且 Accept-Encoding 支持)"""
    path = request.path
    # 静态文件 & 上传封面: 缓存 7 天 (带 ETag 协商)
    ext = os.path.splitext(path)[1].lower()
    if ext in STATIC_CACHE_EXTS:
        resp.headers['Cache-Control'] = 'public, max-age=604800'
    # gzip 压缩 (html/json/js/css, 仅文本)
    if resp.status_code == 200:
        ctype = resp.mimetype or ''
        if any(t in ctype for t in ('text/', 'application/json', 'application/javascript')):
            try:
                resp.direct_passthrough = False
                data = resp.get_data()
                if len(data) > 512 and 'gzip' in (request.headers.get('Accept-Encoding') or ''):
                    import gzip
                    gz = gzip.compress(data, compresslevel=6)
                    if len(gz) < len(data):
                        resp.set_data(gz)
                        resp.headers['Content-Encoding'] = 'gzip'
                        resp.headers['Vary'] = 'Accept-Encoding'
                        resp.headers['Content-Length'] = str(len(gz))
            except Exception:
                pass
    return resp


def init_db():
    db = get_db()
    db.executescript('''
    CREATE TABLE IF NOT EXISTS projects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT DEFAULT '',
        category TEXT DEFAULT 'other',
        tutorial_url TEXT DEFAULT '',
        tutorial2_url TEXT DEFAULT '',
        github_url TEXT DEFAULT '',
        youtube_url TEXT DEFAULT '',
        bilibili_url TEXT DEFAULT '',
        icon TEXT DEFAULT '📦',
        color TEXT DEFAULT '#6366f1',
        featured INTEGER DEFAULT 0,
        sort_order INTEGER DEFAULT 0,
        cover_url TEXT DEFAULT '',
        cover_rotate INTEGER DEFAULT 0,
        cover_auto INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime')),
        updated_at TEXT DEFAULT (datetime('now','localtime'))
    );
    ''')
    # 兼容旧库: 为 projects 表补充 github_url 列
    try:
        pcols = [r[1] for r in db.execute('PRAGMA table_info(projects)').fetchall()]
        if 'github_url' not in pcols:
            db.execute("ALTER TABLE projects ADD COLUMN github_url TEXT DEFAULT ''")
        if 'tutorial2_url' not in pcols:
            db.execute("ALTER TABLE projects ADD COLUMN tutorial2_url TEXT DEFAULT ''")
        if 'cover_url' not in pcols:
            db.execute("ALTER TABLE projects ADD COLUMN cover_url TEXT DEFAULT ''")
        if 'cover_rotate' not in pcols:
            db.execute("ALTER TABLE projects ADD COLUMN cover_rotate INTEGER DEFAULT 0")
        if 'cover_auto' not in pcols:
            db.execute("ALTER TABLE projects ADD COLUMN cover_auto INTEGER DEFAULT 0")
        # users 表 totp_secret / email 列
        ucols = [r[1] for r in db.execute('PRAGMA table_info(users)').fetchall()]
        if 'totp_secret' not in ucols:
            db.execute("ALTER TABLE users ADD COLUMN totp_secret TEXT DEFAULT ''")
        if 'email' not in ucols:
            db.execute("ALTER TABLE users ADD COLUMN email TEXT DEFAULT ''")
        if 'reset_token' not in ucols:
            db.execute("ALTER TABLE users ADD COLUMN reset_token TEXT DEFAULT ''")
        if 'reset_token_expire' not in ucols:
            db.execute("ALTER TABLE users ADD COLUMN reset_token_expire TEXT DEFAULT ''")
        # vps_plans 表 group_name 列 (莱卡云多线路分组)
        plcols = [r[1] for r in db.execute('PRAGMA table_info(vps_plans)').fetchall()]
        if 'group_name' not in plcols:
            db.execute("ALTER TABLE vps_plans ADD COLUMN group_name TEXT DEFAULT ''")
        # contact_items 表 qr_url 列 (联系方式二维码)
        ccols = [r[1] for r in db.execute('PRAGMA table_info(contact_items)').fetchall()]
        if 'qr_url' not in ccols:
            db.execute("ALTER TABLE contact_items ADD COLUMN qr_url TEXT DEFAULT ''")
        # platform_items 表 icon 列
        pcols = [r[1] for r in db.execute('PRAGMA table_info(platform_items)').fetchall()]
        if 'icon' not in pcols:
            db.execute("ALTER TABLE platform_items ADD COLUMN icon TEXT DEFAULT ''")
    except Exception:
        pass
    db.executescript('''
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        email TEXT DEFAULT '',
        totp_secret TEXT DEFAULT '',
        reset_token TEXT DEFAULT '',
        reset_token_expire TEXT DEFAULT '',
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        icon TEXT DEFAULT '📁'
    );
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS vps_providers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        icon TEXT DEFAULT '🖥️',
        color TEXT DEFAULT '#6366f1',
        tag TEXT DEFAULT '',
        description TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS vps_plans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider_id INTEGER NOT NULL,
        name TEXT DEFAULT '',
        group_name TEXT DEFAULT '',
        cpu TEXT DEFAULT '',
        ram TEXT DEFAULT '',
        disk TEXT DEFAULT '',
        bandwidth TEXT DEFAULT '',
        traffic TEXT DEFAULT '',
        price TEXT DEFAULT '',
        features TEXT DEFAULT '',
        buy_url TEXT DEFAULT '',
        featured INTEGER DEFAULT 0,
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime')),
        FOREIGN KEY (provider_id) REFERENCES vps_providers(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS social_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        url TEXT DEFAULT '',
        icon TEXT DEFAULT '',
        color TEXT DEFAULT '#6366f1',
        description TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS contact_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        value TEXT DEFAULT '',
        icon TEXT DEFAULT '',
        color TEXT DEFAULT '#6366f1',
        href TEXT DEFAULT '',
        qr_url TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS coop_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        icon TEXT DEFAULT '',
        title TEXT DEFAULT '',
        description TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS platform_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        label TEXT DEFAULT '',
        url TEXT DEFAULT '',
        icon TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS about_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        label TEXT DEFAULT '',
        text TEXT DEFAULT '',
        icon TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS about_skills (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS tvbox_sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        url TEXT DEFAULT '',
        category TEXT DEFAULT '',
        enabled INTEGER DEFAULT 1,
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS tvbox_status (
        url TEXT PRIMARY KEY,
        ok INTEGER DEFAULT 0,
        http_code INTEGER DEFAULT 0,
        ms INTEGER DEFAULT 0,
        checked_at TEXT DEFAULT ''
    );
    ''')
    db.commit()
    # 确保上传目录存在
    try:
        os.makedirs(COVERS_DIR, exist_ok=True)
        os.makedirs(AVATAR_DIR, exist_ok=True)
        os.makedirs(QR_DIR, exist_ok=True)
    except Exception:
        pass
    # ── 建表后的补列迁移 (contact_items.qr_url 等) ──
    # 注意: qr_url 的 ALTER 不能放在建表前(表还不存在会抛异常被吞)
    try:
        mcols = [r[1] for r in db.execute('PRAGMA table_info(contact_items)').fetchall()]
        if 'qr_url' not in mcols:
            db.execute("ALTER TABLE contact_items ADD COLUMN qr_url TEXT DEFAULT ''")
        db.commit()
    except Exception:
        pass


def get_setting(key, default=''):
    db = get_db()
    row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    return row['value'] if row else default


def set_setting(key, value):
    db = get_db()
    db.execute('INSERT INTO settings (key, value) VALUES (?, ?) '
               'ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, value))
    db.commit()


def is_auth_enabled():
    db = get_db()
    cur = db.execute('SELECT COUNT(*) AS c FROM users')
    return cur.fetchone()['c'] > 0


def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not is_auth_enabled():
            return redirect(url_for('setup'))
        if not session.get('logged_in'):
            if request.path.startswith('/api/'):
                return jsonify({'error': 'unauthorized'}), 401
            return redirect(url_for('login', next=request.path))
        return f(*args, **kwargs)
    return wrapper


def is_locked(ip):
    info = _login_fails.get(ip)
    if info and info['lock_until'] > time.time():
        return info['lock_until'] - time.time()
    return 0


def record_fail(ip):
    now = time.time()
    info = _login_fails.get(ip, {'count': 0, 'lock_until': 0})
    if info['lock_until'] > now:
        return
    info['count'] += 1
    if info['count'] >= LOGIN_MAX_FAILS:
        info['lock_until'] = now + LOGIN_LOCK_SECONDS
        info['count'] = 0
    _login_fails[ip] = info


def clear_fails(ip):
    _login_fails.pop(ip, None)


# ── 页面路由 ──────────────────────────────────────────────────────────
@app.context_processor
def inject_globals():
    return {
        'APP_VERSION': APP_VERSION,
        'site_title': get_setting('hero_title', default=''),
        'site_subtitle': get_setting('hero_subtitle', default=''),
        'navbar_icon': get_setting('navbar_icon', default=''),
        'navbar_title': get_setting('navbar_title', default=''),
        'custom_head': get_setting('custom_head', default=''),
        'custom_body': get_setting('custom_body', default=''),
        'vps_title': get_setting('vps_title', default=''),
        'vps_subtitle': get_setting('vps_subtitle', default=''),
        'vps_notice': get_setting('vps_notice', default=''),
        'social_title': get_setting('social_title', default=''),
        'social_subtitle': get_setting('social_subtitle', default=''),
        'social_notice': get_setting('social_notice', default=''),
        'icp_beian': get_setting('icp_beian', default=''),
        'gongan_beian': get_setting('gongan_beian', default=''),
        'avatar_url': get_setting('avatar_url', default=''),
        'tvbox_title': get_setting('tvbox_title', default=''),
        'tvbox_subtitle': get_setting('tvbox_subtitle', default=''),
        'tvbox_notice': get_setting('tvbox_notice', default=''),
        'nav_order': get_setting('nav_order', default=''),
        'announcement': get_setting('announcement', default=''),
        'announcement_enabled': get_setting('announcement_enabled', default='') == '1',
        'logged_in': session.get('logged_in', False),
        'auth_enabled': is_auth_enabled(),
    }


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/vps')
def vps_page():
    return render_template('vps.html')


@app.route('/social')
def social_page():
    return render_template('social.html')


@app.route('/contact')
def contact_page():
    return render_template('contact.html')


@app.route('/about')
def about_page():
    return render_template('about.html')


@app.route('/tvbox')
def tvbox_page():
    return render_template('tvbox.html')


@app.route('/admin')
@require_auth
def admin():
    return render_template('admin.html')


@app.route('/setup', methods=['GET', 'POST'])
def setup():
    if is_auth_enabled():
        return redirect(url_for('login'))
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        confirm = request.form.get('confirm') or ''
        if len(username) < 2 or len(password) < 6:
            return render_template('setup.html', error_key='setup.weak', username=username)
        if password != confirm:
            return render_template('setup.html', error_key='setup.mismatch', username=username)
        db = get_db()
        db.execute('INSERT INTO users (username, password_hash) VALUES (?, ?)',
                   (username, generate_password_hash(password)))
        db.commit()
        session.permanent = True
        session['logged_in'] = True
        session['username'] = username
        # 初始化5个默认分类
        for name, icon in [('video', '🎬'), ('self-hosted', '🖥️'), ('ai-tools', '🤖'),
                           ('dev-tools', '🛠️'), ('other', '📦')]:
            db.execute('INSERT OR IGNORE INTO categories (name, icon) VALUES (?, ?)', (name, icon))
        db.commit()
        return redirect(url_for('admin'))
    return render_template('setup.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if not is_auth_enabled():
        return redirect(url_for('setup'))
    # ── TOTP 第二阶段: 验证 6 位验证码 ──
    if request.method == 'POST':
        # 若是 2FA 阶段 (有 pending_token)
        if request.form.get('pending_token'):
            pending = session.pop('_2fa_pending', None)
            token = request.form.get('pending_token')
            if not pending or pending.get('token') != token:
                session.clear()
                return render_template('login.html', error_key='login.expired', twofa_stage=False)
            if time.time() > pending.get('expire', 0):
                session.clear()
                return render_template('login.html', error_key='login.expired', twofa_stage=False)
            code = (request.form.get('code') or '').strip()
            user = get_db().execute('SELECT * FROM users WHERE id=?',
                                    (pending.get('user_id'),)).fetchone()
            if not user or not user['totp_secret']:
                session.clear()
                return render_template('login.html', error_key='login.error', twofa_stage=False)
            totp = pyotp.TOTP(user['totp_secret'])
            if totp.verify(code, valid_window=1):
                clear_fails(request.remote_addr or 'unknown')
                session.permanent = True
                session['logged_in'] = True
                session['username'] = user['username']
                session['user_id'] = user['id']
                nxt = request.form.get('next') or request.args.get('next') or url_for('admin')
                return redirect(nxt)
            # 验证码错误 -> 保留 2FA 阶段重试
            pending['attempts'] += 1
            if pending['attempts'] >= _2FA_MAX_ATTEMPTS:
                session.clear()
                return render_template('login.html', error_key='login.locked', twofa_stage=False)
            session['_2fa_pending'] = pending
            return render_template('login.html', error_key='login.totp_error',
                                   pending_token=token, twofa_stage=True)

        # ── 第一阶段: 用户名 + 密码 ──
        ip = request.remote_addr or 'unknown'
        wait = is_locked(ip)
        if wait:
            return render_template('login.html', error_key='login.locked', wait=int(wait // 60) + 1, twofa_stage=False)
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        db = get_db()
        user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        if not user or not check_password_hash(user['password_hash'], password):
            record_fail(ip)
            return render_template('login.html', error_key='login.error', username=username, twofa_stage=False)
        clear_fails(ip)
        # 若用户已启用 TOTP -> 进入 2FA 阶段
        if user['totp_secret']:
            token = os.urandom(16).hex()
            session['_2fa_pending'] = {
                'token': token,
                'user_id': user['id'],
                'expire': time.time() + _2FA_EXPIRE,
                'attempts': 0,
            }
            return render_template('login.html', error_key='', username=username,
                                   pending_token=token, twofa_stage=True)
        # 未启用 TOTP -> 直接登录
        session.permanent = True
        session['logged_in'] = True
        session['username'] = user['username']
        session['user_id'] = user['id']
        nxt = request.form.get('next') or request.args.get('next') or url_for('admin')
        return redirect(nxt)
    return render_template('login.html', twofa_stage=False)


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))


# ── 找回密码 / 重置密码 ─────────────────────────────────────────────
def _smtp_config():
    """读取 SMTP 配置，返回 dict。缺失则返回 None。"""
    host = get_setting('smtp_host', '').strip()
    user = get_setting('smtp_user', '').strip()
    pwd = get_setting('smtp_pass', '').strip()
    if not (host and user and pwd):
        return None
    try:
        port = int(get_setting('smtp_port', '465') or '465')
    except ValueError:
        port = 465
    return {'host': host, 'port': port, 'user': user, 'pwd': pwd}


def send_reset_email(to_email, reset_url):
    """发送重置密码邮件。返回 (ok: bool, err: str)。"""
    import smtplib
    from email.mime.text import MIMEText
    from email.header import Header
    cfg = _smtp_config()
    if not cfg:
        return False, 'not_configured'
    site = get_setting('hero_title', '') or get_setting('navbar_title', '') or 'Showcase'
    body = (f'您在 {site} 请求了重置密码。\n\n'
            f'请在 15 分钟内点击以下链接设置新密码：\n\n{reset_url}\n\n'
            f'如果不是您本人操作，请忽略此邮件。')
    msg = MIMEText(body, 'plain', 'utf-8')
    msg['Subject'] = Header(f'[{site}] 重置密码', 'utf-8')
    msg['From'] = cfg['user']
    msg['To'] = to_email
    try:
        if cfg['port'] == 465:
            server = smtplib.SMTP_SSL(cfg['host'], cfg['port'], timeout=20)
        else:
            server = smtplib.SMTP(cfg['host'], cfg['port'], timeout=20)
            server.starttls()
        server.login(cfg['user'], cfg['pwd'])
        server.sendmail(cfg['user'], [to_email], msg.as_string())
        try:
            server.quit()
        except Exception:
            pass
        return True, ''
    except Exception as e:
        return False, str(e)


@app.route('/forgot', methods=['GET'])
def forgot():
    if not is_auth_enabled():
        return redirect(url_for('setup'))
    return render_template('forgot.html')


@app.route('/api/forgot', methods=['POST'])
def api_forgot():
    data = request.get_json(silent=True) or request.form
    email = (data.get('email') or '').strip()
    if email.count('@') != 1 or '.' not in email.split('@')[-1]:
        return jsonify({'error': 'email_invalid'}), 400
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
    # 无论是否匹配都返回 ok，避免泄露邮箱是否注册（防枚举）
    if user:
        token = os.urandom(32).hex()
        db.execute('UPDATE users SET reset_token=?, reset_token_expire=? WHERE id=?',
                   (token, str(time.time() + RESET_EXPIRE), user['id']))
        db.commit()
        reset_url = request.host_url.rstrip('/') + url_for('reset_password', token=token)
        ok, err = send_reset_email(email, reset_url)
        if not ok:
            return jsonify({'error': 'send_failed', 'detail': err if app.debug else ''}), 500
    return jsonify({'ok': True})


@app.route('/reset/<token>', methods=['GET'])
def reset_password(token):
    if not is_auth_enabled():
        return redirect(url_for('setup'))
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE reset_token=?', (token,)).fetchone()
    valid = False
    if user and user['reset_token_expire']:
        try:
            valid = time.time() < float(user['reset_token_expire'])
        except ValueError:
            valid = False
    if not valid:
        return render_template('reset.html', invalid=True)
    return render_template('reset.html', invalid=False, token=token)


@app.route('/api/reset', methods=['POST'])
def api_reset():
    data = request.get_json(silent=True) or request.form
    token = (data.get('token') or '').strip()
    password = data.get('password') or ''
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE reset_token=?', (token,)).fetchone()
    if not user or not user['reset_token_expire']:
        return jsonify({'error': 'invalid'}), 400
    try:
        expired = time.time() >= float(user['reset_token_expire'])
    except ValueError:
        expired = True
    if expired:
        return jsonify({'error': 'expired'}), 400
    if len(password) < 6:
        return jsonify({'error': 'weak'}), 400
    db.execute("UPDATE users SET password_hash=?, reset_token='', reset_token_expire='' WHERE id=?",
               (generate_password_hash(password), user['id']))
    db.commit()
    session.clear()
    return jsonify({'ok': True})


# ── SMTP 配置 API（后台管理）──────────────────────────────────────────
@app.route('/api/smtp', methods=['GET'])
@require_auth
def api_smtp_get():
    host = get_setting('smtp_host', '')
    user = get_setting('smtp_user', '')
    configured = bool(host and user and get_setting('smtp_pass', ''))
    status = get_setting('smtp_status', '')  # 'ok' / 'failed' / ''
    if not configured:
        status = 'unconfigured'
    elif not status:
        status = 'configured'
    return jsonify({
        'host': host,
        'port': get_setting('smtp_port', '465'),
        'user': user,
        'configured': configured,
        'status': status,
        'last_test_at': get_setting('smtp_last_test', ''),
        'last_error': get_setting('smtp_last_error', ''),
    })


@app.route('/api/smtp', methods=['POST'])
@require_auth
def api_smtp_save():
    data = request.get_json(silent=True) or request.form
    for key in ('smtp_host', 'smtp_port', 'smtp_user'):
        if key in data:
            set_setting(key, (data.get(key) or '').strip())
    pwd = (data.get('smtp_pass') or '').strip()
    if pwd:  # 留空不修改已有授权码
        set_setting('smtp_pass', pwd)
    # 配置变更后重置验证状态，需重新测试
    set_setting('smtp_status', '')
    set_setting('smtp_last_test', '')
    set_setting('smtp_last_error', '')
    return jsonify({'ok': True, 'configured': bool(get_setting('smtp_pass', ''))})


@app.route('/api/smtp/test', methods=['POST'])
@require_auth
def api_smtp_test():
    """用表单里的配置（密码留空则用已保存的）实际发一封测试邮件，验证 SMTP 是否正常。"""
    import smtplib
    from email.mime.text import MIMEText
    from email.header import Header
    data = request.get_json(silent=True) or request.form
    host = (data.get('smtp_host') or '').strip()
    try:
        port = int((data.get('smtp_port') or '465') or '465')
    except ValueError:
        port = 465
    user = (data.get('smtp_user') or '').strip()
    pwd = (data.get('smtp_pass') or '').strip()
    if not pwd:  # 密码留空 → 用已保存的授权码
        pwd = get_setting('smtp_pass', '').strip()
    to = (data.get('smtp_to') or user).strip()
    if not (host and user and pwd):
        return jsonify({'error': 'not_configured'}), 400
    msg = MIMEText('这是一封测试邮件，说明 SMTP 配置正确、发信正常。', 'plain', 'utf-8')
    msg['Subject'] = Header('SMTP 测试邮件', 'utf-8')
    msg['From'] = user
    msg['To'] = to
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=20)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
            server.starttls()
        server.login(user, pwd)
        server.sendmail(user, [to], msg.as_string())
        try:
            server.quit()
        except Exception:
            pass
        set_setting('smtp_status', 'ok')
        set_setting('smtp_last_test', time.strftime('%Y-%m-%d %H:%M:%S'))
        set_setting('smtp_last_error', '')
        return jsonify({'ok': True, 'to': to})
    except Exception as e:
        set_setting('smtp_status', 'failed')
        set_setting('smtp_last_test', time.strftime('%Y-%m-%d %H:%M:%S'))
        set_setting('smtp_last_error', str(e)[:200])
        return jsonify({'error': 'send_failed', 'detail': str(e)[:200]}), 500


# ── 公开 API：作品数据 ────────────────────────────────────────────────
@app.route('/api/projects')
def api_projects():
    db = get_db()
    q = (request.args.get('q') or '').strip()
    cat = (request.args.get('category') or '').strip()
    sql = 'SELECT * FROM projects WHERE 1=1'
    params = []
    if q:
        sql += ' AND (title LIKE ? OR description LIKE ? OR category LIKE ?)'
        like = f'%{q}%'
        params += [like, like, like]
    if cat and cat != 'all':
        sql += ' AND category = ?'
        params.append(cat)
    sql += ' ORDER BY featured DESC, sort_order ASC, id DESC'
    rows = db.execute(sql, params).fetchall()
    projects = [dict(r) for r in rows]
    return jsonify(projects)


@app.route('/api/categories')
def api_categories():
    db = get_db()
    cats = db.execute('SELECT * FROM categories ORDER BY id').fetchall()
    counts = db.execute('SELECT category, COUNT(*) AS c FROM projects GROUP BY category').fetchall()
    count_map = {r['category']: r['c'] for r in counts}
    result = []
    for c in cats:
        result.append({
            'name': c['name'],
            'icon': c['icon'],
            'count': count_map.get(c['name'], 0),
            'label': t('category.' + c['name'], default=c['name'])
        })
    return jsonify(result)


# ── VPS 公开 API ─────────────────────────────────────────────────────
@app.route('/api/vps')
def api_vps():
    """返回所有 VPS 厂商及其套餐配置（公开）"""
    db = get_db()
    providers = db.execute(
        'SELECT * FROM vps_providers ORDER BY sort_order ASC, id ASC').fetchall()
    plans = db.execute(
        'SELECT * FROM vps_plans ORDER BY sort_order ASC, id ASC').fetchall()
    plan_map = {}
    for pl in plans:
        plan_map.setdefault(pl['provider_id'], []).append(dict(pl))
    result = []
    for p in providers:
        d = dict(p)
        d['plans'] = plan_map.get(p['id'], [])
        result.append(d)
    return jsonify(result)


# ── TVBox 接口页 API ──────────────────────────────────────────────────
_TVBOX_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
_TVBOX_SSL_CTX = ssl.create_default_context()
_TVBOX_SSL_CTX.check_hostname = False
_TVBOX_SSL_CTX.verify_mode = ssl.CERT_NONE


def _tvbox_safe_url(url):
    """SSRF 防护: 仅 http/https + 禁内网"""
    import urllib.parse
    try:
        p = urllib.parse.urlsplit(url.strip())
    except Exception:
        return False
    if p.scheme not in ('http', 'https'):
        return False
    host = (p.hostname or '').lower()
    if not host:
        return False
    if host in ('localhost',) or host.endswith('.local') or host.endswith('.internal'):
        return False
    if host.startswith('127.') or host.startswith('0.') or host.startswith('10.'):
        return False
    if host.startswith('192.168.') or host.startswith('169.254.'):
        return False
    parts = host.split('.')
    if len(parts) == 4 and parts[0] == '172':
        try:
            if 16 <= int(parts[1]) <= 31:
                return False
        except ValueError:
            pass
    return True


@app.route('/api/tvbox')
def api_tvbox():
    """TVBox 接口列表 (公开, 只含启用项)"""
    db = get_db()
    rows = db.execute(
        'SELECT id, name, url, category, sort_order FROM tvbox_sources '
        'WHERE enabled=1 ORDER BY sort_order ASC, id ASC').fetchall()
    st = {r['url']: dict(r) for r in db.execute('SELECT * FROM tvbox_status').fetchall()}
    out = []
    for r in rows:
        d = dict(r)
        s = st.get(r['url'])
        d['status'] = {'ok': s['ok'], 'http_code': s['http_code'], 'ms': s['ms'], 'checked_at': s['checked_at']} if s else None
        out.append(d)
    return jsonify(out)


@app.route('/api/tvbox/check', methods=['POST'])
def api_tvbox_check():
    """检测单个接口连通性 (公开, 带 IP 限频 200次/分 + SSRF 防护), 结果写入 tvbox_status"""
    data = request.get_json(silent=True) or request.form
    url = (data.get('url') or '').strip()
    if not url:
        return jsonify({'error': 'missing_url'}), 400
    if not _tvbox_safe_url(url):
        return jsonify({'ok': False, 'msg': 'blocked', 'http_code': 0, 'ms': 0})
    # IP 限频
    ip = request.headers.get('X-Forwarded-For', request.remote_addr or 'x').split(',')[0].strip()
    now = time.time()
    info = _tvbox_check_rl.get(ip)
    if not info or now - info['t'] > 60:
        _tvbox_check_rl[ip] = {'t': now, 'n': 1}
    else:
        info['n'] += 1
        if info['n'] > 200:
            return jsonify({'error': 'rate_limited'}), 429
    # 检测
    ok, code, ms = False, 0, 0
    try:
        req = urllib.request.Request(url, headers={'User-Agent': _TVBOX_UA})
        t0 = time.time()
        with urllib.request.urlopen(req, timeout=8, context=_TVBOX_SSL_CTX) as resp:
            code = resp.status
        ms = int((time.time() - t0) * 1000)
        ok = 200 <= code < 400
    except urllib.error.HTTPError as e:
        code, ms = e.code, int((time.time() - t0) * 1000) if 't0' in dir() else 0
        ok = False
    except Exception:
        ok = False
    try:
        db = get_db()
        db.execute(
            'INSERT INTO tvbox_status (url, ok, http_code, ms, checked_at) VALUES (?,?,?,?,?) '
            'ON CONFLICT(url) DO UPDATE SET ok=excluded.ok, http_code=excluded.http_code, '
            'ms=excluded.ms, checked_at=excluded.checked_at',
            (url, 1 if ok else 0, code, ms,
             datetime.now().strftime('%Y-%m-%d %H:%M')))
        db.commit()
    except Exception:
        pass
    return jsonify({'ok': ok, 'http_code': code, 'ms': ms})


_tvbox_check_rl = {}


# ── TVBox 管理 API (后台) ─────────────────────────────────────────────
@app.route('/api/tvbox/admin')
@require_auth
def api_tvbox_admin():
    db = get_db()
    rows = db.execute('SELECT * FROM tvbox_sources ORDER BY sort_order ASC, id ASC').fetchall()
    return jsonify([dict(r) for r in rows])


@app.route('/api/tvbox/sources', methods=['POST'])
@require_auth
def api_tvbox_create():
    data = request.get_json(silent=True) or request.form
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'missing_name'}), 400
    db = get_db()
    cur = db.execute(
        'INSERT INTO tvbox_sources (name, url, category, enabled, sort_order) VALUES (?,?,?,?,?)',
        (name, (data.get('url') or '').strip(), (data.get('category') or '').strip(),
         1 if str(data.get('enabled', '1')) in ('1', 'true', 'on') else 0,
         int(data.get('sort_order') or 0)))
    db.commit()
    row = db.execute('SELECT * FROM tvbox_sources WHERE id=?', (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/tvbox/sources/<int:sid>', methods=['PUT'])
@require_auth
def api_tvbox_update(sid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM tvbox_sources WHERE id=?', (sid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    db.execute(
        'UPDATE tvbox_sources SET name=?, url=?, category=?, enabled=?, sort_order=? WHERE id=?',
        ((data.get('name') or row['name']).strip(),
         (data.get('url') if data.get('url') is not None else row['url']).strip(),
         (data.get('category') if data.get('category') is not None else row['category']).strip(),
         (1 if str(data.get('enabled', row['enabled'])) in ('1', 'true', 'on') else 0)
         if 'enabled' in data else row['enabled'],
         int(data.get('sort_order') or row['sort_order'] or 0),
         sid))
    db.commit()
    row = db.execute('SELECT * FROM tvbox_sources WHERE id=?', (sid,)).fetchone()
    return jsonify(dict(row))


@app.route('/api/tvbox/sources/<int:sid>', methods=['DELETE'])
@require_auth
def api_tvbox_delete(sid):
    db = get_db()
    row = db.execute('SELECT * FROM tvbox_sources WHERE id=?', (sid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    db.execute('DELETE FROM tvbox_sources WHERE id=?', (sid,))
    try:
        db.execute('DELETE FROM tvbox_status WHERE url=?', (row['url'],))
    except Exception:
        pass
    db.commit()
    return jsonify({'ok': True})


@app.route('/api/tvbox/import', methods=['POST'])
@require_auth
def api_tvbox_import():
    """批量导入接口列表 JSON: [{name, url}, ...]"""
    data = request.get_json(silent=True) or request.form
    items = data.get('items')
    if not isinstance(items, list):
        try:
            items = json.loads(data.get('items') or '[]')
        except Exception:
            return jsonify({'error': 'bad_items'}), 400
    db = get_db()
    existing = {r['url'] for r in db.execute('SELECT url FROM tvbox_sources').fetchall()}
    added, skipped = 0, 0
    max_id = db.execute('SELECT COALESCE(MAX(sort_order),0) AS m FROM tvbox_sources').fetchone()['m']
    for it in items:
        if not isinstance(it, dict):
            continue
        name = (it.get('name') or '').strip() or (it.get('url') or '').strip()[:40]
        url = (it.get('url') or '').strip()
        if not name or not url:
            continue
        if url in existing:
            skipped += 1
            continue
        max_id += 1
        db.execute('INSERT INTO tvbox_sources (name, url, category, sort_order) VALUES (?,?,?,?)',
                   (name, url, '', max_id))
        existing.add(url)
        added += 1
    db.commit()
    return jsonify({'ok': True, 'added': added, 'skipped': skipped})


# ── VPS 管理 API ────────────────────────────────────────────────────
@app.route('/api/vps/providers', methods=['POST'])
@require_auth
def api_create_provider():
    data = request.get_json(silent=True) or request.form
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'missing_name'}), 400
    db = get_db()
    cur = db.execute(
        'INSERT INTO vps_providers (name, icon, color, tag, description, sort_order) '
        'VALUES (?,?,?,?,?,?)',
        (name, (data.get('icon') or '🖥️').strip(),
         (data.get('color') or '#6366f1').strip(),
         (data.get('tag') or '').strip(),
         (data.get('description') or '').strip(),
         int(data.get('sort_order') or 0)))
    db.commit()
    row = db.execute('SELECT * FROM vps_providers WHERE id=?', (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/vps/providers/<int:pid>', methods=['PUT'])
@require_auth
def api_update_provider(pid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM vps_providers WHERE id=?', (pid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    db.execute(
        'UPDATE vps_providers SET name=?, icon=?, color=?, tag=?, description=?, sort_order=? '
        'WHERE id=?',
        ((data.get('name', row['name']) or '').strip(),
         (data.get('icon', row['icon']) or '🖥️').strip(),
         (data.get('color', row['color']) or '#6366f1').strip(),
         (data.get('tag', row['tag']) or '').strip(),
         (data.get('description', row['description']) or '').strip(),
         int(data.get('sort_order', row['sort_order']) or 0), pid))
    db.commit()
    updated = db.execute('SELECT * FROM vps_providers WHERE id=?', (pid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/api/vps/providers/<int:pid>', methods=['DELETE'])
@require_auth
def api_delete_provider(pid):
    db = get_db()
    db.execute('DELETE FROM vps_plans WHERE provider_id=?', (pid,))
    db.execute('DELETE FROM vps_providers WHERE id=?', (pid,))
    db.commit()
    return jsonify({'ok': True})


@app.route('/api/vps/plans', methods=['POST'])
@require_auth
def api_create_plan():
    data = request.get_json(silent=True) or request.form
    provider_id = int(data.get('provider_id') or 0)
    if not provider_id:
        return jsonify({'error': 'missing_provider'}), 400
    db = get_db()
    cur = db.execute(
        'INSERT INTO vps_plans (provider_id, name, group_name, cpu, ram, disk, bandwidth, traffic, price, features, buy_url, featured, sort_order) '
        'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (provider_id, (data.get('name') or '').strip(),
         (data.get('group_name') or '').strip(),
         (data.get('cpu') or '').strip(),
         (data.get('ram') or '').strip(),
         (data.get('disk') or '').strip(),
         (data.get('bandwidth') or '').strip(),
         (data.get('traffic') or '').strip(),
         (data.get('price') or '').strip(),
         (data.get('features') or '').strip(),
         (data.get('buy_url') or '').strip(),
         1 if str(data.get('featured', '0')) in ('1', 'true', 'on') else 0,
         int(data.get('sort_order') or 0)))
    db.commit()
    row = db.execute('SELECT * FROM vps_plans WHERE id=?', (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/vps/plans/<int:pid>', methods=['PUT'])
@require_auth
def api_update_plan(pid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM vps_plans WHERE id=?', (pid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    provider_id = int(data.get('provider_id', row['provider_id']) or 0)
    if not provider_id:
        return jsonify({'error': 'missing_provider'}), 400
    db.execute(
        'UPDATE vps_plans SET provider_id=?, name=?, group_name=?, cpu=?, ram=?, disk=?, bandwidth=?, traffic=?, price=?, '
        'features=?, buy_url=?, featured=?, sort_order=? WHERE id=?',
        (provider_id,
         (data.get('name', row['name']) or '').strip(),
         (data.get('group_name', row['group_name']) or '').strip(),
         (data.get('cpu', row['cpu']) or '').strip(),
         (data.get('ram', row['ram']) or '').strip(),
         (data.get('disk', row['disk']) or '').strip(),
         (data.get('bandwidth', row['bandwidth']) or '').strip(),
         (data.get('traffic', row['traffic']) or '').strip(),
         (data.get('price', row['price']) or '').strip(),
         (data.get('features', row['features']) or '').strip(),
         (data.get('buy_url', row['buy_url']) or '').strip(),
         1 if str(data.get('featured', row['featured'])) in ('1', 'true', 'on') else 0,
         int(data.get('sort_order', row['sort_order']) or 0), pid))
    db.commit()
    updated = db.execute('SELECT * FROM vps_plans WHERE id=?', (pid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/api/vps/plans/<int:pid>', methods=['DELETE'])
@require_auth
def api_delete_plan(pid):
    db = get_db()
    db.execute('DELETE FROM vps_plans WHERE id=?', (pid,))
    db.commit()
    return jsonify({'ok': True})


# ── 社交媒体公开 API ─────────────────────────────────────────────────
@app.route('/api/social')
def api_social():
    """返回所有社交媒体链接（公开）"""
    db = get_db()
    links = db.execute(
        'SELECT * FROM social_links ORDER BY sort_order ASC, id ASC').fetchall()
    return jsonify([dict(l) for l in links])


@app.route('/api/social', methods=['POST'])
@require_auth
def api_create_social():
    data = request.get_json(silent=True) or request.form
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'missing_name'}), 400
    db = get_db()
    cur = db.execute(
        'INSERT INTO social_links (name, url, icon, color, description, sort_order) '
        'VALUES (?,?,?,?,?,?)',
        (name, (data.get('url') or '').strip(),
         (data.get('icon') or '').strip(),
         (data.get('color') or '#6366f1').strip(),
         (data.get('description') or '').strip(),
         int(data.get('sort_order') or 0)))
    db.commit()
    row = db.execute('SELECT * FROM social_links WHERE id=?', (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/social/<int:sid>', methods=['PUT'])
@require_auth
def api_update_social(sid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM social_links WHERE id=?', (sid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    db.execute(
        'UPDATE social_links SET name=?, url=?, icon=?, color=?, description=?, sort_order=? '
        'WHERE id=?',
        ((data.get('name', row['name']) or '').strip(),
         (data.get('url', row['url']) or '').strip(),
         (data.get('icon', row['icon']) or '').strip(),
         (data.get('color', row['color']) or '#6366f1').strip(),
         (data.get('description', row['description']) or '').strip(),
         int(data.get('sort_order', row['sort_order']) or 0), sid))
    db.commit()
    updated = db.execute('SELECT * FROM social_links WHERE id=?', (sid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/api/social/<int:sid>', methods=['DELETE'])
@require_auth
def api_delete_social(sid):
    db = get_db()
    db.execute('DELETE FROM social_links WHERE id=?', (sid,))
    db.commit()
    return jsonify({'ok': True})


# ── 关于页 API ──────────────────────────────────────────────────────
@app.route('/api/about')
def api_about():
    """返回关于页全部数据（公开）：内容条目 + 技能标签"""
    db = get_db()
    items = db.execute(
        'SELECT * FROM about_items ORDER BY sort_order ASC, id ASC').fetchall()
    skills = db.execute(
        'SELECT * FROM about_skills ORDER BY sort_order ASC, id ASC').fetchall()
    return jsonify({
        'items': [dict(i) for i in items],
        'skills': [dict(s) for s in skills],
    })


@app.route('/api/about/items', methods=['POST'])
@require_auth
def api_create_about_item():
    data = request.get_json(silent=True) or request.form
    label = (data.get('label') or '').strip()
    if not label:
        return jsonify({'error': 'missing_label'}), 400
    db = get_db()
    cur = db.execute(
        'INSERT INTO about_items (label, text, icon, sort_order) VALUES (?,?,?,?)',
        (label, (data.get('text') or '').strip(),
         (data.get('icon') or '').strip(),
         int(data.get('sort_order') or 0)))
    db.commit()
    row = db.execute('SELECT * FROM about_items WHERE id=?', (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/about/items/<int:iid>', methods=['PUT'])
@require_auth
def api_update_about_item(iid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM about_items WHERE id=?', (iid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    db.execute(
        'UPDATE about_items SET label=?, text=?, icon=?, sort_order=? WHERE id=?',
        ((data.get('label', row['label']) or '').strip(),
         (data.get('text', row['text']) or '').strip(),
         (data.get('icon', row['icon']) or '').strip(),
         int(data.get('sort_order', row['sort_order']) or 0), iid))
    db.commit()
    updated = db.execute('SELECT * FROM about_items WHERE id=?', (iid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/api/about/items/<int:iid>', methods=['DELETE'])
@require_auth
def api_delete_about_item(iid):
    db = get_db()
    db.execute('DELETE FROM about_items WHERE id=?', (iid,))
    db.commit()
    return jsonify({'ok': True})


@app.route('/api/about/skills', methods=['POST'])
@require_auth
def api_create_about_skill():
    data = request.get_json(silent=True) or request.form
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'missing_name'}), 400
    db = get_db()
    cur = db.execute(
        'INSERT INTO about_skills (name, sort_order) VALUES (?,?)',
        (name, int(data.get('sort_order') or 0)))
    db.commit()
    row = db.execute('SELECT * FROM about_skills WHERE id=?', (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/about/skills/<int:sid>', methods=['PUT'])
@require_auth
def api_update_about_skill(sid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM about_skills WHERE id=?', (sid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    db.execute(
        'UPDATE about_skills SET name=?, sort_order=? WHERE id=?',
        ((data.get('name', row['name']) or '').strip(),
         int(data.get('sort_order', row['sort_order']) or 0), sid))
    db.commit()
    updated = db.execute('SELECT * FROM about_skills WHERE id=?', (sid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/api/about/skills/<int:sid>', methods=['DELETE'])
@require_auth
def api_delete_about_skill(sid):
    db = get_db()
    db.execute('DELETE FROM about_skills WHERE id=?', (sid,))
    db.commit()
    return jsonify({'ok': True})


# ── 联系页公开 API ──────────────────────────────────────────────────
@app.route('/api/contact')
def api_contact():
    """返回联系页全部数据（公开）"""
    db = get_db()
    contacts = db.execute(
        'SELECT * FROM contact_items ORDER BY sort_order ASC, id ASC').fetchall()
    coops = db.execute(
        'SELECT * FROM coop_items ORDER BY sort_order ASC, id ASC').fetchall()
    platforms = db.execute(
        'SELECT * FROM platform_items ORDER BY sort_order ASC, id ASC').fetchall()
    return jsonify({
        'contacts': [dict(c) for c in contacts],
        'coops': [dict(c) for c in coops],
        'platforms': [dict(p) for p in platforms],
    })


# ── 联系方式 CRUD ──
@app.route('/api/contact/items', methods=['POST'])
@require_auth
def api_create_contact_item():
    data = request.get_json(silent=True) or request.form
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'missing_name'}), 400
    db = get_db()
    cur = db.execute(
        'INSERT INTO contact_items (name, value, icon, color, href, qr_url, sort_order) '
        'VALUES (?,?,?,?,?,?,?)',
        (name, (data.get('value') or '').strip(),
         (data.get('icon') or '📞').strip(),
         (data.get('color') or '#6366f1').strip(),
         (data.get('href') or '').strip(),
         (data.get('qr_url') or '').strip(),
         int(data.get('sort_order') or 0)))
    db.commit()
    row = db.execute('SELECT * FROM contact_items WHERE id=?', (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/contact/items/<int:cid>', methods=['PUT'])
@require_auth
def api_update_contact_item(cid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM contact_items WHERE id=?', (cid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    db.execute(
        'UPDATE contact_items SET name=?, value=?, icon=?, color=?, href=?, qr_url=?, sort_order=? '
        'WHERE id=?',
        ((data.get('name', row['name']) or '').strip(),
         (data.get('value', row['value']) or '').strip(),
         (data.get('icon', row['icon']) or '📞').strip(),
         (data.get('color', row['color']) or '#6366f1').strip(),
         (data.get('href', row['href']) or '').strip(),
         (data.get('qr_url', row['qr_url']) or '').strip(),
         int(data.get('sort_order', row['sort_order']) or 0), cid))
    db.commit()
    updated = db.execute('SELECT * FROM contact_items WHERE id=?', (cid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/api/contact/items/<int:cid>', methods=['DELETE'])
@require_auth
def api_delete_contact_item(cid):
    db = get_db()
    row = db.execute('SELECT * FROM contact_items WHERE id=?', (cid,)).fetchone()
    if row and row['qr_url'] and row['qr_url'].startswith('/uploads/qr/'):
        try:
            fpath = os.path.join(QR_DIR, os.path.basename(row['qr_url']))
            if os.path.exists(fpath):
                os.remove(fpath)
        except Exception:
            pass
    db.execute('DELETE FROM contact_items WHERE id=?', (cid,))
    db.commit()
    return jsonify({'ok': True})


@app.route('/api/contact/qr/upload', methods=['POST'])
@require_auth
def api_upload_contact_qr():
    """上传联系方式二维码 (multipart/form-data, 字段名 qr)"""
    f = request.files.get('qr')
    if not f or not f.filename:
        return jsonify({'error': 'missing_file'}), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ALLOWED_COVER_EXT:
        return jsonify({'error': 'bad_type'}), 400
    f.stream.seek(0, os.SEEK_END)
    size = f.stream.tell()
    f.stream.seek(0)
    if size > MAX_COVER_SIZE:
        return jsonify({'error': 'too_large'}), 413
    try:
        os.makedirs(QR_DIR, exist_ok=True)
        img = Image.open(f.stream)
        img.load()
        try:
            img = ImageOps.exif_transpose(img)
        except Exception:
            pass
        # 二维码一般正方形，直接压缩到 600px
        max_side = 600
        w, h = img.size
        if max(w, h) > max_side:
            ratio = max_side / max(w, h)
            img = img.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.LANCZOS)
        has_alpha = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)
        if has_alpha:
            out_path = os.path.join(QR_DIR, uuid.uuid4().hex + '.png')
            img.save(out_path, 'PNG', optimize=True)
        else:
            if img.mode != 'RGB':
                img = img.convert('RGB')
            out_path = os.path.join(QR_DIR, uuid.uuid4().hex + '.jpg')
            img.save(out_path, 'JPEG', quality=85, optimize=True, progressive=True)
        fname = os.path.basename(out_path)
    except Exception:
        try:
            f.stream.seek(0)
            fname = uuid.uuid4().hex + ext
            f.save(os.path.join(QR_DIR, fname))
        except Exception:
            return jsonify({'error': 'save_failed'}), 500
    return jsonify({'url': '/uploads/qr/' + fname})


@app.route('/uploads/qr/<path:filename>')
def serve_qr(filename):
    """公开访问上传的二维码"""
    return send_from_directory(QR_DIR, filename)


# ── 合作类型 CRUD ──
@app.route('/api/contact/coops', methods=['POST'])
@require_auth
def api_create_coop():
    data = request.get_json(silent=True) or request.form
    db = get_db()
    cur = db.execute(
        'INSERT INTO coop_items (icon, title, description, sort_order) '
        'VALUES (?,?,?,?)',
        ((data.get('icon') or '🤝').strip(),
         (data.get('title') or '').strip(),
         (data.get('description') or '').strip(),
         int(data.get('sort_order') or 0)))
    db.commit()
    row = db.execute('SELECT * FROM coop_items WHERE id=?', (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/contact/coops/<int:cid>', methods=['PUT'])
@require_auth
def api_update_coop(cid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM coop_items WHERE id=?', (cid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    db.execute(
        'UPDATE coop_items SET icon=?, title=?, description=?, sort_order=? WHERE id=?',
        ((data.get('icon', row['icon']) or '🤝').strip(),
         (data.get('title', row['title']) or '').strip(),
         (data.get('description', row['description']) or '').strip(),
         int(data.get('sort_order', row['sort_order']) or 0), cid))
    db.commit()
    updated = db.execute('SELECT * FROM coop_items WHERE id=?', (cid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/api/contact/coops/<int:cid>', methods=['DELETE'])
@require_auth
def api_delete_coop(cid):
    db = get_db()
    db.execute('DELETE FROM coop_items WHERE id=?', (cid,))
    db.commit()
    return jsonify({'ok': True})


# ── 其他平台 CRUD ──
@app.route('/api/contact/platforms', methods=['POST'])
@require_auth
def api_create_platform():
    data = request.get_json(silent=True) or request.form
    db = get_db()
    cur = db.execute(
        'INSERT INTO platform_items (label, url, icon, sort_order) VALUES (?,?,?,?)',
        ((data.get('label') or '').strip(),
         (data.get('url') or '').strip(),
         (data.get('icon') or '').strip(),
         int(data.get('sort_order') or 0)))
    db.commit()
    row = db.execute('SELECT * FROM platform_items WHERE id=?', (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/contact/platforms/<int:pid>', methods=['PUT'])
@require_auth
def api_update_platform(pid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM platform_items WHERE id=?', (pid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    db.execute(
        'UPDATE platform_items SET label=?, url=?, icon=?, sort_order=? WHERE id=?',
        ((data.get('label', row['label']) or '').strip(),
         (data.get('url', row['url']) or '').strip(),
         (data.get('icon', row['icon']) or '').strip(),
         int(data.get('sort_order', row['sort_order']) or 0), pid))
    db.commit()
    updated = db.execute('SELECT * FROM platform_items WHERE id=?', (pid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/api/contact/platforms/<int:pid>', methods=['DELETE'])
@require_auth
def api_delete_platform(pid):
    db = get_db()
    db.execute('DELETE FROM platform_items WHERE id=?', (pid,))
    db.commit()
    return jsonify({'ok': True})


# ── 个人头像 API ────────────────────────────────────────────────────
@app.route('/api/avatar/upload', methods=['POST'])
@require_auth
def api_upload_avatar():
    """上传圆形个人头像 (multipart/form-data, 字段名 avatar)"""
    f = request.files.get('avatar')
    if not f or not f.filename:
        return jsonify({'error': 'missing_file'}), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ALLOWED_COVER_EXT:
        return jsonify({'error': 'bad_type'}), 400
    f.stream.seek(0, os.SEEK_END)
    size = f.stream.tell()
    f.stream.seek(0)
    if size > MAX_COVER_SIZE:
        return jsonify({'error': 'too_large'}), 413
    # 清理旧头像文件
    old_url = get_setting('avatar_url', default='')
    if old_url and old_url.startswith('/uploads/avatars/'):
        try:
            old_path = os.path.join(AVATAR_DIR, os.path.basename(old_url))
            if os.path.exists(old_path):
                os.remove(old_path)
        except Exception:
            pass
    try:
        os.makedirs(AVATAR_DIR, exist_ok=True)
        fname = f"{uuid.uuid4().hex}{ext}"
        img = Image.open(f.stream)
        img.load()
        try:
            from PIL import ImageOps
            img = ImageOps.exif_transpose(img)
        except Exception:
            pass
        # 正方形居中裁剪 + 缩小到 400px (头像用)
        w, h = img.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        img = img.crop((left, top, left + side, top + side))
        if side > 400:
            img = img.resize((400, 400), Image.LANCZOS)
        has_alpha = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)
        if has_alpha:
            out_path = os.path.join(AVATAR_DIR, uuid.uuid4().hex + '.png')
            img.save(out_path, 'PNG', optimize=True)
        else:
            if img.mode != 'RGB':
                img = img.convert('RGB')
            out_path = os.path.join(AVATAR_DIR, uuid.uuid4().hex + '.jpg')
            img.save(out_path, 'JPEG', quality=85, optimize=True, progressive=True)
        fname = os.path.basename(out_path)
    except Exception:
        try:
            f.stream.seek(0)
            f.save(os.path.join(AVATAR_DIR, fname))
        except Exception:
            return jsonify({'error': 'save_failed'}), 500
    avatar_url = '/uploads/avatars/' + fname
    set_setting('avatar_url', avatar_url)
    return jsonify({'ok': True, 'url': avatar_url})


@app.route('/uploads/avatars/<path:filename>')
def serve_avatar(filename):
    """公开访问上传的头像"""
    return send_from_directory(AVATAR_DIR, filename)


@app.route('/api/config')
def api_config():
    return jsonify({
        'auth_enabled': is_auth_enabled(),
        'version': APP_VERSION,
        'title': '作品集 Showcase',
        'site_title': get_setting('hero_title', default=''),
        'site_subtitle': get_setting('hero_subtitle', default=''),
        'avatar_url': get_setting('avatar_url', default=''),
        'count': get_db().execute('SELECT COUNT(*) AS c FROM projects').fetchone()['c'],
    })


@app.route('/api/db/tables')
@require_auth
def api_db_tables():
    """列出所有数据表及行数（只读）"""
    db = get_db()
    rows = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
    tables = []
    for r in rows:
        name = r['name']
        cnt = db.execute('SELECT COUNT(*) AS c FROM "' + name + '"').fetchone()['c']
        tables.append({'name': name, 'count': cnt})
    return jsonify({'tables': tables})


@app.route('/api/db/table/<name>')
@require_auth
def api_db_table(name):
    """查看单表数据（只读，白名单 + 正则双校验防注入）"""
    import re
    if not re.match(r'^[A-Za-z0-9_]+$', name):
        return jsonify({'error': 'invalid table name'}), 400
    db = get_db()
    exists = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    if not exists:
        return jsonify({'error': 'table not found'}), 404
    cols = [c[1] for c in db.execute('PRAGMA table_info("' + name + '")').fetchall()]
    rows = db.execute('SELECT * FROM "' + name + '" LIMIT 500').fetchall()
    data = [dict(r) for r in rows]
    return jsonify({'name': name, 'columns': cols, 'rows': data, 'total': len(data)})


@app.route('/api/db/export')
@require_auth
def api_db_export():
    """导出全量数据库为 SQL dump（备份文件下载）"""
    db = get_db()
    dump = '\n'.join(db.iterdump())
    ts = time.strftime('%Y%m%d-%H%M%S')
    filename = 'showcase-backup-%s.sql' % ts
    return Response(dump, mimetype='application/sql',
                    headers={'Content-Disposition': 'attachment; filename="%s"' % filename})


@app.route('/api/db/import', methods=['POST'])
@require_auth
def api_db_import():
    """从 SQL dump 恢复数据（导入前自动备份当前数据到 data/backups/）"""
    import shutil
    file = request.files.get('file')
    if not file:
        return jsonify({'error': 'no_file'}), 400
    sql = file.read().decode('utf-8', errors='replace')
    if not sql.strip():
        return jsonify({'error': 'empty_file'}), 400

    # 1. 临时内存库验证 SQL 合法性（不碰真实数据）
    tmp = sqlite3.connect(':memory:')
    try:
        tmp.executescript(sql)
        tmp.commit()
    except Exception as e:
        tmp.close()
        return jsonify({'error': 'invalid_sql: %s' % e}), 400
    tmp.close()

    # 2. 备份当前数据
    backup_dir = os.path.join(DATA_DIR, 'backups')
    os.makedirs(backup_dir, exist_ok=True)
    ts = time.strftime('%Y%m%d-%H%M%S')
    backup_path = os.path.join(backup_dir, 'pre-import-%s.db' % ts)
    db = get_db()
    db.commit()
    shutil.copy2(DB_PATH, backup_path)

    # 3. 清空现有表 + 应用导入
    try:
        db.execute('PRAGMA foreign_keys = OFF')
        tables = [r['name'] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
        for tname in tables:
            db.execute('DROP TABLE IF EXISTS "%s"' % tname)
        db.commit()
        db.executescript(sql)
        db.execute('PRAGMA foreign_keys = ON')
        db.commit()
        return jsonify({'ok': True, 'backup': os.path.basename(backup_path)})
    except Exception as e:
        db.rollback()
        return jsonify({'error': 'import_failed: %s' % e,
                        'backup': os.path.basename(backup_path)}), 500


@app.route('/api/settings', methods=['GET'])
@require_auth
def api_get_settings():
    return jsonify({
        'hero_title': get_setting('hero_title', default=''),
        'hero_subtitle': get_setting('hero_subtitle', default=''),
        'navbar_icon': get_setting('navbar_icon', default=''),
        'navbar_title': get_setting('navbar_title', default=''),
        'custom_head': get_setting('custom_head', default=''),
        'custom_body': get_setting('custom_body', default=''),
        'vps_title': get_setting('vps_title', default=''),
        'vps_subtitle': get_setting('vps_subtitle', default=''),
        'vps_notice': get_setting('vps_notice', default=''),
        'social_title': get_setting('social_title', default=''),
        'social_subtitle': get_setting('social_subtitle', default=''),
        'social_notice': get_setting('social_notice', default=''),
        'about_title': get_setting('about_title', default=''),
        'about_subtitle': get_setting('about_subtitle', default=''),
        'tvbox_title': get_setting('tvbox_title', default=''),
        'tvbox_subtitle': get_setting('tvbox_subtitle', default=''),
        'tvbox_notice': get_setting('tvbox_notice', default=''),
        'nav_order': get_setting('nav_order', default=''),
        'icp_beian': get_setting('icp_beian', default=''),
        'gongan_beian': get_setting('gongan_beian', default=''),
        'avatar_url': get_setting('avatar_url', default=''),
        'announcement': get_setting('announcement', default=''),
        'announcement_enabled': get_setting('announcement_enabled', default=''),
    })


@app.route('/api/settings', methods=['POST'])
@require_auth
def api_save_settings():
    data = request.get_json(silent=True) or request.form
    for key in ('hero_title', 'hero_subtitle', 'navbar_icon', 'navbar_title', 'custom_head', 'custom_body',
                'vps_title', 'vps_subtitle', 'vps_notice', 'social_title', 'social_subtitle',
                'social_notice', 'about_title', 'about_subtitle', 'tvbox_title', 'tvbox_subtitle',
                'tvbox_notice', 'nav_order', 'icp_beian', 'gongan_beian', 'avatar_url',
                'announcement', 'announcement_enabled'):
        if key in data:
            set_setting(key, (data.get(key) or '').strip())
    return jsonify({
        'ok': True,
        'hero_title': get_setting('hero_title', default=''),
        'hero_subtitle': get_setting('hero_subtitle', default=''),
        'navbar_icon': get_setting('navbar_icon', default=''),
        'navbar_title': get_setting('navbar_title', default=''),
        'custom_head': get_setting('custom_head', default=''),
        'custom_body': get_setting('custom_body', default=''),
        'vps_title': get_setting('vps_title', default=''),
        'vps_subtitle': get_setting('vps_subtitle', default=''),
        'vps_notice': get_setting('vps_notice', default=''),
        'social_title': get_setting('social_title', default=''),
        'social_subtitle': get_setting('social_subtitle', default=''),
        'social_notice': get_setting('social_notice', default=''),
        'about_title': get_setting('about_title', default=''),
        'about_subtitle': get_setting('about_subtitle', default=''),
        'tvbox_title': get_setting('tvbox_title', default=''),
        'tvbox_subtitle': get_setting('tvbox_subtitle', default=''),
        'tvbox_notice': get_setting('tvbox_notice', default=''),
        'nav_order': get_setting('nav_order', default=''),
        'icp_beian': get_setting('icp_beian', default=''),
        'gongan_beian': get_setting('gongan_beian', default=''),
        'avatar_url': get_setting('avatar_url', default=''),
        'announcement': get_setting('announcement', default=''),
        'announcement_enabled': get_setting('announcement_enabled', default=''),
    })


# ── 管理 API ──────────────────────────────────────────────────────────
@app.route('/api/projects', methods=['POST'])
@require_auth
def api_create_project():
    data = request.get_json(silent=True) or request.form
    title = (data.get('title') or '').strip()
    if not title:
        return jsonify({'error': 'missing_title'}), 400
    db = get_db()
    cur = db.execute(
        'INSERT INTO projects (title, description, category, tutorial_url, tutorial2_url, github_url, youtube_url, bilibili_url, icon, color, featured, sort_order, cover_url, cover_rotate, cover_auto) '
        'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (title, (data.get('description') or '').strip(),
         (data.get('category') or 'other').strip(),
         (data.get('tutorial_url') or '').strip(),
         (data.get('tutorial2_url') or '').strip(),
         (data.get('github_url') or '').strip(),
         (data.get('youtube_url') or '').strip(),
         (data.get('bilibili_url') or '').strip(),
         (data.get('icon') or '📦').strip(),
         (data.get('color') or '#6366f1').strip(),
         1 if str(data.get('featured', '0')) in ('1', 'true', 'on') else 0,
         int(data.get('sort_order') or 0),
         (data.get('cover_url') or '').strip(),
         int(data.get('cover_rotate') or 0),
         1 if str(data.get('cover_auto', '0')) in ('1', 'true', 'on') else 0))
    db.commit()
    pid = cur.lastrowid
    row = db.execute('SELECT * FROM projects WHERE id=?', (pid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/projects/<int:pid>', methods=['PUT'])
@require_auth
def api_update_project(pid):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    row = db.execute('SELECT * FROM projects WHERE id=?', (pid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    title = (data.get('title') or row['title']).strip()
    db.execute(
        'UPDATE projects SET title=?, description=?, category=?, tutorial_url=?, tutorial2_url=?, github_url=?, youtube_url=?, '
        'bilibili_url=?, icon=?, color=?, featured=?, sort_order=?, cover_url=?, cover_rotate=?, cover_auto=?, updated_at=datetime(\'now\',\'localtime\') WHERE id=?',
        (title, (data.get('description', row['description']) or '').strip(),
         (data.get('category', row['category']) or '').strip(),
         (data.get('tutorial_url', row['tutorial_url']) or '').strip(),
         (data.get('tutorial2_url', row['tutorial2_url']) or '').strip(),
         (data.get('github_url', row['github_url']) or '').strip(),
         (data.get('youtube_url', row['youtube_url']) or '').strip(),
         (data.get('bilibili_url', row['bilibili_url']) or '').strip(),
         (data.get('icon', row['icon']) or '📦').strip(),
         (data.get('color', row['color']) or '#6366f1').strip(),
         1 if str(data.get('featured', row['featured'])) in ('1', 'true', 'on') else 0,
         int(data.get('sort_order', row['sort_order']) or 0),
         (data.get('cover_url', row['cover_url']) or '').strip(),
         int(data.get('cover_rotate', row['cover_rotate']) or 0),
         1 if str(data.get('cover_auto', row['cover_auto'])) in ('1', 'true', 'on') else 0,
         pid))
    db.commit()
    updated = db.execute('SELECT * FROM projects WHERE id=?', (pid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/api/projects/<int:pid>', methods=['DELETE'])
@require_auth
def api_delete_project(pid):
    db = get_db()
    row = db.execute('SELECT * FROM projects WHERE id=?', (pid,)).fetchone()
    if row:
        _cleanup_cover(row['cover_url'])
        db.execute('DELETE FROM projects WHERE id=?', (pid,))
        db.commit()
    return jsonify({'ok': True})


def _is_local_cover(url):
    """判断 cover_url 是否为站点本地封面上传路径"""
    return url.startswith('/uploads/covers/')


def _cleanup_cover(cover_url):
    """删除作品对应的本地封面上传文件"""
    if not cover_url or not _is_local_cover(cover_url):
        return False
    fname = os.path.basename(cover_url)
    fpath = os.path.join(COVERS_DIR, fname)
    # 防路径穿越: 只处理 covers 目录下的文件
    try:
        real = os.path.realpath(fpath)
        if os.path.commonpath([real, os.path.realpath(COVERS_DIR)]) == os.path.realpath(COVERS_DIR) \
                and os.path.exists(real):
            os.remove(real)
            return True
    except Exception:
        return False
    return False


@app.route('/api/projects/<int:pid>/cover', methods=['POST'])
@require_auth
def api_upload_cover(pid):
    """上传作品的本地封面图 (multipart/form-data, 字段名 cover)"""
    db = get_db()
    row = db.execute('SELECT * FROM projects WHERE id=?', (pid,)).fetchone()
    if not row:
        return jsonify({'error': 'not_found'}), 404
    f = request.files.get('cover')
    if not f or not f.filename:
        return jsonify({'error': 'missing_file'}), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ALLOWED_COVER_EXT:
        return jsonify({'error': 'bad_type'}), 400
    f.stream.seek(0, os.SEEK_END)
    size = f.stream.tell()
    f.stream.seek(0)
    if size > MAX_COVER_SIZE:
        return jsonify({'error': 'too_large'}), 413
    # 清掉旧封面文件
    _cleanup_cover(row['cover_url'])
    # 全新随机文件名，避免覆盖/注入
    fname = f"{uuid.uuid4().hex}{ext}"
    try:
        os.makedirs(COVERS_DIR, exist_ok=True)
        # PIL 压缩：缩放 + 转 JPEG（带透明通道保持 PNG），大幅减小体积
        img = Image.open(f.stream)
        img.load()
        # EXIF 方向转正
        try:
            from PIL import ImageOps
            img = ImageOps.exif_transpose(img)
        except Exception:
            pass
        # 最长边限制 1280px，保持宽高比
        max_side = 1280
        w, h = img.size
        if max(w, h) > max_side:
            ratio = max_side / max(w, h)
            img = img.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.LANCZOS)
        has_alpha = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)
        if has_alpha:
            out_path = os.path.join(COVERS_DIR, uuid.uuid4().hex + '.png')
            img.save(out_path, 'PNG', optimize=True)
        else:
            if img.mode != 'RGB':
                img = img.convert('RGB')
            out_path = os.path.join(COVERS_DIR, uuid.uuid4().hex + '.jpg')
            img.save(out_path, 'JPEG', quality=82, optimize=True, progressive=True)
        fname = os.path.basename(out_path)
    except Exception as e:
        # PIL 处理失败（如非标准图片）退回原始保存
        try:
            f.stream.seek(0)
            f.save(os.path.join(COVERS_DIR, fname))
        except Exception:
            return jsonify({'error': 'save_failed'}), 500
    cover_url = '/uploads/covers/' + fname
    db.execute('UPDATE projects SET cover_url=?, cover_auto=1, updated_at=datetime(\'now\',\'localtime\') WHERE id=?',
               (cover_url, pid))
    db.commit()
    updated = db.execute('SELECT * FROM projects WHERE id=?', (pid,)).fetchone()
    return jsonify(dict(updated))


@app.route('/uploads/covers/<path:filename>')
def serve_cover(filename):
    """公开访问上传的封面图"""
    return send_from_directory(COVERS_DIR, filename)


@app.route('/api/categories', methods=['POST'])
@require_auth
def api_create_category():
    data = request.get_json(silent=True) or request.form
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'missing_name'}), 400
    db = get_db()
    try:
        db.execute('INSERT INTO categories (name, icon) VALUES (?,?)',
                   (name, (data.get('icon') or '📁').strip()))
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify({'error': 'exists'}), 409
    row = db.execute("SELECT * FROM categories WHERE name=?", (name,)).fetchone()
    return jsonify(dict(row)), 201


@app.route('/api/categories/<name>', methods=['PUT'])
@require_auth
def api_update_category(name):
    data = request.get_json(silent=True) or request.form
    db = get_db()
    new_icon = (data.get('icon') or '').strip()
    new_name = (data.get('name') or name).strip()
    # 若改分类名，同步 projects 里的旧分类名
    if new_name != name:
        db.execute('UPDATE projects SET category=? WHERE category=?', (new_name, name))
    db.execute('UPDATE categories SET name=?, icon=? WHERE name=?',
               (new_name, new_icon or '📁', name))
    db.commit()
    return jsonify({'ok': True})


@app.route('/api/categories/<name>', methods=['DELETE'])
@require_auth
def api_delete_category(name):
    db = get_db()
    db.execute('DELETE FROM categories WHERE name=?', (name,))
    db.execute("UPDATE projects SET category='other' WHERE category=?", (name,))
    db.commit()
    return jsonify({'ok': True})


@app.route('/api/account', methods=['GET'])
@require_auth
def api_account():
    db = get_db()
    user = db.execute('SELECT username, email FROM users ORDER BY id LIMIT 1').fetchone()
    return jsonify({'username': user['username'] if user else '',
                    'email': user['email'] if user else ''})


@app.route('/api/account', methods=['POST'])
@require_auth
def api_update_account():
    data = request.get_json(silent=True) or request.form
    db = get_db()
    user = db.execute('SELECT * FROM users ORDER BY id LIMIT 1').fetchone()
    username = (data.get('username') or '').strip()
    old_pw = data.get('old_password') or ''
    new_pw = data.get('new_password') or ''
    if username and username != user['username']:
        try:
            db.execute('UPDATE users SET username=? WHERE id=?', (username, user['id']))
            session['username'] = username
        except sqlite3.IntegrityError:
            return jsonify({'error': 'username_exists'}), 409
    email = (data.get('email') or '').strip()
    if email != user['email']:
        if email and (email.count('@') != 1 or '.' not in email.split('@')[-1]):
            return jsonify({'error': 'email_invalid'}), 400
        db.execute('UPDATE users SET email=? WHERE id=?', (email, user['id']))
    if new_pw:
        if not check_password_hash(user['password_hash'], old_pw):
            return jsonify({'error': 'old_password_wrong'}), 400
        db.execute('UPDATE users SET password_hash=? WHERE id=?',
                   (generate_password_hash(new_pw), user['id']))
    db.commit()
    updated = db.execute('SELECT username, email FROM users ORDER BY id LIMIT 1').fetchone()
    return jsonify({'ok': True, 'username': updated['username'], 'email': updated['email']})


# ── TOTP 2FA 管理 API ────────────────────────────────────────────────
@app.route('/api/2fa/status', methods=['GET'])
@require_auth
def api_2fa_status():
    db = get_db()
    user = db.execute('SELECT username, totp_secret FROM users ORDER BY id LIMIT 1').fetchone()
    enabled = bool(user and user['totp_secret'])
    return jsonify({'enabled': enabled, 'username': user['username'] if user else ''})


@app.route('/api/2fa/setup', methods=['GET'])
@require_auth
def api_2fa_setup():
    """生成 TOTP secret + otpauth URI + base64 二维码 (用于首次绑定)"""
    db = get_db()
    user = db.execute('SELECT * FROM users ORDER BY id LIMIT 1').fetchone()
    if not user:
        return jsonify({'error': 'not_found'}), 404
    secret = user['totp_secret'] or pyotp.random_base32()  # 有则复用, 无则新建
    db.execute("UPDATE users SET totp_secret=? WHERE id=?", (secret, user['id']))
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(
        name=user['username'], issuer_name=TOTP_ISSUER)
    # 生成二维码 (base64 data URL)
    qr = qrcode.make(uri)
    buf = io.BytesIO()
    qr.save(buf, format='PNG')
    qr_b64 = base64.b64encode(buf.getvalue()).decode()
    return jsonify({
        'secret': secret,
        'uri': uri,
        'qr': 'data:image/png;base64,' + qr_b64,
    })


@app.route('/api/2fa/enable', methods=['POST'])
@require_auth
def api_2fa_enable():
    """验证一次性验证码后正式启用 2FA"""
    db = get_db()
    user = db.execute('SELECT * FROM users ORDER BY id LIMIT 1').fetchone()
    if not user or not user['totp_secret']:
        return jsonify({'error': 'no_secret'}), 400
    code = (request.get_json(silent=True) or {}).get('code') or ''
    if not pyotp.TOTP(user['totp_secret']).verify(code, valid_window=1):
        return jsonify({'error': 'invalid_code'}), 400
    # secret 已保存 (setup 阶段写入)，这里只需确认
    return jsonify({'enabled': True, 'ok': True})


@app.route('/api/2fa/disable', methods=['POST'])
@require_auth
def api_2fa_disable():
    """禁用 2FA (需验证当前密码)"""
    db = get_db()
    user = db.execute('SELECT * FROM users ORDER BY id LIMIT 1').fetchone()
    if not user:
        return jsonify({'error': 'not_found'}), 404
    pwd = (request.get_json(silent=True) or {}).get('password') or ''
    if not check_password_hash(user['password_hash'], pwd):
        return jsonify({'error': 'invalid_password'}), 400
    db.execute("UPDATE users SET totp_secret='' WHERE id=?", (user['id'],))
    db.commit()
    if user['id'] == session.get('user_id'):
        session.pop('_2fa_pending', None)
    return jsonify({'enabled': False, 'ok': True})


@app.route('/api/language', methods=['POST'])
def api_language():
    data = request.get_json(silent=True) or {}
    lang = data.get('lang') or 'zh'
    if lang in ('zh', 'en'):
        session['language'] = lang
    return jsonify({'ok': True})


# ── 静态/健康检查 ─────────────────────────────────────────────────────
@app.route('/health')
def health():
    return jsonify({'status': 'ok', 'version': APP_VERSION})


# ── 启动时初始化数据库 (gunicorn 也会执行) ───────────────────────────
with app.app_context():
    init_db()


if __name__ == '__main__':
    with app.app_context():
        init_db()
    debug = os.environ.get('FLASK_DEBUG', '').lower() in ('1', 'true')
    port = int(os.environ.get('PORT', 5200))
    app.run(host='0.0.0.0', port=port, debug=debug)