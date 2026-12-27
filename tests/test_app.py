import os
import shutil
import sqlite3
import sys
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import create_app, normalize_province  # noqa: E402


class TreeHoleApiTestCase(unittest.TestCase):
    def setUp(self):
        # 临时数据库放在项目目录内，避免受系统临时目录权限限制。
        # 注意不要用 tempfile.mkdtemp：它在本机 Windows 上创建的目录 ACL
        # 连当前用户都无法访问，SQLite 会报 "unable to open database file"。
        self._temp_dir = PROJECT_DIR / "tests" / f"_tmp_{uuid.uuid4().hex}"
        self._temp_dir.mkdir(parents=True)
        self.db_path = str(self._temp_dir / "test_treehole.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "PROVINCE_RESOLVER": self.resolve_fake_province,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self._temp_dir, ignore_errors=True)

    # ---------- 辅助方法 ----------

    def add_message(self, content="今天天气不错"):
        response = self.client.post("/api/messages", json={"content": content})
        self.assertEqual(response.status_code, 201)
        return response.get_json()

    def add_comment(self, message_id, content="说得对"):
        response = self.client.post(
            f"/api/messages/{message_id}/comments", json={"content": content}
        )
        self.assertEqual(response.status_code, 201)
        return response.get_json()

    def get_messages(self, client_id=None):
        url = "/api/messages"
        if client_id:
            url = f"{url}?client_id={client_id}"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def toggle_like(self, message_id, client_id="browser-a"):
        return self.client.post(
            f"/api/messages/{message_id}/like", json={"client_id": client_id}
        )

    def count_rows(self, table):
        with closing(sqlite3.connect(self.db_path)) as db:
            return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    @staticmethod
    def resolve_fake_province(ip):
        # 测试环境不访问外部定位接口，用固定映射代替。
        fake = {
            "127.0.0.1": "本地",
            "::1": "本地",
            "1.2.3.4": "浙江",
            "5.6.7.8": "广东省",
            "8.8.8.8": "美国",
        }
        return fake.get(ip, "")

    # ---------- 页面 ----------

    def test_index_page_is_served(self):
        with self.client.get("/") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("班级树洞", response.get_data(as_text=True))

    # ---------- 留言增删查 ----------

    def test_empty_message_list(self):
        self.assertEqual(self.get_messages(), [])

    def test_create_and_list_messages_newest_first(self):
        first = self.add_message("第一条")
        second = self.add_message("第二条")

        self.assertEqual(first["likes"], 0)
        self.assertFalse(first["liked"])
        self.assertEqual(first["comments"], [])

        messages = self.get_messages()
        self.assertEqual([m["id"] for m in messages], [second["id"], first["id"]])
        self.assertEqual(messages[0]["content"], "第二条")
        self.assertIn("time", messages[0])

    def test_create_message_trims_content(self):
        message = self.add_message("  带空格的内容  ")
        self.assertEqual(message["content"], "带空格的内容")

    def test_create_message_rejects_invalid_input(self):
        invalid_payloads = [
            {},
            {"content": ""},
            {"content": "   "},
            {"content": 123},
            {"content": ["不是字符串"]},
            {"content": "长" * 201},
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                response = self.client.post("/api/messages", json=payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.get_json())

        response = self.client.post(
            "/api/messages", data="不是 JSON", content_type="text/plain"
        )
        self.assertEqual(response.status_code, 400)

    def test_delete_message(self):
        message = self.add_message()

        response = self.client.delete(f"/api/messages/{message['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"success": True})
        self.assertEqual(self.get_messages(), [])

    def test_delete_missing_message_returns_404(self):
        for message_id in (999, "abc"):
            with self.subTest(message_id=message_id):
                response = self.client.delete(f"/api/messages/{message_id}")
                self.assertEqual(response.status_code, 404)
                self.assertIn("error", response.get_json())

    # ---------- 留言 IP 与归属地 ----------

    def test_message_records_forwarded_ip_and_province(self):
        response = self.client.post(
            "/api/messages",
            json={"content": "来自广东的测试留言"},
            headers={"X-Forwarded-For": "5.6.7.8"},
        )
        self.assertEqual(response.status_code, 201)
        created = response.get_json()
        self.assertEqual(created["ip"], "5.6.7.8")
        self.assertEqual(created["province"], "广东")

        message = self.get_messages()[0]
        self.assertEqual(message["ip"], "5.6.7.8")
        self.assertEqual(message["province"], "广东")

    def test_forwarded_for_uses_rightmost_address(self):
        # 客户端伪造的左侧地址不应被采用，取最近代理追加的最右一项。
        response = self.client.post(
            "/api/messages",
            json={"content": "测试多级转发"},
            headers={"X-Forwarded-For": "1.2.3.4, 9.9.9.9, 8.8.8.8"},
        )
        self.assertEqual(response.status_code, 201)
        created = response.get_json()
        self.assertEqual(created["ip"], "8.8.8.8")
        self.assertEqual(created["province"], "美国")

    def test_forwarded_headers_ignored_for_non_local_peer(self):
        response = self.client.post(
            "/api/messages",
            json={"content": "直连请求"},
            headers={"X-Forwarded-For": "1.2.3.4"},
            environ_base={"REMOTE_ADDR": "8.8.8.8"},
        )
        self.assertEqual(response.status_code, 201)
        created = response.get_json()
        self.assertEqual(created["ip"], "8.8.8.8")
        self.assertEqual(created["province"], "美国")

    def test_local_request_without_forwarded_header(self):
        message = self.add_message("本机直接测试")
        self.assertEqual(message["ip"], "127.0.0.1")
        self.assertEqual(message["province"], "本地")

    def test_province_spelling_normalized(self):
        self.assertEqual(normalize_province("广东省"), "广东")
        self.assertEqual(normalize_province("北京市"), "北京")
        self.assertEqual(normalize_province("内蒙古自治区"), "内蒙古")
        self.assertEqual(normalize_province("广西壮族自治区"), "广西")
        self.assertEqual(normalize_province("香港特别行政区"), "香港")

    def test_legacy_database_gets_ip_columns(self):
        legacy_dir = self._temp_dir / "legacy"
        legacy_dir.mkdir()
        legacy_db = str(legacy_dir / "legacy.db")
        with closing(sqlite3.connect(legacy_db)) as db:
            db.execute(
                "CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "content TEXT NOT NULL, time TEXT NOT NULL)"
            )
            db.execute(
                "INSERT INTO messages (content, time) VALUES ('旧留言', '2026-01-01 00:00:00')"
            )
            db.commit()

        legacy_app = create_app(
            {
                "TESTING": True,
                "DATABASE": legacy_db,
                "PROVINCE_RESOLVER": self.resolve_fake_province,
            }
        )
        legacy_client = legacy_app.test_client()

        messages = legacy_client.get("/api/messages").get_json()
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["content"], "旧留言")
        self.assertEqual(messages[0]["ip"], "")
        self.assertEqual(messages[0]["province"], "")

        response = legacy_client.post(
            "/api/messages",
            json={"content": "迁移后的新留言"},
            headers={"X-Forwarded-For": "1.2.3.4"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["province"], "浙江")

    # ---------- 回复 ----------

    def test_create_comment_and_nested_in_message(self):
        message = self.add_message()
        comment = self.add_comment(message["id"], "这是一条回复")

        self.assertEqual(comment["content"], "这是一条回复")
        self.assertIn("time", comment)

        messages = self.get_messages()
        self.assertEqual(len(messages[0]["comments"]), 1)
        self.assertEqual(messages[0]["comments"][0]["content"], "这是一条回复")

    def test_comment_validation(self):
        message = self.add_message()

        response = self.client.post(
            f"/api/messages/{message['id']}/comments", json={"content": "  "}
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            f"/api/messages/{message['id']}/comments",
            json={"content": "长" * 201},
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/api/messages/999/comments", json={"content": "找不到留言"}
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            "/api/messages/abc/comments", json={"content": "非法 id"}
        )
        self.assertEqual(response.status_code, 404)

    def test_delete_comment(self):
        message = self.add_message()
        comment = self.add_comment(message["id"])

        response = self.client.delete(f"/api/comments/{comment['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"success": True})
        self.assertEqual(self.get_messages()[0]["comments"], [])

        response = self.client.delete(f"/api/comments/{comment['id']}")
        self.assertEqual(response.status_code, 404)

    def test_delete_message_cascades_comments_and_likes(self):
        message = self.add_message()
        self.add_comment(message["id"])
        self.assertEqual(self.toggle_like(message["id"]).status_code, 200)

        self.assertEqual(self.count_rows("comments"), 1)
        self.assertEqual(self.count_rows("message_likes"), 1)

        self.client.delete(f"/api/messages/{message['id']}")

        self.assertEqual(self.count_rows("comments"), 0)
        self.assertEqual(self.count_rows("message_likes"), 0)

    # ---------- 点赞 ----------

    def test_toggle_like(self):
        message = self.add_message()

        response = self.toggle_like(message["id"], client_id="browser-a")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"liked": True, "likes": 1})

        # 同一个浏览器重复点赞是取消点赞，而不是重复计数。
        response = self.toggle_like(message["id"], client_id="browser-a")
        self.assertEqual(response.get_json(), {"liked": False, "likes": 0})

        response = self.toggle_like(message["id"], client_id="browser-b")
        self.assertEqual(response.get_json(), {"liked": True, "likes": 1})

    def test_like_state_is_per_client(self):
        message = self.add_message()
        self.toggle_like(message["id"], client_id="browser-a")

        own_view = self.get_messages(client_id="browser-a")[0]
        other_view = self.get_messages(client_id="browser-b")[0]
        anonymous_view = self.get_messages()[0]

        self.assertEqual(own_view["likes"], 1)
        self.assertTrue(own_view["liked"])
        self.assertFalse(other_view["liked"])
        self.assertFalse(anonymous_view["liked"])

    def test_like_validation(self):
        message = self.add_message()

        response = self.client.post(
            f"/api/messages/{message['id']}/like", json={}
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            f"/api/messages/{message['id']}/like", json={"client_id": "x" * 65}
        )
        self.assertEqual(response.status_code, 400)

        response = self.toggle_like(999)
        self.assertEqual(response.status_code, 404)

        response = self.toggle_like("abc")
        self.assertEqual(response.status_code, 404)

    # ---------- 云端部署（Render）相关 ----------

    def test_trust_proxy_uses_forwarded_client_ip(self):
        proxy_app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(self._temp_dir / "proxy.db"),
                "PROVINCE_RESOLVER": self.resolve_fake_province,
                "TRUST_PROXY": True,
            }
        )
        proxy_client = proxy_app.test_client()

        response = proxy_client.post(
            "/api/messages",
            json={"content": "经过 Render 代理的留言"},
            headers={"X-Forwarded-For": "1.2.3.4"},
        )
        self.assertEqual(response.status_code, 201)
        created = response.get_json()
        self.assertEqual(created["ip"], "1.2.3.4")
        self.assertEqual(created["province"], "浙江")

    def test_database_path_from_environment(self):
        env_db = str(self._temp_dir / "env.db")
        with patch.dict(os.environ, {"TREEHOLE_DATABASE": env_db}):
            env_app = create_app(
                {
                    "TESTING": True,
                    "PROVINCE_RESOLVER": self.resolve_fake_province,
                }
            )
        env_client = env_app.test_client()
        self.assertEqual(env_client.get("/api/messages").status_code, 200)
        self.assertTrue(Path(env_db).exists())


if __name__ == "__main__":
    unittest.main()
