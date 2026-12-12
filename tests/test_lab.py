"""验证默认拒绝、动态策略、一致性以及 CSV 与告警关键路径。"""
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import json
from threading import Event
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from server import api
from server.core import ALGORITHMS, FIELDS, RateWindow, Rule, Snapshot, evaluate, parse_key
from server.dataset import PACKET_COLUMNS, RULE_COLUMNS, generate, make_rules, packets
from server.processing import packet_record, process_batch

RULE = make_rules(1, 42)[0]
PACKET = dict(zip(FIELDS, RULE.key))
POLICY = RULE.record()


def csv_bytes(rows, header):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=header, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def upload(client, route, content, algorithm=None):
    kwargs = {"data": {"algorithm": algorithm}} if algorithm else {}
    return client.post(route, files={"file": ("test.csv", content, "text/csv")}, **kwargs)


def wait_batch(client, identifier):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        row = client.get(f"/api/batches/{identifier}").json()
        if row["status"] in {"complete", "failed"}:
            return row
        sleep(0.02)
    pytest.fail("批处理到达测试超时")


@pytest.fixture
def client(tmp_path):
    with TestClient(api.create_app(tmp_path, initial_rules=[RULE])) as client:
        yield client


@pytest.mark.parametrize("algorithm", ALGORITHMS)
def test_exact_match_and_empty_whitelist(algorithm):
    assert evaluate(Snapshot([RULE], 1), PACKET, algorithm)["rule_id"] == RULE.id
    empty = evaluate(Snapshot([], 1), PACKET, algorithm)
    assert empty["result"] == "deny" and empty["rule_id"] is None


@pytest.mark.parametrize(("field", "changed", "category"), [
    ("src_ip", "172.30.1.2", "unauthorized_source"),
    ("dst_ip", "172.30.1.2", "unauthorized_destination"),
    ("src_port", 1, "invalid_port"),
    ("dst_port", 1, "invalid_port"),
    ("protocol", "UDP", "protocol_mismatch"),
])
def test_miss_on_each_field(field, changed, category):
    snapshot = Snapshot([RULE], 1)
    for algorithm in ALGORITHMS:
        decision = evaluate(snapshot, PACKET | {field: changed}, algorithm)
        assert decision["result"] == "deny" and decision["anomaly"] == category


@pytest.mark.parametrize(("field", "bad"), [
    ("src_ip", "300.40.0.1"), ("dst_ip", "10.0.0.0/24"), ("src_ip", "fe80::1%2"),
    ("src_port", "0"), ("dst_port", "65536"), ("src_port", True), ("dst_port", 50.5),
    ("protocol", "Modbus"), ("src_port", "１"),
])
def test_validation(field, bad):
    with pytest.raises(ValueError):
        parse_key(PACKET | {field: bad})


def test_normalization():
    key = parse_key(PACKET | {"src_ip": " 2001:0DB8:0::01 ", "protocol": " tcp ", "src_port": "00001"})
    assert key == ("2001:db8::1", *RULE.key[1:2], 1, *RULE.key[3:])


def test_api_single_result_logs_and_default_deny(client):
    allowed = client.post("/api/check", json={"packet": PACKET, "algorithm": "hierarchical"}).json()
    assert allowed["result"] == "allow" and len(allowed["trace"]) == 5
    assert allowed["rule"]["id"] == RULE.id and allowed["latency_ns"] > 0
    malformed = client.post("/api/check", json={"packet": PACKET | {"src_ip": "invalid"}}).json()
    assert malformed["anomaly"] == "malformed" and malformed["result"] == "deny"
    logs = client.get("/api/logs", params={"result": "deny", "protocol": "TCP", "anomaly": "malformed"}).json()
    assert logs["total"] == 1 and logs["items"][0]["id"] == malformed["id"]
    assert client.get("/api/logs", params={"start": "yesterday"}).status_code == 422
    totals = client.get("/api/summary").json()
    assert [totals[key] for key in ("processed", "allowed", "denied", "rate", "rules")] == [2, 1, 1, .5, 1]


