"""FastAPI 在回环地址提供用户态实验界面及 API。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import csv
import io
import json
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .core import FIELDS, RateWindow
from .dataset import RULE_COLUMNS
from .processing import csv_rows, event_time, packet_record, process_batch, utc_string
from .storage import ALERT_COLUMNS, LOG_COLUMNS, Database, Policies, insert_records, parse_rule

ROOT = Path(__file__).resolve().parents[1]
Algorithm = Literal["sequential", "hash", "hierarchical"]
Protocol = Literal["TCP", "UDP"]
Result = Literal["allow", "deny"]
CSV_ESCAPED_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "'")


class Check(BaseModel):
    algorithm: Algorithm = "hash"
    packet: dict


def filter_criteria(table, batch_id, q, start, end, protocol, result, anomaly):
    conditions, params = [], []
    for column, value in (("batch_id", batch_id), ("protocol", protocol), ("result", result),
                          ("kind" if table == "alerts" else "anomaly", anomaly)):
        if value:
            conditions.append(f"{column}=?")
            params.append(value)
    if q:
        ip_criteria = "(instr(src_ip,?)>0 OR instr(dst_ip,?)>0"
        if table == "logs":
            ip_criteria += " OR instr(packet_id,?)>0"
        conditions.append(ip_criteria + ")")
        params.extend([q.strip()] * (3 if table == "logs" else 2))
    try:
        bounds = [utc_string(event_time(value)) if value else None for value in (start, end)]
    except (ValueError, OverflowError):
        raise HTTPException(422, "时间筛选需要 ISO 8601 格式") from None
    if all(bounds) and bounds[0] > bounds[1]:
        raise HTTPException(422, "开始时间不能晚于结束时间")
    for operation, value in zip((">=", "<="), bounds):
        if value:
            conditions.append(f"timestamp{operation}?")
            params.append(value)
    return conditions, params


def csv_response(name, columns, rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        cells = {key: "'" + value if isinstance(value, str) and value.startswith(CSV_ESCAPED_PREFIXES)
                 else value for key, value in row.items()}
        writer.writerow(cells)
    return Response(stream.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def downloadable(path, filename, media_type="text/csv"):
    if not path.is_file():
        raise HTTPException(404, "文件尚未生成")
    return FileResponse(path, filename=filename, media_type=media_type)


def create_app(runtime=None, initial_rules=None, root=ROOT):
    runtime = Path(runtime or root / "runtime")
    static = root / "web" / "dist"

    @asynccontextmanager
    async def lifespan(app):
        app.state.db = Database(runtime / "lab.sqlite3")
        app.state.policies = Policies(app.state.db, initial_rules)
        app.state.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="csv")
        app.state.detector = RateWindow()
        app.state.live_lock = Lock()
        app.state.queue_lock = Lock()
        (runtime / "uploads").mkdir(exist_ok=True)
        for upload in (runtime / "uploads").glob("*.upload"):
            upload.unlink()
        try:
            yield
        finally:
            app.state.executor.shutdown(wait=True)

    app = FastAPI(title="Power Grid Security API", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.middleware("http")
    async def local_mutations(request: Request, call_next):
        origin = request.headers.get("origin")
        host = request.headers.get("host")
        proxy_origin = origin in {"http://localhost:5173", "http://127.0.0.1:5173"}
        if request.method in {"PUT", "POST", "DELETE"} and origin and origin != f"http://{host}" and not proxy_origin:
            return JSONResponse({"detail": "写操作须来自本机平台"}, status_code=403)
        return await call_next(request)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/rules")
    def list_rules(q: str = "", protocol: Protocol | None = None, enabled: bool | None = None,
                   page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
        rules = list(app.state.policies.capture().rules.values())
        keyword = q.strip().lower()
        matched = [rule.record() for rule in rules
                   if (not protocol or rule.key[4] == protocol)
                   and (enabled is None or rule.enabled == enabled)
                   and (not keyword or keyword in f"{rule.name} {rule.scene} {' '.join(map(str, rule.key))}".lower())]
        start = (page - 1) * page_size
        return dict(items=matched[start:start + page_size], total=len(matched),
                    page=page, page_size=page_size)

    def change(method, data=None, rule_id=None):
        try:
            values = parse_rule(data) if data is not None else None
            snapshot, result_id = app.state.policies.change(method, values, rule_id)
        except FileExistsError as error:
            raise HTTPException(409, str(error)) from error
        except LookupError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if method == "delete":
            return dict(deleted=rule_id, version=snapshot.version)
        return snapshot.rules[result_id].record() | {"version": snapshot.version}

    @app.post("/api/rules", status_code=201)
    def add_rule(data: dict):
        return change("add", data)

    @app.put("/api/rules/{rule_id}")
    def edit_rule(rule_id: int, data: dict):
        return change("edit", data, rule_id)

    @app.delete("/api/rules/{rule_id}")
    def delete_rule(rule_id: int):
        return change("delete", rule_id=rule_id)

    @app.get("/api/rules/export")
    def export_rules():
        snapshot = app.state.policies.capture()
        rows = (rule.record() for rule in snapshot.rules.values())
        return csv_response("whitelist.csv", RULE_COLUMNS, rows)

    @app.post("/api/rules/import", status_code=201)
    def import_rules(file: UploadFile = File(...)):
        if file.size is not None and file.size > 8 * 1024 * 1024:
            raise HTTPException(413, "策略 CSV 不能超过 8 MiB")
        try:
            raw = file.file.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise HTTPException(413, "策略 CSV 不能超过 8 MiB")
            rows = csv_rows(io.StringIO(raw.decode("utf-8-sig"), newline=""), ("name", *FIELDS))
            values = []
            for index, row in enumerate(rows, 2):
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"第 {index} 行列数与表头不一致")
                for column in ("name", "scene"):
                    value = row.get(column, "")
                    if value.startswith("'") and value[1:].startswith(CSV_ESCAPED_PREFIXES):
                        row[column] = value[1:]
                try:
                    values.append(parse_rule(row))
                except ValueError as error:
                    raise ValueError(f"第 {index} 行 {error}") from error
            if not values:
                raise ValueError("CSV 没有策略记录")
            snapshot, _ = app.state.policies.change("import", values)
        except FileExistsError as error:
            raise HTTPException(409, str(error)) from error
        except (UnicodeError, csv.Error, ValueError) as error:
            raise HTTPException(422, str(error)) from error
        return dict(imported=len(values), version=snapshot.version)

    @app.get("/api/presets")
    def presets():
        snapshot = app.state.policies.capture()
        if snapshot.entries:
            key = snapshot.entries[0][0]
            normal = [{"label": "合法报文", "packet": dict(zip(FIELDS, key))}]
        else:
            key = ("10.40.0.1", "10.60.0.1", 50000, 2404, "TCP")
            normal = []
        deny_ip = "172.31.255.254"
        suffix = 0
        while deny_ip in snapshot.sources:
            deny_ip = f"fd00::{suffix:x}"
            suffix += 1
        deny = dict(zip(FIELDS, (deny_ip, *key[1:])))
        malformed = dict(zip(FIELDS, ("300.1.1.1", *key[1:])))
        return [*normal, {"label": "未授权源地址", "packet": deny},
                {"label": "格式错误", "packet": malformed}]

    @app.post("/api/check")
    def check(data: Check):
        snapshot = app.state.policies.capture()
        with app.state.live_lock:
            packet = {field: data.packet.get(field) for field in FIELDS}
            row, alert, key = packet_record(snapshot, packet, data.algorithm, app.state.detector)
            with app.state.db.connection() as conn:
                insert_records(conn, "logs", LOG_COLUMNS, [row])
                row["id"] = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                if alert:
                    insert_records(conn, "alerts", ALERT_COLUMNS, [alert])
        row["rule"] = snapshot.rules[row["rule_id"]].record() if row["rule_id"] else None
        row["trace"] = snapshot.explain(key, data.algorithm, row["rule_id"]) if key else [row["reason"]]
        return row

    @app.post("/api/batches", status_code=202)
    def queue_batch(file: UploadFile = File(...), algorithm: Algorithm = Form("hash")):
        limit = 160 * 1024 * 1024
        if file.size is not None and file.size > limit:
            raise HTTPException(413, "报文 CSV 不能超过 160 MiB")
        snapshot = app.state.policies.capture()
        batch_id = uuid4().hex[:16]
        path = runtime / "uploads" / f"{batch_id}.upload"
        try:
            with path.open("xb") as copied:
                total_bytes = 0
                while chunk := file.file.read(1024 * 1024):
                    total_bytes += len(chunk)
                    if total_bytes > limit:
                        raise HTTPException(413, "报文 CSV 不能超过 160 MiB")
                    copied.write(chunk)
            filename = (file.filename or "packets.csv").replace("\\", "/").rsplit("/", 1)[-1][:120]
            db = app.state.db
            with app.state.queue_lock:
                with db.connection() as conn:
                    queued = conn.execute("SELECT COUNT(*) FROM batches WHERE status IN ('queued','running')").fetchone()[0]
                    if queued >= 3:
                        raise HTTPException(429, "已有 3 个待处理或正在运行的批任务")
                    conn.execute("""INSERT INTO batches(id,filename,status,algorithm,version,created)
                                    VALUES(?,?,'queued',?,?,?)""",
                                 (batch_id, filename, algorithm, snapshot.version, utc_string(event_time())))
                app.state.executor.submit(process_batch, db, path, batch_id, snapshot, algorithm)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return batch_detail(batch_id)

    @app.get("/api/batches")
    def list_batches():
        with app.state.db.connection() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM batches ORDER BY created DESC,rowid DESC LIMIT 20")]

    @app.get("/api/batches/{batch_id}")
    def batch_detail(batch_id: str):
        with app.state.db.connection() as conn:
            conn.execute("BEGIN")
            row = conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
            if not row:
                raise HTTPException(404, "批任务不存在")
            categories = conn.execute("""SELECT anomaly AS name,COUNT(*) AS count FROM logs
                                      WHERE batch_id=? GROUP BY anomaly ORDER BY count DESC""",
                                      (batch_id,)).fetchall()
        return dict(row) | {"categories": list(map(dict, categories))}

    @app.get("/api/logs")
    def logs(batch_id: str = "", q: str = "", start: str = "", end: str = "",
             protocol: Protocol | None = None, result: Result | None = None, anomaly: str = "",
             page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
        conditions, params = filter_criteria("logs", batch_id, q, start, end, protocol, result, anomaly)
        return app.state.db.page("logs", conditions, params, page, page_size)

    @app.get("/api/alerts")
    def alerts(batch_id: str = "", q: str = "", start: str = "", end: str = "",
               protocol: Protocol | None = None, result: Result | None = None, anomaly: str = "",
               page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
        conditions, params = filter_criteria("alerts", batch_id, q, start, end, protocol, result, anomaly)
        return app.state.db.page("alerts", conditions, params, page, page_size)

    @app.get("/api/summary")
    def summary():
        snapshot = app.state.policies.capture()
        with app.state.db.connection() as conn:
            conn.execute("BEGIN")
            stats = conn.execute("""SELECT COUNT(*) AS processed, COUNT(*) FILTER(WHERE result='allow') AS allowed,
                                    COUNT(*) FILTER(WHERE result='deny') AS denied,
                                    COUNT(*) FILTER(WHERE anomaly<>'normal') AS anomalies,
                                    MIN(unixepoch(timestamp)) AS lo,MAX(unixepoch(timestamp)) AS hi FROM logs""").fetchone()
            alerts = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
            categories = conn.execute("""SELECT anomaly AS name,COUNT(*) AS count
                                      FROM logs WHERE anomaly<>'normal' GROUP BY anomaly ORDER BY count DESC""").fetchall()
            recent = conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 6").fetchall()
            latest = conn.execute("""SELECT id,filename FROM batches WHERE processed>0
                                  ORDER BY created DESC,rowid DESC LIMIT 1""").fetchone()
            trend_where = " WHERE batch_id=?" if latest else ""
            trend_params = (latest["id"],) if latest else ()
            lo, hi = conn.execute(f"SELECT MIN(unixepoch(timestamp)),MAX(unixepoch(timestamp)) FROM logs{trend_where}",
                                 trend_params).fetchone() if latest else (stats["lo"], stats["hi"])
            if lo is not None:
                width = max(60, (hi - lo + 23) // 23)
                buckets = conn.execute("""SELECT (unixepoch(timestamp)-?)/? AS bucket,
                                       COUNT(*) FILTER(WHERE result='allow') AS allowed,
                                       COUNT(*) FILTER(WHERE result='deny') AS denied
                                       FROM logs""" + trend_where + " GROUP BY bucket ORDER BY bucket",
                                       (lo, width, *trend_params)).fetchall()
            else:
                buckets = []
        trend = []
        if buckets:
            from datetime import datetime, timezone
            indexed = {row["bucket"]: row for row in buckets}
            for index in range(buckets[-1]["bucket"] + 1):
                counts = indexed.get(index, {"allowed": 0, "denied": 0})
                stamp = datetime.fromtimestamp(lo + index * width, timezone.utc)
                trend.append(dict(time=utc_string(stamp), allowed=counts["allowed"], denied=counts["denied"]))
        return dict(processed=stats["processed"], allowed=stats["allowed"], denied=stats["denied"],
                    rate=stats["allowed"] / stats["processed"] if stats["processed"] else 0,
                    rules=len(snapshot.rules), active_rules=len(snapshot.entries), alerts=alerts,
                    anomalies=stats["anomalies"], version=snapshot.version, trend=trend,
                    categories=list(map(dict, categories)), recent=list(map(dict, recent)),
                    trend_scope=latest["filename"] if latest else "全部实测记录")

    @app.get("/api/benchmark")
    def benchmark():
        path = root / "results" / "benchmark.json"
        if not path.is_file():
            return {"environment": {}, "rows": []}
        return json.loads(path.read_text(encoding="utf-8"))

    @app.get("/api/benchmark/export")
    def export_benchmark():
        return downloadable(root / "results" / "benchmark.csv", "benchmark.csv")

    @app.get("/api/sample/rules")
    def sample_rules():
        return downloadable(root / "data" / "rules.csv", "rules.csv")

    @app.get("/api/sample/packets")
    def sample_packets():
        return downloadable(root / "data" / "packets.csv", "packets.csv")

    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True), name="web")
    return app


app = create_app()
