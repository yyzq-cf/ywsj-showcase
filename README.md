# 🚀 ywsj-showcase 作品展示墙

> 一个精致的**个人作品集主页**，用磁贴卡片墙展示你分享过的所有项目。支持分类筛选、关键词搜索、后台管理，持续更新你的作品集。

## ✨ 功能特性

- 🧲 **磁贴卡片墙** — 现代渐变风格，卡片铺满，hover 有动效，视觉精致
- 🗂️ **分类筛选** — 按分类一键过滤（视频/自托管/AI工具/开发工具等）
- 🔍 **关键词搜索** — 实时搜索项目名称、简介、分类
- 📖 **项目详情弹层** — 点击卡片展示简介 + 图文教程 + YouTube + B站 超链接
- 🔐 **后台管理** — 登录后添加/编辑/删除项目与分类，随时更新内容
- 🎨 **暗色/亮色主题** — 一键切换，CSS 变量驱动
- 🌐 **中英双语** — i18n 国际化，导航栏一键切换
- 📱 **响应式** — 移动端完美适配
- 🐳 **Docker 一键部署** — amd64 + arm64 多架构镜像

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
  -e TZ=Asia/Shanghai \
  --restart always \
  ywsj/showcase:latest
```

## 📖 使用方法

1. 访问 `http://你的IP:5202`
2. **首次访问** → 自动跳转「初始化」页面，创建管理员账号
3. 创建后自动进入**后台管理** `/admin`
4. 左侧分 tab：**项目管理** / **分类管理** / **账号设置**
5. 点击「➕ 添加项目」填入：
   - 项目名称、简介
   - 分类
   - 图文教程地址
   - YouTube / B站 链接
   - 图标（emoji）、主题色、精选标记、排序
6. **首页** `http://你的IP:5202` 自动展示卡片墙

## ⚙️ 配置

| 环境变量 | 默认 | 说明 |
|---------|------|------|
| `PORT` | 5200 | 服务端口 |
| `DATA_DIR` | `/data` | 数据目录（SQLite + secret） |
| `SECRET_KEY` | 自动生成 | Flask 会话密钥（持久化到 data/） |
| `APP_VERSION` | dev | 版本号（CI 注入） |
| `TZ` | - | 时区 |

## 🛠️ 技术栈

- **后端**: Python Flask + SQLite + gunicorn
- **前端**: 原生 HTML/CSS/JS（无框架，轻量快速）
- **安全**: Werkzeug scrypt 密码哈希 + 防暴力破解（5次锁15分钟）
- **部署**: Docker + GitHub Actions 双架构 CI

## 📁 项目结构

```
ywsj-showcase/
├── app.py                 # Flask 主应用（路由 + REST API + 认证）
├── i18n/
│   ├── __init__.py        # get_locale() + t() + init_i18n()
│   └── translations.py    # 中/英翻译字典
├── templates/
│   ├── base.html          # 基础模板（导航/主题/toast）
│   ├── index.html         # 首页卡片墙
│   ├── admin.html         # 后台管理
│   ├── login.html         # 登录页
│   └── setup.html         # 首次初始化
├── static/
│   ├── css/style.css      # 精致卡片墙样式
│   └── js/i18n.js         # 前端翻译
├── data/                  # 运行时数据（gitignored）
├── Dockerfile
├── docker-compose.yml
├── entrypoint.sh          # gosu 降权
├── requirements.txt
└── .github/workflows/docker.yml
```

## 📋 REST API

### 公开接口
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/projects` | 项目列表（支持 `?q=搜索&category=分类`）|
| GET | `/api/categories` | 分类列表（带项目计数）|
| GET | `/api/config` | 站点配置 |
| GET | `/health` | 健康检查 |

### 管理接口（需登录）
| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/projects` | 添加项目 |
| PUT | `/api/projects/<id>` | 编辑项目 |
| DELETE | `/api/projects/<id>` | 删除项目 |
| POST | `/api/categories` | 添加分类 |
| PUT | `/api/categories/<name>` | 编辑分类 |
| DELETE | `/api/categories/<name>` | 删除分类 |
| POST | `/api/account` | 修改账号 |

## 🎨 截图

<!-- 部署后添加截图 -->

## 🙏 致谢

- [Flask](https://flask.palletsprojects.com/) — Python Web 框架
- 参考自 yyzq-cf 系列自研项目

## 📄 License

MIT License © 2026 yyzq-cf