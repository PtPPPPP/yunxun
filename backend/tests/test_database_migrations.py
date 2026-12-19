import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.app.core.database import SCHEMA_VERSION, init_db, migrate_schema
from backend.tests.helpers import make_settings


class DatabaseMigrationTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "migration.db"
        self.patcher = patch("backend.app.core.database.get_settings", return_value=make_settings(self.db_path))
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        self.temp_dir.cleanup()

    def test_empty_database_reaches_current_version_without_ai_objects(self) -> None:
        init_db()
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            user_columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
        self.assertTrue(
            {"users", "auth_tokens", "tool_records", "plots", "plot_seasons", "farm_records", "farm_tasks"} <= tables
        )
        self.assertFalse(
            {"chat_sessions", "chat_messages", "idempotency_requests", "user_model_credentials"} & tables
        )
        self.assertNotIn("preferred_model", user_columns)

    def test_repeated_startup_does_not_reapply_migration(self) -> None:
        init_db()
        init_db()
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(migrate_schema(conn)[1], [])

    def test_v5_database_drops_ai_tables_and_model_preference(self) -> None:
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.executescript("""
            CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
              display_name TEXT NOT NULL, preferred_model TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE auth_tokens (token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE chat_sessions (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, title TEXT NOT NULL,
              feature TEXT NOT NULL DEFAULT 'chat', model_name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE chat_messages (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, role TEXT NOT NULL,
              content TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE idempotency_requests (owner_id TEXT NOT NULL, key_hash TEXT NOT NULL,
              request_fingerprint TEXT NOT NULL, status TEXT NOT NULL, lease_id TEXT NOT NULL, response_status INTEGER,
              response_body TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, expires_at TEXT NOT NULL,
              PRIMARY KEY(owner_id, key_hash));
            CREATE TABLE tool_records (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, kind TEXT NOT NULL,
              crop TEXT NOT NULL, payload TEXT, result TEXT NOT NULL, mode TEXT NOT NULL, created_at TEXT NOT NULL);
            INSERT INTO users VALUES ('u','name','hash','Name','model','now','now');
            INSERT INTO chat_sessions VALUES ('s','u','标题','chat','model','now','now');
            INSERT INTO chat_messages VALUES ('m','s','user','你好','now');
            PRAGMA user_version = 5;
            """)
        init_db()
        with closing(sqlite3.connect(self.db_path)) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            user_columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
            users = conn.execute("SELECT id, display_name FROM users").fetchall()
        self.assertFalse({"chat_sessions", "chat_messages", "idempotency_requests"} & tables)
        self.assertNotIn("preferred_model", user_columns)
        self.assertEqual(users, [("u", "Name")])

    def test_legacy_data_is_preserved_but_plain_tokens_are_invalidated(self) -> None:
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.executescript("""
            CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
              display_name TEXT NOT NULL, preferred_model TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE auth_tokens (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at TEXT NOT NULL, created_at TEXT NOT NULL);
            INSERT INTO users VALUES ('u','name','hash','Name','model','now','now');
            INSERT INTO auth_tokens VALUES ('raw-token','u','later','now');
            """)
        init_db()
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM auth_tokens").fetchone()[0], 0)

    def test_current_version_missing_season_flag_repairs_once(self) -> None:
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(migrate_schema(conn), (0, ["v1_baseline"]))
            conn.execute("ALTER TABLE plot_seasons DROP COLUMN is_demo")
            self.assertEqual(migrate_schema(conn), (SCHEMA_VERSION, ["v2_legacy_cleanup"]))
            self.assertIn("is_demo", {row[1] for row in conn.execute("PRAGMA table_info(plot_seasons)")})
            self.assertEqual(migrate_schema(conn), (SCHEMA_VERSION, []))

    def test_index_failure_rolls_back_crop_conversion_and_can_retry(self) -> None:
        with closing(sqlite3.connect(self.db_path)) as conn:
            migrate_schema(conn)
            conn.executescript("""
                ALTER TABLE plots ADD COLUMN crop TEXT;
                ALTER TABLE plots ADD COLUMN planted_on TEXT;
                INSERT INTO users (id,username,password_hash,display_name,created_at,updated_at)
                    VALUES ('u','farmer','hash','农户','now','now');
                INSERT INTO plots (id,user_id,name,area_mu,soil_type,irrigation,created_at,updated_at,crop,planted_on)
                    VALUES ('p','u','东田',2,'壤土','井灌','now','now',' 水稻 ','2025-05-01');
                INSERT INTO farm_records (id,user_id,plot_id,kind,happened_on,created_at)
                    VALUES ('r','u','p','播种','2025-05-01','now');
                DROP INDEX idx_plots_user_updated;
                PRAGMA user_version=8;
            """)

            def deny_index(action, name, _table, _database, _trigger):
                if action == sqlite3.SQLITE_CREATE_INDEX and name == "idx_plots_user_updated":
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            conn.set_authorizer(deny_index)
            try:
                with self.assertRaises(sqlite3.DatabaseError):
                    migrate_schema(conn)
            finally:
                conn.set_authorizer(None)

            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 8)
            self.assertEqual(conn.execute("SELECT crop, planted_on FROM plots").fetchall(), [(" 水稻 ", "2025-05-01")])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM plot_seasons").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT season_id FROM farm_records").fetchone(), (None,))

            self.assertEqual(migrate_schema(conn), (8, ["v2_legacy_cleanup"]))
            self.assertEqual(migrate_schema(conn), (SCHEMA_VERSION, []))
            season_id, crop = conn.execute("SELECT id, crop FROM plot_seasons").fetchone()
            self.assertEqual(crop, "水稻")
            self.assertEqual(conn.execute("SELECT season_id FROM farm_records").fetchone(), (season_id,))

    def test_unsupported_versions_are_reported_without_modifying_the_database(self) -> None:
        with closing(sqlite3.connect(":memory:")) as conn:
            for version in (13, SCHEMA_VERSION - 1, SCHEMA_VERSION + 1):
                with self.subTest(version=version):
                    conn.execute(f"PRAGMA user_version = {version}")
                    with self.assertRaisesRegex(sqlite3.DatabaseError, f"不支持数据库 Schema 版本 {version}。"):
                        migrate_schema(conn)
                    self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], version)
                    self.assertEqual(conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
