# 班级树洞项目说明与 AI 使用说明

## 一、基本信息

| 项目 | 内容 |
| --- | --- |
| 项目名称 | 班级树洞（TreeHoleFlaskTodo） |
| 学号 | 249210133 |
| 姓名 | 杨文峰 |
| 线上访问地址 | https://class-treehole-production.up.railway.app |
| GitHub 仓库 | https://github.com/jichi6/class-treehole |
| 技术栈 | Python 3 / Flask / SQLite / 原生 HTML、CSS、JavaScript / Gunicorn / Railway |
| 说明文档更新时间 | 2026-12-28 |

## 二、项目简介

本项目是一个匿名留言板（班级树洞）Web 应用。用户可以在不登录、不填写姓名的前提下：

- 发布留言（最多 200 字，Ctrl+Enter 快捷发送）；
- 删除留言（同时级联删除该留言下的回复与点赞）；
- 在留言下发表回复，并可单独删除回复；
- 给留言点赞 / 取消点赞（同一浏览器按 `client_id` 去重）；
- 查看每条留言发布者的 IP 和省份归属地；
- 页面每 15 秒自动刷新，保证多人同时访问时能看到最新内容。

所有用户输入均通过 `textContent` 渲染，避免 XSS 注入。

## 三、运行与部署

### 本地运行

```bash
python -m pip install -r requirements.txt
python app.py
```

浏览器访问 <http://127.0.0.1:3000/>。首次运行会自动创建 `treehole.db` 及所需数据表。

### 线上部署（Railway）

- 代码托管在 GitHub 仓库 `jichi6/class-treehole`；
- Railway 服务名称为 `类树洞`，通过 Procfile 中的命令启动：
  `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 60`；
- 已配置环境变量 `TREEHOLE_TRUST_PROXY=1`，使 Flask 信任 Railway 反向代理传入的 `X-Forwarded-For`，从而记录访客真实 IP；
- 公网访问地址：https://class-treehole-production.up.railway.app 。

## 四、项目结构

```text
TreeHoleFlaskTodo/
├── app.py                         # Flask 应用、数据库连接、全部 API
├── requirements.txt               # Python 依赖
├── treehole.db                    # SQLite 数据库文件（含演示数据）
├── Procfile                       # Railway/Gunicorn 启动命令
├── README.md                      # 项目运行与接口说明
├── public/                        # 前端页面
│   ├── index.html
│   ├── script.js
│   └── style.css
├── tests/                         # 自动化验收测试
│   └── test_app.py
└── docs/                          # 项目说明与截图
    ├── 项目说明与AI使用说明.md
    └── ui-preview.png
```

## 五、AI 使用说明

### 是否使用了 AI

**是。** 本项目在开发、测试和部署过程中使用了 AI 辅助工具。

### 使用的平台与工具

- **DeepSeek Harness（DeepSeek 模型智能体）**：用于阅读项目代码、设计接口、编写和修改前后端代码、编写测试用例、整理文档，以及辅助完成 GitHub 上传和 Railway 部署操作。
- **Microsoft Edge 浏览器**：配合 AI 在网页端操作 GitHub（创建仓库、上传文件、OAuth 授权）和 Railway（创建项目、生成域名、配置环境变量）。

### 哪些部分使用了 AI

1. **需求分析与接口设计**：根据原始脚手架中的 TODO 和课程要求，梳理出留言、删除、回复、点赞、IP 归属地展示等功能，并设计 `messages`、`comments`、`message_likes`、`ip_locations` 四张数据表及对应 REST API。
2. **后端代码实现**：AI 辅助完成了留言查询/发布/删除、评论发布/删除、点赞切换、IP 获取与省份解析、旧数据库字段自动迁移、Flask 应用工厂和部署入口等逻辑。
3. **前端页面与交互**：AI 辅助优化了 `public/index.html`、`public/script.js` 和 `public/style.css`，实现留言展示、删除确认、回复框、点赞状态、IP/省份展示、草稿保留、自动刷新和 XSS 安全渲染。
4. **测试用例**：AI 编写并补充了基于 `unittest` 的自动化测试（覆盖留言 CRUD、评论、点赞、IP/省份、非法输入、级联删除等），最终共 22 项测试全部通过。
5. **部署与问题排查**：AI 辅助编写 `Procfile`、`render.yaml`、`requirements.txt`，并帮助排查了本地服务器监听、公网隧道、GitHub 上传、Railway OAuth 授权、代理 IP 识别等问题；最终采用 Railway 完成公网部署。
6. **文档与截图**：AI 辅助整理本说明文档、README 和页面预览图（`docs/ui-preview.png`）。

### 使用思路与过程

1. **明确需求**：先确认课程要求：可留言、删除留言、留言下回复、点赞，并记录留言者 IP 与省份。
2. **阅读原始代码**：检查脚手架中的 `app.py` TODO 路由、数据库初始化、前端页面和测试文件，确定现有结构和可复用部分。
3. **设计数据模型与接口**：保留原有 `messages` 表并向后兼容地增加 `ip`、`province` 字段；新增评论表、点赞表和 IP 归属地缓存表；统一使用 JSON API。
4. **分步实现并验证**：先实现后端接口，再完善前端交互和样式；每完成一部分就运行单元测试，并用真实请求验证页面和接口。
5. **排查与迭代**：在本地运行、局域网/公网分享、GitHub 上传和云平台部署过程中遇到问题（如 Windows 沙箱权限、网络超时、OAuth 回调、代理 IP、数据库 WAL 文件等），由 AI 提出方案并逐步验证，最终选择可正常访问的 Railway 部署。
6. **线上复验**：部署完成后通过线上地址实际验证了页面打开、留言发布、留言列表查询、留言删除，以及留言记录中的 IP/省份字段。

### 声明

- 项目中的 AI 辅助生成代码均已通过本地自动化测试（22 项全部通过）并在线上环境实际验证。
- 本人在整个过程中提出需求、登录并授权 GitHub/Railway 账号、确认功能方案，并在提交前对最终页面和线上链接进行了查看确认。
- 本项目为课程实践用途，页面公开展示留言者 IP 与归属地信息，仅用于教学演示，未用于其他用途。

## 六、已知限制与改进方向

- 当前没有登录/管理员权限，任何拿到链接的人都可以删除留言，适合小范围课程演示；
- 线上使用 Railway 试用额度（剩余 30 天或 5 美元），到期后可能需要重新部署；
- 线上 SQLite 数据库位于容器临时磁盘，重新部署后数据可能重置；若需长期保存，可挂载持久化存储卷并配置 `TREEHOLE_DATABASE`；
- 省份解析依赖外部接口（`whois.pconline.com.cn`、`ip-api.com`），查询失败时显示“未知”，不影响留言功能；
- 后续可增加管理员鉴权、留言分页、敏感词过滤、举报与审核等功能。
