"""SQLite 与版本化策略，写请求遵循事务提交后发布快照的顺序。"""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from threading import RLock

from .core import FIELDS, Rule, Snapshot, parse_key
from .dataset import make_rules, DEFAULT_RULES, DEFAULT_SEED

SCHEMA = """
CREATE TABLE IF NOT EXISTS policy_meta (id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER);
CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, scene TEXT NOT NULL,
    src_ip TEXT NOT NULL, dst_ip TEXT NOT NULL, src_port INTEGER NOT NULL,
    dst_port INTEGER NOT NULL, protocol TEXT NOT NULL, enabled INTEGER NOT NULL,
    UNIQUE(src_ip,dst_ip,src_port,dst_port,protocol)
);
CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY, filename TEXT NOT NULL, status TEXT NOT NULL,
    processed INTEGER DEFAULT 0, total INTEGER DEFAULT 0, allowed INTEGER DEFAULT 0,
    denied INTEGER DEFAULT 0, alerts INTEGER DEFAULT 0, elapsed_ms REAL DEFAULT 0,
    algorithm TEXT NOT NULL, version INTEGER NOT NULL, error TEXT, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY, packet_id TEXT NOT NULL, timestamp TEXT NOT NULL,
    src_ip TEXT, dst_ip TEXT, src_port INTEGER, dst_port INTEGER, protocol TEXT,
    length INTEGER, scene TEXT, anomaly TEXT NOT NULL, result TEXT NOT NULL,
    reason TEXT, latency_ns INTEGER, expected TEXT, expected_alert TEXT, alert TEXT,
    rule_id INTEGER, version INTEGER NOT NULL, batch_id TEXT, algorithm TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS logs_batch ON logs(batch_id,id DESC);
CREATE INDEX IF NOT EXISTS logs_time ON logs(timestamp);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, src_ip TEXT NOT NULL,
    dst_ip TEXT NOT NULL, protocol TEXT NOT NULL, result TEXT NOT NULL,
    kind TEXT NOT NULL, count INTEGER NOT NULL, window_seconds INTEGER NOT NULL, batch_id TEXT
);
CREATE INDEX IF NOT EXISTS alerts_batch ON alerts(batch_id,id DESC);
"""
LOG_COLUMNS = ("packet_id", "timestamp", *FIELDS, "length", "scene", "anomaly", "result",
               "reason", "latency_ns", "expected", "expected_alert", "alert", "rule_id",
               "version", "batch_id", "algorithm")
ALERT_COLUMNS = ("timestamp", "src_ip", "dst_ip", "protocol", "result", "kind", "count",
                 "window_seconds", "batch_id")


def insert_records(conn, table, columns, records):
    placeholders = ",".join(f":{field}" for field in columns)
    return conn.executemany(f"INSERT INTO {table}({','.join(columns)}) VALUES({placeholders})", records)


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            conn.execute("""UPDATE batches SET status='failed', error='运行服务中断，已提交的分批日志保留'
                            WHERE status IN ('running','queued')""")

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def page(self, table, conditions, params, page, page_size):
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self.connection() as conn:
            conn.execute("BEGIN")
            total = conn.execute(f"SELECT COUNT(*) FROM {table}{where}", params).fetchone()[0]
            rows = conn.execute(f"SELECT * FROM {table}{where} ORDER BY id DESC LIMIT ? OFFSET ?",
                                (*params, page_size, (page - 1) * page_size)).fetchall()
        return dict(items=[dict(row) for row in rows], total=total, page=page, page_size=page_size)


def read_policy(conn) -> list[Rule]:
    return [Rule(row["id"], tuple(row[field] for field in FIELDS), row["name"],
                 row["scene"], bool(row["enabled"]))
            for row in conn.execute("SELECT * FROM rules ORDER BY id")]


def parse_rule(data):
    key = parse_key(data)
    name = data.get("name")
    scene = data.get("scene", "")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise ValueError("规则名称须为 1–80 个字符")
    if not isinstance(scene, str) or len(scene.strip()) > 80:
        raise ValueError("通信场景不能超过 80 个字符")
    enabled = str(data.get("enabled", True)).strip().lower()
    if enabled not in ("1", "0", "true", "false"):
        raise ValueError("启用字段须为 true、false、1 或 0")
    return name.strip(), scene.strip(), *key, enabled in ("1", "true")


ADD_RULE = """INSERT INTO rules(name,scene,src_ip,dst_ip,src_port,dst_port,protocol,enabled)
              VALUES(?,?,?,?,?,?,?,?)"""
UPDATE_RULE = """UPDATE rules SET name=?,scene=?,src_ip=?,dst_ip=?,src_port=?,
                 dst_port=?,protocol=?,enabled=? WHERE id=?"""


class Policies:
    def __init__(self, db: Database, initial_rules: list[Rule] | None = None):
        self.db = db
        self.lock = RLock()
        with db.connection() as conn:
            version = conn.execute("SELECT version FROM policy_meta WHERE id=1").fetchone()
            if version is None:
                seed_rules = make_rules(DEFAULT_RULES, DEFAULT_SEED) if initial_rules is None else initial_rules
                conn.executemany(ADD_RULE, (parse_rule(rule.record()) for rule in seed_rules))
                conn.execute("INSERT INTO policy_meta(id,version) VALUES(1,1)")
                version = (1,)
            self._snapshot = Snapshot(read_policy(conn), version[0])

    def capture(self) -> Snapshot:
        with self.lock:
            return self._snapshot

    def change(self, method: str, values, rule_id=None):
        with self.lock:
            try:
                with self.db.connection() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    if rule_id is not None and rule_id not in self._snapshot.rules:
                        raise LookupError("策略不存在")
                    new_id = rule_id
                    if method == "add":
                        new_id = conn.execute(ADD_RULE, values).lastrowid
                    elif method == "edit":
                        conn.execute(UPDATE_RULE, (*values, rule_id))
                    elif method == "delete":
                        conn.execute("DELETE FROM rules WHERE id=?", (rule_id,))
                    elif method == "import":
                        conn.executemany(ADD_RULE, values)
                    else:
                        raise ValueError("不支持的策略操作")
                    version = self._snapshot.version + 1
                    snapshot = Snapshot(read_policy(conn), version)
                    conn.execute("UPDATE policy_meta SET version=? WHERE id=1", (version,))
            except sqlite3.IntegrityError as error:
                if error.sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE":
                    raise FileExistsError("五元组已存在，包括已停用的规则") from error
                raise
            self._snapshot = snapshot
            return snapshot, new_id
