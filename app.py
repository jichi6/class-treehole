import argparse
import ipaddress
import json
import logging
import os
import socket
import sqlite3
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import datetime
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory


PROJECT_DIR = Path(__file__).resolve().parent
DATABASE_PATH = PROJECT_DIR / "treehole.db"
MAX_MESSAGE_LENGTH = 200
MAX_CLIENT_ID_LENGTH = 64
GEO_TIMEOUT_SECONDS = 3

PRIVATE_PROVINCE_LABELS = {
    "loopback": "本地",
    "private": "内网",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    time TEXT NOT NULL,
    ip TEXT NOT NULL DEFAULT '',
    province TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL,
    content TEXT NOT NULL,
    time TEXT NOT NULL,
    FOREIGN KEY (message_id) REFERENCES messages (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS message_likes (
    message_id INTEGER NOT NULL,
    client_id TEXT NOT NULL,
    PRIMARY KEY (message_id, client_id),
    FOREIGN KEY (message_id) REFERENCES messages (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_comments_message_id ON comments (message_id);

CREATE TABLE IF NOT EXISTS ip_locations (
    ip TEXT PRIMARY KEY,
    province TEXT NOT NULL
);
"""


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normalize_ip(value):
    """校验并规范化 IP 字符串；非法输入返回空字符串。"""
    value = (value or "").strip()
    if value.startswith("[") and "]" in value:
        value = value[1 : value.index("]")]
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return ""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return str(address)


def normalize_province(name):
    """把“浙江省 / 广东省 / 北京市 / 内蒙古自治区”统一成简称。"""
    name = (name or "").strip()
    for suffix in ("壮族自治区", "回族自治区", "维吾尔自治区", "特别行政区", "自治区", "省", "市"):
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def resolve_province(ip):
    """通过公开 IP 定位接口把 IP 解析成省份（或国家/地区）。

    先尝试国内可直连的太平洋网络接口，失败后再用 ip-api.com 兜底。
    返回空字符串表示解析失败，由调用方决定如何展示。
    """
    if not ip:
        return ""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ""
    if address.is_loopback:
        return PRIVATE_PROVINCE_LABELS["loopback"]
    if not address.is_global:
        return PRIVATE_PROVINCE_LABELS["private"]

    try:
        url = (
            "https://whois.pconline.com.cn/ipJson.jsp?ip="
            + urllib.parse.quote(ip)
            + "&json=true"
        )
        request_obj = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(request_obj, timeout=GEO_TIMEOUT_SECONDS) as response:
            raw = response.read()
        data = json.loads(raw.decode("gb18030", errors="replace"))
        province = normalize_province(data.get("pro") or "")
        if province:
            return province
        addr = (data.get("addr") or "").strip()
        if addr:
            return normalize_province(addr.split()[0])
    except Exception:
        pass

    try:
        url = (
            "http://ip-api.com/json/"
            + urllib.parse.quote(ip)
            + "?lang=zh-CN&fields=status,country,regionName"
        )
        with urllib.request.urlopen(url, timeout=GEO_TIMEOUT_SECONDS) as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
        if data.get("status") == "success":
            region = normalize_province(data.get("regionName") or "")
            if region:
                return region
            country = normalize_province(data.get("country") or "")
            if country:
                return country
    except Exception:
        pass
    return ""


def parse_id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def create_app(test_config=None):
    app = Flask(
        __name__,
        static_folder=str(PROJECT_DIR / "public"),
        static_url_path="",
    )
    default_database = os.environ.get("TREEHOLE_DATABASE") or str(DATABASE_PATH)
    app.config.from_mapping(DATABASE=default_database)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    if test_config:
        app.config.update(test_config)

    # 部署在 Render 等反向代理后面时，让 Flask 信任代理传来的真实客户端 IP。
    # 本地直接运行时不开启，避免有人伪造 X-Forwarded-For。
    trust_proxy = app.config.get("TRUST_PROXY")
    if trust_proxy is None:
        trust_proxy = (
            os.environ.get("TREEHOLE_TRUST_PROXY", "").strip().lower()
            in {"1", "true", "yes"}
            or os.environ.get("RENDER", "").strip().lower() == "true"
        )
    if trust_proxy:
        from werkzeug.middleware.proxy_fix import ProxyFix

        # Render 只有一层入口代理，x_for=1 表示只信任最近一层代理追加的地址。
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

    # 让 jsonify 直接输出中文，方便调试和阅读。
    app.json.ensure_ascii = False

    def get_db():
        if "db" not in g:
            db = sqlite3.connect(app.config["DATABASE"], timeout=10)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            g.db = db
        return g.db

    @app.teardown_appcontext
    def close_db(exception=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def initialize_database():
        Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(app.config["DATABASE"], timeout=10)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            existing_columns = {
                row[1] for row in db.execute("PRAGMA table_info(messages)")
            }
            if "ip" not in existing_columns:
                db.execute(
                    "ALTER TABLE messages ADD COLUMN ip TEXT NOT NULL DEFAULT ''"
                )
            if "province" not in existing_columns:
                db.execute(
                    "ALTER TABLE messages ADD COLUMN province TEXT NOT NULL DEFAULT ''"
                )
            db.commit()

    province_resolver = app.config.get("PROVINCE_RESOLVER") or resolve_province

    def get_client_ip():
        """获取留言者 IP。

        只有请求来自本机（SSH 隧道/反向代理转发进来）时才信任
        X-Forwarded-For / X-Real-IP，并且取 X-Forwarded-For 最右边
        一项（最近一层可信代理追加的真实客户端地址）。
        """
        remote = request.remote_addr or ""
        if remote in {"127.0.0.1", "::1"}:
            forwarded = request.headers.get("X-Forwarded-For", "")
            candidates = [part.strip() for part in forwarded.split(",") if part.strip()]
            if candidates:
                forwarded_ip = normalize_ip(candidates[-1])
                if forwarded_ip:
                    return forwarded_ip
            real_ip = normalize_ip(request.headers.get("X-Real-IP", ""))
            if real_ip:
                return real_ip
        return normalize_ip(remote)

    def resolve_and_cache_province(db, ip):
        if not ip:
            return ""
        cached = db.execute(
            "SELECT province FROM ip_locations WHERE ip = ?", (ip,)
        ).fetchone()
        if cached:
            return cached["province"]
        try:
            province = normalize_province(province_resolver(ip) or "")
        except Exception:
            province = ""
        if province:
            db.execute(
                "INSERT OR REPLACE INTO ip_locations (ip, province) VALUES (?, ?)",
                (ip, province),
            )
            db.commit()
        return province

    def read_content():
        """读取并校验 JSON 请求体中的 content，返回 (content, error_response)。"""
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return None, (jsonify(error="请求体必须是 JSON 对象。"), 400)

        content = payload.get("content")
        if not isinstance(content, str) or not content.strip():
            return None, (jsonify(error="内容不能为空。"), 400)

        content = content.strip()
        if len(content) > MAX_MESSAGE_LENGTH:
            return None, (
                jsonify(error=f"内容不能超过 {MAX_MESSAGE_LENGTH} 个字符。"),
                400,
            )
        return content, None

    def message_exists(db, message_id):
        return (
            db.execute("SELECT 1 FROM messages WHERE id = ?", (message_id,)).fetchone()
            is not None
        )

    initialize_database()

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/api/messages")
    def get_messages():
        db = get_db()
        client_id = (request.args.get("client_id") or "").strip()
        if len(client_id) > MAX_CLIENT_ID_LENGTH:
            client_id = ""

        rows = db.execute(
            """
            SELECT
                m.id,
                m.content,
                m.time,
                m.ip,
                m.province,
                (
                    SELECT COUNT(*)
                    FROM message_likes AS ml
                    WHERE ml.message_id = m.id
                ) AS likes
            FROM messages AS m
            ORDER BY m.id DESC
            """
        ).fetchall()

        comment_rows = db.execute(
            """
            SELECT id, message_id, content, time
            FROM comments
            ORDER BY id ASC
            """
        ).fetchall()

        liked_ids = set()
        if client_id:
            liked_ids = {
                row["message_id"]
                for row in db.execute(
                    "SELECT message_id FROM message_likes WHERE client_id = ?",
                    (client_id,),
                ).fetchall()
            }

        messages = []
        messages_by_id = {}
        for row in rows:
            message = {
                "id": row["id"],
                "content": row["content"],
                "time": row["time"],
                "ip": row["ip"],
                "province": row["province"],
                "likes": row["likes"],
                "liked": row["id"] in liked_ids,
                "comments": [],
            }
            messages.append(message)
            messages_by_id[message["id"]] = message

        for row in comment_rows:
            message = messages_by_id.get(row["message_id"])
            if message is not None:
                message["comments"].append(
                    {
                        "id": row["id"],
                        "content": row["content"],
                        "time": row["time"],
                    }
                )

        return jsonify(messages)

    @app.post("/api/messages")
    def create_message():
        content, error = read_content()
        if error:
            return error

        db = get_db()
        time_text = now_text()
        ip = get_client_ip()
        province = resolve_and_cache_province(db, ip)
        cursor = db.execute(
            "INSERT INTO messages (content, time, ip, province) VALUES (?, ?, ?, ?)",
            (content, time_text, ip, province),
        )
        db.commit()

        return (
            jsonify(
                {
                    "id": cursor.lastrowid,
                    "content": content,
                    "time": time_text,
                    "ip": ip,
                    "province": province,
                    "likes": 0,
                    "liked": False,
                    "comments": [],
                }
            ),
            201,
        )

    @app.delete("/api/messages/<message_id>")
    def delete_message(message_id):
        numeric_id = parse_id(message_id)
        if numeric_id is None:
            return jsonify(error="留言不存在。"), 404

        db = get_db()
        cursor = db.execute("DELETE FROM messages WHERE id = ?", (numeric_id,))
        db.commit()

        if cursor.rowcount == 0:
            return jsonify(error="留言不存在。"), 404
        return jsonify(success=True)

    @app.post("/api/messages/<message_id>/comments")
    def create_comment(message_id):
        numeric_id = parse_id(message_id)
        if numeric_id is None:
            return jsonify(error="留言不存在。"), 404

        db = get_db()
        if not message_exists(db, numeric_id):
            return jsonify(error="留言不存在。"), 404

        content, error = read_content()
        if error:
            return error

        time_text = now_text()
        cursor = db.execute(
            "INSERT INTO comments (message_id, content, time) VALUES (?, ?, ?)",
            (numeric_id, content, time_text),
        )
        db.commit()

        return (
            jsonify(
                {
                    "id": cursor.lastrowid,
                    "content": content,
                    "time": time_text,
                }
            ),
            201,
        )

    @app.delete("/api/comments/<comment_id>")
    def delete_comment(comment_id):
        numeric_id = parse_id(comment_id)
        if numeric_id is None:
            return jsonify(error="回复不存在。"), 404

        db = get_db()
        cursor = db.execute("DELETE FROM comments WHERE id = ?", (numeric_id,))
        db.commit()

        if cursor.rowcount == 0:
            return jsonify(error="回复不存在。"), 404
        return jsonify(success=True)

    @app.post("/api/messages/<message_id>/like")
    def toggle_like(message_id):
        numeric_id = parse_id(message_id)
        if numeric_id is None:
            return jsonify(error="留言不存在。"), 404

        payload = request.get_json(silent=True)
        client_id = payload.get("client_id") if isinstance(payload, dict) else None
        client_id = client_id.strip() if isinstance(client_id, str) else ""
        if not client_id or len(client_id) > MAX_CLIENT_ID_LENGTH:
            return jsonify(error="缺少有效的 client_id。"), 400

        db = get_db()
        if not message_exists(db, numeric_id):
            return jsonify(error="留言不存在。"), 404

        existing = db.execute(
            "SELECT 1 FROM message_likes WHERE message_id = ? AND client_id = ?",
            (numeric_id, client_id),
        ).fetchone()

        if existing:
            db.execute(
                "DELETE FROM message_likes WHERE message_id = ? AND client_id = ?",
                (numeric_id, client_id),
            )
            liked = False
        else:
            db.execute(
                "INSERT INTO message_likes (message_id, client_id) VALUES (?, ?)",
                (numeric_id, client_id),
            )
            liked = True
        db.commit()

        likes = db.execute(
            "SELECT COUNT(*) FROM message_likes WHERE message_id = ?",
            (numeric_id,),
        ).fetchone()[0]

        return jsonify(liked=liked, likes=likes)

    return app


app = create_app()


def detect_lan_ip():
    """尽量拿到本机在局域网里的地址，用于打印分享链接。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            # 不会真的发包，只是让系统选出默认出口网卡。
            probe.connect(("8.8.8.8", 80))
            return probe.getsockname()[0]
    except OSError:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def main():
    parser = argparse.ArgumentParser(description="班级树洞")
    parser.add_argument(
        "--host",
        default=os.environ.get("TREEHOLE_HOST", "0.0.0.0"),
        help="监听地址，0.0.0.0 表示允许同一局域网内的设备访问（默认）",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("TREEHOLE_PORT", "3000")),
        help="监听端口，默认 3000",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="开启调试模式（只建议本机使用，共享给他人时不要开）",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)

    local_only = args.host in {"127.0.0.1", "localhost"}
    lan_ip = detect_lan_ip()

    if args.debug and not local_only:
        print("提示：共享到局域网时已自动关闭 debug 模式，避免暴露调试器。")

    print("=" * 56)
    if local_only:
        print("  树洞已启动（仅本机可访问）")
        print(f"  本机访问：http://127.0.0.1:{args.port}")
    else:
        print("  树洞已启动（同一局域网内的设备都可以访问）")
        print(f"  本机访问：http://127.0.0.1:{args.port}")
        print(f"  分享给手机/同学：http://{lan_ip}:{args.port}")
        print("  提示：手机需要和这台电脑连同一个 Wi-Fi；")
        print("        第一次启动如果弹出防火墙提示，请选“允许访问”。")
    print("=" * 56)

    # 共享给局域网时默认关闭 debug，避免把调试器暴露出去。
    # threaded=True：每个请求单独线程，避免一个长连接（隧道/轮询）把整个服务卡住。
    app.run(
        host=args.host,
        port=args.port,
        debug=args.debug and local_only,
        threaded=True,
    )


if __name__ == "__main__":
    main()
