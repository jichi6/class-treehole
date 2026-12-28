# 班级树洞（Flask + SQLite）

一个可直接使用的匿名留言板：可以发布留言、删除留言、在留言下回复，也可以给留言点赞，并展示留言者的 IP 与省份归属地。

- 线上访问地址：<https://class-treehole-production.up.railway.app>
- GitHub 仓库：<https://github.com/jichi6/class-treehole>
- 项目说明与 AI 使用说明：[docs/项目说明与AI使用说明.md](./docs/项目说明与AI使用说明.md)
- 界面预览：提交包内 `docs/ui-preview.png`

## 功能

- **发布留言**：最多 200 字，匿名发布，`Ctrl + Enter`（macOS 为 `Cmd + Enter`）快速发送。
- **删除留言**：删除主留言时，它下面的回复和点赞会一起删除。
- **回复留言**：每条留言下都可以展开回复框，回复同样限制 200 字，也可以单独删除。
- **点赞 / 取消点赞**：同一浏览器只能算一次赞，再点一次即取消；点赞状态记录在浏览器本地。
- **IP 归属地**：每条留言记录发布者的 IP 和所在省份，并展示在留言卡片上；同一 IP 的归属地会缓存，避免重复查询。
- **自动同步**：页面每 15 秒静默刷新一次；正在输入时不会打断，未发送的草稿会保留。
- **安全渲染**：所有用户内容都通过 `textContent` 写入页面，避免 XSS。

## 技术栈

- 后端：Python 3、Flask 3、SQLite
- 前端：原生 HTML / CSS / JavaScript（无需 Node.js）
- 测试：Python `unittest`
- 部署：Gunicorn + Railway

## 项目结构

```text
TreeHoleFlaskTodo/
├── app.py                         # Flask 应用、数据库连接、全部 API
├── requirements.txt               # Python 依赖
├── treehole.db                    # SQLite 数据库文件
├── Procfile                       # Railway/Gunicorn 启动命令
├── README.md                      # 项目说明
├── public/                        # 前端页面
│   ├── index.html
│   ├── script.js
│   └── style.css
├── tests/                         # 自动化验收测试
│   └── test_app.py
└── docs/                          # 项目说明与界面截图
    ├── 项目说明与AI使用说明.md
    └── ui-preview.png
```

## 开始运行

需要 Python 3.9 或更高版本。

```bash
python -m pip install -r requirements.txt
python app.py
```

浏览器访问 <http://127.0.0.1:3000/>。首次运行会自动创建 `treehole.db` 和所需数据表；如果使用包中已提供的 `treehole.db`，会直接加载其中的演示数据。

其他启动参数：

```powershell
python app.py --port 8000          # 换端口
python app.py --host 127.0.0.1     # 只允许本机访问
```

## 运行验收测试

```bash
python -m unittest discover -s tests -v
```

测试使用项目目录内的临时数据库，不会修改 `treehole.db`。当前共 22 项测试，全部通过。

## 部署到 Railway

仓库根目录提供了 `Procfile`，启动命令为：

```text
web: gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 60
```

部署时需要配置环境变量：

| Key | Value | 说明 |
| --- | --- | --- |
| `TREEHOLE_TRUST_PROXY` | `1` | 让 Flask 信任 Railway 反向代理传入的 `X-Forwarded-For`，记录访客真实 IP |

线上地址：<https://class-treehole-production.up.railway.app>

注意事项：

- 当前为 Railway 试用额度（剩余 30 天或 5 美元），到期后可能需要重新部署或升级；
- 线上 SQLite 数据库位于容器磁盘，重新部署或服务重启后数据可能重置；如需长期保存留言，可挂载持久化存储卷并设置环境变量 `TREEHOLE_DATABASE=/var/data/treehole.db`；
- 省份解析依赖 `whois.pconline.com.cn` / `ip-api.com`，查询失败时页面显示“未知”，不影响留言发布。

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/messages?client_id=...` | 获取留言列表（新→旧），包含点赞数、当前浏览器是否已赞、回复列表、IP 与省份 |
| `POST` | `/api/messages` | 发布留言，JSON：`{"content": "..."}`；服务端记录来源 IP 并解析省份 |
| `DELETE` | `/api/messages/<id>` | 删除留言，级联删除回复和点赞 |
| `POST` | `/api/messages/<id>/comments` | 回复留言，JSON：`{"content": "..."}` |
| `DELETE` | `/api/comments/<id>` | 删除单条回复 |
| `POST` | `/api/messages/<id>/like` | 切换点赞状态，JSON：`{"client_id": "..."}` |

留言对象示例：

```json
{
  "id": 1,
  "content": "今天天气不错",
  "time": "2026-12-07 11:20:00",
  "ip": "39.174.129.92",
  "province": "浙江",
  "likes": 3,
  "liked": false,
  "comments": [
    { "id": 1, "content": "同感", "time": "2026-12-07 11:21:00" }
  ]
}
```

## 数据库

- `messages`：主留言（`id`、`content`、`time`、`ip`、`province`）。
- `comments`：回复（`message_id` 外键，删除主留言时级联删除）。
- `message_likes`：点赞记录（`message_id + client_id` 联合主键，同一浏览器只算一次）。
- `ip_locations`：IP → 省份缓存表，避免对同一 IP 反复查询定位接口。

旧版数据库在启动时会自动执行 `ALTER TABLE` 补齐 `ip`、`province` 两列，历史留言的这两列为空，页面显示为“未记录 / 未知”。

IP 识别规则：默认仅在本机请求时信任 `X-Forwarded-For` / `X-Real-IP`；设置 `TREEHOLE_TRUST_PROXY=1` 后，通过 Werkzeug `ProxyFix` 信任反向代理传入的访客 IP。省份解析优先使用 `whois.pconline.com.cn`，失败后回退到 `ip-api.com`；本机/内网地址分别标记为“本地/内网”，查询失败显示“未知”，不会阻塞留言发布。

`client_id` 由前端生成并保存在 `localStorage` 中，不是登录账号，仅用于去重点赞。

## 说明

- 当前未实现登录/管理员权限，任何拿到链接的人都可以发布和删除留言，仅适合课程实践等小范围场景；
- 页面会公开展示留言者的 IP 与省份，仅用于课程要求的功能演示；
- 详细的项目说明和 AI 使用说明见 [docs/项目说明与AI使用说明.md](./docs/项目说明与AI使用说明.md)。