def test_policy_add_duplicate_edit_disable_enable_delete(client):
    assert client.post("/api/rules", json=POLICY).status_code == 409
    assert client.post("/api/rules", json=POLICY | {"src_port": 0}).status_code == 422
    new_packet = PACKET | {"src_port": 9000}
    created = client.post("/api/rules", json=POLICY | new_packet | {"name": "新增验证规则"})
    assert created.status_code == 201
    number = created.json()["id"]
    path = f"/api/rules/{number}"
    assert client.get("/api/rules", params={"q": "新增验证", "enabled": True}).json()["total"] == 1
    edited_packet = new_packet | {"dst_port": 9001}

    def decisions(packet, expected):
        for algorithm in ALGORITHMS:
            assert client.post("/api/check", json={"packet": packet, "algorithm": algorithm}).json()["result"] == expected

    decisions(new_packet, "allow")
    assert client.put(path, json=POLICY | edited_packet).status_code == 200
    decisions(new_packet, "deny")
    decisions(edited_packet, "allow")
    assert client.put(path, json=POLICY | edited_packet | {"enabled": False}).status_code == 200
    decisions(edited_packet, "deny")
    assert client.post("/api/rules", json=POLICY | edited_packet).status_code == 409
    assert client.put(path, json=POLICY | edited_packet).status_code == 200
    decisions(edited_packet, "allow")
    deleted = client.delete(path)
    assert deleted.status_code == 200 and deleted.json()["version"] == 6
    decisions(edited_packet, "deny")
    assert client.delete(path).status_code == 404


def test_duplicate_concurrent_requests(client):
    wanted = POLICY | {"src_port": 31987}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = pool.map(lambda _: client.post("/api/rules", json=wanted).status_code, range(2))
        assert sorted(responses) == [201, 409]
    assert client.get("/api/summary").json()["version"] == 2


def test_policy_csv_atomic_and_round_trip(client):
    export = client.get("/api/rules/export")
    assert export.status_code == 200 and export.content.startswith(bytes((239, 187, 191)))
    assert upload(client, "/api/rules/import", export.content).status_code == 409
    new = POLICY | {"src_port": 30303, "name": "测试策略"}
    rejected = csv_bytes([new, POLICY], RULE_COLUMNS)
    assert upload(client, "/api/rules/import", rejected).status_code == 409
    assert client.get("/api/rules", params={"q": "测试策略"}).json()["total"] == 0
    assert upload(client, "/api/rules/import", b"other,header\nx,y").status_code == 422
    success = upload(client, "/api/rules/import", csv_bytes([new], RULE_COLUMNS))
    assert success.json() == {"imported": 1, "version": 2}
    data = list(csv.DictReader(io.StringIO(client.get("/api/rules/export").content.decode("utf-8-sig"))))
    assert len(data) == 2 and data[-1]["src_port"] == "30303"
    special = client.post("/api/rules", json=new | {"src_port": 30304, "name": "=验证标签", "scene": "'例子"}).json()
    exported = list(csv.DictReader(io.StringIO(client.get("/api/rules/export").content.decode("utf-8-sig"))))
    assert exported[-1]["name"] == "'=验证标签" and exported[-1]["scene"] == "''例子"
    assert client.delete(f"/api/rules/{special['id']}").status_code == 200
    assert upload(client, "/api/rules/import", csv_bytes([exported[-1]], RULE_COLUMNS)).status_code == 201
    restored = client.get("/api/rules", params={"q": "=验证标签"}).json()["items"][0]
    assert restored["name"] == "=验证标签" and restored["scene"] == "'例子"


