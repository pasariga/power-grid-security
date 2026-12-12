"""CSV 导入、实时检测与批任务写入。"""
import csv
from datetime import datetime, timezone
import logging
from pathlib import Path
from time import perf_counter
from typing import Mapping

from .core import FIELDS, RateWindow, Snapshot, evaluate
from .storage import ALERT_COLUMNS, LOG_COLUMNS, insert_records

logger = logging.getLogger(__name__)
CHUNK = 1000


def event_time(value=None) -> datetime:
    if value:
        event = datetime.fromisoformat(value)
        if event.tzinfo is None:
            event = event.astimezone()
        return event.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def utc_string(event):
    return event.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def short_text(value, limit=120):
    return str(value)[:limit] if value is not None else ""


def packet_record(snapshot: Snapshot, packet: Mapping, algorithm: str,
                  detector: RateWindow, batch_id=None, fallback_id="手动"):
    raw_time = packet.get("timestamp")
    fault = None
    try:
        event = event_time(raw_time)
    except (ValueError, OverflowError):
        event = event_time()
        fault = "时间戳须为有效的 ISO 8601 时间"
    length = packet.get("length")
    parsed_length = None
    if length not in (None, ""):
        try:
            parsed_length = int(length)
            if isinstance(length, (bool, float)) or not 1 <= parsed_length <= 65535:
                raise ValueError
        except (ValueError, TypeError):
            parsed_length = None
            fault = fault or "报文长度须为 1–65535 的整数"
    if None in packet or any(packet.get(field) is None for field in FIELDS):
        fault = fault or "此行列数与表头不一致，或缺少五元组字段"
    if fault:
        decision = dict(key=None, rule_id=None, result="deny", anomaly="malformed",
                        reason=fault, latency_ns=0)
    else:
        decision = evaluate(snapshot, packet, algorithm)
    key = decision.pop("key")
    fields = dict(zip(FIELDS, key)) if key else {
        field: short_text(packet.get(field)) for field in FIELDS
    }
    row = dict(fields, **decision, packet_id=short_text(packet.get("packet_id") or fallback_id),
               timestamp=utc_string(event), length=parsed_length, scene=short_text(packet.get("scene")),
               expected=short_text(packet.get("expected_result"), 20) or None,
               expected_alert=short_text(packet.get("expected_alert"), 30) or None,
               alert=None, version=snapshot.version, batch_id=batch_id, algorithm=algorithm)
    if not row["scene"] and row["rule_id"] is not None:
        row["scene"] = snapshot.rules[row["rule_id"]].scene
    alert = None
    if key and (raw_time or batch_id is None):
        try:
            count, crossing = detector.observe(event.timestamp(), (key[0], row["result"]))
        except ValueError:
            row["reason"] += "；时间戳逆序，未纳入频率统计"
        else:
            if count >= detector.threshold and row["result"] == "allow":
                row["anomaly"] = "high_frequency"
            if crossing:
                kind = "burst_allowed" if row["result"] == "allow" else "burst_denied"
                row["alert"] = kind
                alert = dict(timestamp=row["timestamp"], src_ip=key[0], dst_ip=key[1],
                             protocol=key[4], result=row["result"], kind=kind, count=count,
                             window_seconds=detector.window_seconds, batch_id=batch_id)
    return row, alert, key


def csv_rows(handle, required):
    reader = csv.DictReader(handle, strict=True)
    fields = reader.fieldnames
    if fields is None or len(set(fields)) != len(fields) or not set(required).issubset(fields):
        raise ValueError("CSV 表头缺失、重复或未包含所需字段：" + "、".join(required))
    return reader


def process_batch(db, path: Path, batch_id: str, snapshot: Snapshot, algorithm: str):
    start = perf_counter()
    detector = RateWindow()
    with db.connection() as conn:
        conn.execute("UPDATE batches SET status='running' WHERE id=?", (batch_id,))
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            total = sum(1 for _ in csv_rows(handle, FIELDS))
            if not total:
                raise ValueError("CSV 没有报文记录")
            with db.connection() as conn:
                conn.execute("UPDATE batches SET total=? WHERE id=?", (total, batch_id))
            handle.seek(0)
            logs, alarms = [], []
            allowed, alerts = 0, 0
            for processed, packet in enumerate(csv_rows(handle, FIELDS), 1):
                row, alert, _ = packet_record(snapshot, packet, algorithm, detector, batch_id,
                                               f"CSV-{processed}")
                allowed += row["result"] == "allow"
                logs.append(row)
                if alert:
                    alarms.append(alert)
                    alerts += 1
                if len(logs) == CHUNK or processed == total:
                    with db.connection() as conn:
                        insert_records(conn, "logs", LOG_COLUMNS, logs)
                        insert_records(conn, "alerts", ALERT_COLUMNS, alarms)
                        conn.execute("""UPDATE batches SET processed=?,allowed=?,denied=?,alerts=?,
                                      elapsed_ms=?,status=? WHERE id=?""",
                                     (processed, allowed, processed - allowed, alerts,
                                      (perf_counter() - start) * 1000,
                                      "complete" if processed == total else "running", batch_id))
                    logs.clear()
                    alarms.clear()
    except (UnicodeError, csv.Error, ValueError) as error:
        with db.connection() as conn:
            conn.execute("UPDATE batches SET status='failed',error=? WHERE id=?",
                         (f"CSV 处理失败：{error}", batch_id))
    except Exception:
        logger.exception("批任务 %s 失败", batch_id)
        with db.connection() as conn:
            conn.execute("UPDATE batches SET status='failed',error=? WHERE id=?",
                         ("批任务失败，详见本机运行日志", batch_id))
    finally:
        path.unlink(missing_ok=True)
