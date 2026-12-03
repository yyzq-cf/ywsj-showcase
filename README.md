# 🚀 ywsj-showcase · 个人主页 / 作品展示墙

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Docker Pulls](https://img.shields.io/docker/pulls/ywsj/showcase)
![GitHub stars](https://img.shields.io/github/stars/yyzq-cf/ywsj-showcase)

🏠 **在线演示**：[home.ywsj365.com](https://home.ywsj365.com/)

> 一个精致的**个人主页系统**：用磁贴卡片墙展示你的作品，内置 **VPS 推荐 / 社交媒体 / 联系 / 关于我 / TVBox 接口** 五个独立页面，并带一个功能完整的后台管理面板。中英双语、响应式、Docker 一键部署。

## ✨ 功能特性

### 🧲 作品展示
- **磁贴卡片墙** — 现代渐变风格，卡片铺满，hover 有动效
- **作品封面图** — 4:3 封面，鼠标悬停 3D 翻转，可选自动轮播
- **分类筛选** — 按分类一键过滤
- **关键词搜索** — 实时搜索项目名称、简介、分类
- **项目详情弹层** — 简介 + 图文教程 + GitHub / YouTube / B站 超链接，自动识别品牌 logo

### 📄 多页面个人主页
- **VPS 推荐** `/vps` — 厂商 + 套餐（CPU/RAM/硬盘/带宽/流量/价格/aff 购买链接），支持多线路分组、推荐标记
- **社交媒体** `/social` — B站 / 抖音 / YouTube / GitHub / Telegram 等，品牌官方 logo
- **联系** `/contact` — 联系方式 + 合作类型 + 平台链接，支持二维码图片
- **关于我** `/about` — 个人简介条目 + 技能标签
- **TVBox 接口** `/tvbox` — 接口列表 + 在线健康检测 + 批量导入导出 + 免责声明

### 🛠️ 后台管理（10 个模块）
项目管理 · 分类管理 · VPS 推荐 · 社交媒体 · TVBox 接口 · 关于我 · 联系 · 账号 · 站点设置 · 数据库

### 🔐 账号安全
- **TOTP 两步验证（2FA）** — 扫码启用，登录需动态验证码
- **找回密码** — SMTP 邮件发重置链接，后台可配 + 一键测试 + 实时可用状态徽章
- **防暴力破解** — 密码 5 次失败锁定 15 分钟

### 🎨 站点个性化
- **暗色 / 亮色主题** — 一键切换，CSS 变量驱动
- **中英双语** — i18n 国际化，导航栏一键切换
- **圆形头像** — 本地上传或在线图片 URL
- **备案信息** — ICP / 公安备案号，自动链接官网
- **全局公告跑马灯** — 顶部滚动公告
- **自定义 Head / Body 代码注入** — 插统计代码 / 脚本 / 插件 / 浮动组件
- **导航标签顺序** — 后台 ↑↓ 随时调整

### ⚙️ 运维 / 数据
- **数据库管理** — 只读查看 + 全量备份导出 / 导入恢复
- **性能优化** — gzip 压缩 + 静态资源缓存 + PIL 图片压缩
- **Docker 多架构** — amd64 + arm64 镜像，CI 自动构建发布

## 🚀 快速部署

### Docker Compose（推荐）

```yaml
services:
  showcase:
    image: ywsj/showcase:latest
    container_name: showcase
    ports:
      - "5202:5200"
    volumes:
      - ./data:/data
    environment:
      - APP_VERSION=v0.0.0
      - TZ=Asia/Shanghai
    restart: always
```

```bash
docker compose up -d
```

### Docker Run

```bash
docker run -d \
  --name showcase \
  -p 5202:5200 \
  -v $(pwd)/data:/data \
  -e APP_VERSION=v0.0.0 \
  -e TZ=Asia/Shanghai \
  --restart always \
  ywsj/showcase:latest
```

## 📖 使用方法

1. 访问 `http://你的IP:5202`
2. **首次使用** → 直接访问 `/admin`，自动跳转「初始化」页面创建管理员账号
3. 创建后自动进入**后台管理** `/admin`，左侧分 tab 管理各模块内容
4. 首页 `http://你的IP:5202` 自动展示卡片墙，其余页面从顶部导航进入

## 🗺️ 页面路由

| 路径 | 说明 |
|------|------|
| `/` | 首页卡片墙 |
| `/vps` | VPS 推荐 |
| `/social` | 社交媒体 |
| `/contact` | 联系 |
| `/about` | 关于我 |
| `/tvbox` | TVBox 接口 |
| `/admin` | 后台管理（需登录） |
| `/setup` | 首次初始化 |
| `/login` / `/logout` | 登录 / 登出 |
| `/forgot` / `/reset/<token>` | 找回密码 / 重置密码 |

## ⚙️ 环境变量

| 环境变量 | 默认值 | 说明 |
|---------|--------|------|
| `PORT` | 5200 | 服务端口 |
| `DATA_DIR` | `/data` | 数据目录（SQLite + 封面/头像/二维码） |
| `SECRET_KEY` | 自动生成 | Flask 会话密钥（持久化到 data/secret_key） |
| `APP_VERSION` | dev | 版本号（CI 注入，用于静态资源缓存失效） |
| `TZ` | - | 时区 |

## 🛠️ 技术栈

- **后端**：Python Flask + SQLite + gunicorn
- **前端**：原生 HTML/CSS/JS（无框架，轻量快速）
- **安全**：Werkzeug scrypt 密码哈希 + TOTP 2FA + 防暴力破解（5 次锁 15 分钟）
- **部署**：Docker + GitHub Actions 双架构 CI（amd64 + arm64）

## 📁 项目结构

```
ywsj-showcase/
├── app.py                    # Flask 主应用（路由 + REST API + 认证）
├── seed.py                   # 开发用：批量填充示例项目数据
├── i18n/
│   ├── __init__.py           # get_locale() + t() + init_i18n()
│   └── translations.py       # 中/英翻译字典（前端 i18n.js 由此生成）
├── templates/
│   ├── base.html             # 基础模板（导航/主题/toast）
│   ├── _nav.html             # 导航栏宏（多页统一渲染）
│   ├── index.html            # 首页卡片墙
│   ├── vps.html              # VPS 推荐页
│   ├── social.html           # 社交媒体页
│   ├── contact.html          # 联系页
│   ├── about.html            # 关于我页
│   ├── tvbox.html            # TVBox 接口页
│   ├── admin.html            # 后台管理
│   ├── login.html            # 登录页（含 2FA）
│   ├── setup.html            # 首次初始化
│   ├── forgot.html           # 找回密码
│   └── reset.html            # 重置密码
├── static/
│   ├── css/style.css         # 卡片墙/各页样式
│   ├── js/i18n.js            # 前端翻译（自动生成，勿手改）
│   └── js/brand-icons.js     # 品牌官方 logo（simple-icons）
├── scripts/
│   ├── sync-i18n-js.py       # 从 translations.py 生成前端 i18n.js
│   └── sync-all.sh           # 开发用：同步文件到容器并验证
├── data/                     # 运行时数据（gitignored）
├── Dockerfile
├── docker-compose.yml
├── entrypoint.sh             # gosu 降权启动
├── requirements.txt
└── .github/workflows/docker.yml
```

## 📋 REST API

### 公开接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/projects` | 项目列表（`?q=搜索&category=分类`） |
| GET | `/api/categories` | 分类列表（带项目计数） |
| GET | `/api/vps` | VPS 厂商 + 套餐（嵌套） |
| GET | `/api/social` | 社交链接列表 |
| GET | `/api/contact` | 联系信息（联系方式/合作/平台） |
| GET | `/api/about` | 关于我（条目 + 技能） |
| GET | `/api/tvbox` | TVBox 接口列表（含健康状态） |
| POST | `/api/tvbox/check` | 单接口健康检测 |
| GET | `/api/config` | 站点配置 |
| GET | `/health` | 健康检查 |

### 管理接口（需登录）

| 模块 | 接口 |
|------|------|
| 项目 | `POST /api/projects` · `PUT/DELETE /api/projects/<id>` · `POST /api/projects/<id>/cover` |
| 分类 | `POST /api/categories` · `PUT/DELETE /api/categories/<name>` |
| VPS | `POST /api/vps/providers` · `PUT/DELETE /api/vps/providers/<id>` · `POST /api/vps/plans` · `PUT/DELETE /api/vps/plans/<id>` |
| 社交 | `POST /api/social` · `PUT/DELETE /api/social/<id>` |
| 联系 | `POST /api/contact/{items,coops,platforms}` · `PUT/DELETE /api/contact/<kind>/<id>` · `POST /api/contact/qr/upload` |
| 关于我 | `POST /api/about/{items,skills}` · `PUT/DELETE /api/about/<kind>/<id>` |
| TVBox | `GET /api/tvbox/admin` · `POST /api/tvbox/sources` · `PUT/DELETE /api/tvbox/sources/<id>` · `POST /api/tvbox/import` |
| 账号 | `GET/POST /api/account` |
| 2FA | `GET /api/2fa/status` · `GET /api/2fa/setup` · `POST /api/2fa/enable` · `POST /api/2fa/disable` |
| SMTP | `GET/POST /api/smtp` · `POST /api/smtp/test` |
| 设置 | `GET/POST /api/settings` |
| 数据库 | `GET /api/db/tables` · `GET /api/db/table/<name>` · `GET /api/db/export` · `POST /api/db/import` |
| 头像 | `POST /api/avatar/upload` |

## 🎨 截图

<!-- 部署后添加截图 -->

## 🙏 致谢

- [Flask](https://flask.palletsprojects.com/) — Python Web 框架
- [simple-icons](https://github.com/simple-icons/simple-icons) — 品牌官方 SVG logo
- [pyotp](https://github.com/pyauth/pyotp) — TOTP 两步验证
- [Pillow](https://python-pillow.org/) — 图片处理
- 参考自 yyzq-cf 系列自研项目

## 📄 License

MIT License © 2026 yyzq-cf