def test_rate_window_half_open_rearm_and_split():
    detector = RateWindow(window_seconds=5, threshold=3)
    allowed = ("10.1.1.1", "allow")
    denied = ("10.1.1.1", "deny")
    assert detector.observe(0, allowed) == (1, False)
    assert detector.observe(1, allowed) == (2, False)
    assert detector.observe(2, allowed) == (3, True)
    assert detector.observe(2, denied) == (1, False)
    assert detector.observe(3, allowed) == (4, False)
    assert detector.observe(5, allowed) == (4, False)
    assert detector.observe(12, allowed) == (1, False)
    assert detector.observe(12, allowed) == (2, False)
    assert detector.observe(12, allowed) == (3, True)
    with pytest.raises(ValueError):
        detector.observe(11, allowed)


def test_dataset_reproducibility_and_consistency(tmp_path):
    for name in ("a", "b"):
        generate(tmp_path / name, 1000, 25, 72)
    for name in ("rules.csv", "packets.csv", "dataset.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    metadata = json.loads((tmp_path / "a" / "dataset.json").read_text())
    assert sum(metadata["distribution"].values()) == 1000
    rules = make_rules(25, 72)
    snapshot = Snapshot(rules, 1)
    detectors = {algorithm: RateWindow() for algorithm in ALGORITHMS}
    for item in packets(2300, rules, 72):
        checked = []
        for algorithm in ALGORITHMS:
            actual, _, _ = packet_record(snapshot, item, algorithm, detectors[algorithm])
            assert actual["result"] == item["expected_result"]
            assert (actual["alert"] or "") == item["expected_alert"]
            checked.append((actual["result"], actual["rule_id"], actual["alert"]))
        assert checked[0] == checked[1] == checked[2]


def test_batch_with_success_failed_header_and_filters(client):
    rows = list(packets(1600, [RULE], 42))
    received = upload(client, "/api/batches", csv_bytes(rows, PACKET_COLUMNS), "hash")
    assert received.status_code == 202
    finished = wait_batch(client, received.json()["id"])
    assert finished["status"] == "complete" and finished["processed"] == 1600 and finished["alerts"] == 2
    assert sum(entry["count"] for entry in finished["categories"]) == 1600
    alert_page = client.get("/api/alerts", params={"batch_id": finished["id"], "result": "allow"}).json()
    assert alert_page["total"] == 1
    assert alert_page["items"][0]["kind"] == "burst_allowed"
    logs = client.get("/api/logs", params={"batch_id": finished["id"], "page": 2, "page_size": 3}).json()
    assert logs["total"] == 1600 and len(logs["items"]) == 3
    assert all(entry["result"] == entry["expected"] for entry in logs["items"])
    bad = upload(client, "/api/batches", b"bad,header\n1,2")
    assert wait_batch(client, bad.json()["id"])["status"] == "failed"


def test_batch_snapshot_and_restart(tmp_path, monkeypatch):
    allowed_to_run = Event()

    def delayed(*args):
        assert allowed_to_run.wait(5)
        process_batch(*args)

    monkeypatch.setattr(api, "process_batch", delayed)
    with TestClient(api.create_app(tmp_path, initial_rules=[RULE])) as client:
        submitted = upload(client, "/api/batches", csv_bytes([PACKET], FIELDS), "sequential").json()
        disabled = client.put("/api/rules/1", json=POLICY | {"enabled": False})
        allowed_to_run.set()
        assert disabled.status_code == 200
        finished = wait_batch(client, submitted["id"])
        assert finished["allowed"] == 1 and finished["version"] == 1
        assert client.post("/api/check", json={"packet": PACKET}).json()["result"] == "deny"
    with TestClient(api.create_app(tmp_path, initial_rules=[RULE])) as restarted:
        assert restarted.get("/api/summary").json()["version"] == 2
        assert restarted.get("/api/summary").json()["processed"] == 2


def test_foreign_origin_cannot_change_policy(client):
    result = client.post("/api/rules", json=POLICY | {"src_port": 100},
                         headers={"Origin": "https://unrelated.invalid"})
    assert result.status_code == 403
