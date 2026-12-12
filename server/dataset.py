"""可复现的用户态通信记录和配套策略。"""
import argparse
import csv
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from random import Random

from .core import FIELDS, Rule

DEFAULT_SEED = 20261212
DEFAULT_RULES = 100
DEFAULT_COUNT = 100_000
RULE_COLUMNS = ("name", "scene", *FIELDS, "enabled")
PACKET_COLUMNS = ("packet_id", "timestamp", *FIELDS, "length", "scene",
                  "anomaly_type", "expected_result", "expected_alert")
SCENES = (
    ("调度主站至变电站", 2404, "TCP", "IEC 60870-5-104"),
    ("站内设备状态采集", 502, "TCP", "Modbus TCP"),
    ("电力遥测上送", 20000, "TCP", "DNP3"),
    ("工业设备监控", 502, "TCP", "Modbus TCP"),
    ("安全管理遥测", 161, "UDP", "SNMP"),
)
DISTRIBUTION = (
    ("normal", 70), ("unauthorized_source", 8), ("unauthorized_destination", 5),
    ("invalid_port", 6), ("protocol_mismatch", 4), ("high_frequency", 5),
    ("malformed", 2),
)


# 场景按确定顺序轮换，端口由种子和序号决定，源地址分配保证唯一。
def make_rules(count: int, seed: int, concentrated=False) -> list[Rule]:
    if not 1 <= count <= 50_000:
        raise ValueError("生成策略数须在 1–50000 之间")
    rng = Random(seed)
    rules = []
    for i in range(count):
        scene, port, protocol, application = SCENES[i % len(SCENES)]
        if concentrated:
            src, dst = "10.40.0.1", "10.60.0.1"
            sport = 10000 + i
        else:
            src = f"10.40.{i // 250}.{1 + i % 250}"
            dst = f"10.60.{(i // 230) % 256}.{1 + i % 230}"
            sport = 49152 + rng.randrange(16_384)
        rules.append(Rule(i + 1, (src, dst, sport, port, protocol),
                          f"{application} 通信 {i + 1:04d}", scene))
    return rules


def write_rules(path: Path, rules: list[Rule]):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RULE_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rule.record() for rule in rules)


# 用固定次序分配尾数，保证小规模样本的总数也精确等于配置值。
def quotas(count):
    quotas_by_type = {category: count * percentage // 100 for category, percentage in DISTRIBUTION}
    remainder = count - sum(quotas_by_type.values())
    ranked = sorted(DISTRIBUTION, key=lambda item: -(count * item[1] % 100))
    for category, _ in ranked[:remainder]:
        quotas_by_type[category] += 1
    return quotas_by_type


def mutated(key, category, rng):
    src, dst, sport, dport, protocol = key
    if category == "unauthorized_source":
        src = f"172.20.{rng.randrange(256)}.{rng.randrange(1, 255)}"
    elif category == "unauthorized_destination":
        dst = f"172.21.{rng.randrange(256)}.{rng.randrange(1, 255)}"
    elif category == "invalid_port":
        dport = rng.randrange(30000, 35000)
    elif category == "protocol_mismatch":
        protocol = "UDP" if protocol == "TCP" else "TCP"
    elif category == "malformed":
        src = "300.40.0.1"
    return src, dst, sport, dport, protocol


# 按普通记录与高频突发块随机交错，五元组预期来自生成语义和独立成员校验。
def packets(count: int, rules: list[Rule], seed: int):
    rng = Random(seed)
    counts = quotas(count)
    allowed_keys = {rule.key for rule in rules if rule.enabled}
    blocks = [(category, 1) for category, amount in counts.items()
              if category != "high_frequency" for _ in range(amount)]
    bursts, tail = divmod(counts["high_frequency"], 50)
    blocks.extend([("high_frequency", 50)] * bursts)
    if tail:
        blocks.append(("high_frequency", tail))
    rng.shuffle(blocks)
    clock = datetime(2026, 12, 1, 8, tzinfo=timezone(timedelta(hours=8)))
    number = 0
    burst_number = 0
    for category, size in blocks:
        rule = rng.choice(rules)
        if category == "high_frequency":
            burst_number += 1
            clock += timedelta(seconds=6)
            allow = burst_number % 2 == 1
            key = rule.key if allow else (f"172.22.{burst_number // 250 % 256}.{1 + burst_number % 250}", *rule.key[1:])
        else:
            allow = category == "normal"
            key = mutated(rule.key, category, rng)
        if (key in allowed_keys) != allow:
            raise ValueError(f"生成记录与预期规则语义冲突：{category}")
        for offset in range(size):
            number += 1
            # 基流间隔 300 ms，任何五秒窗口最多 17 条，杜绝非设计告警。
            clock += timedelta(milliseconds=25 if category == "high_frequency" else 300)
            expected_alert = ("burst_allowed" if allow else "burst_denied") if offset == 19 else ""
            yield dict(zip(FIELDS, key), packet_id=f"P{number:06d}",
                       timestamp=clock.isoformat(timespec="milliseconds"),
                       length=rng.randrange(64, 1201), scene=rule.scene,
                       anomaly_type=category, expected_result="allow" if allow else "deny",
                       expected_alert=expected_alert)
        if category == "high_frequency":
            clock += timedelta(seconds=6)


def generate(output: Path, count: int, rule_count: int, seed: int):
    if not 1 <= count <= 1_000_000:
        raise ValueError("报文条数须在 1–1000000 之间")
    rules = make_rules(rule_count, seed)
    output.mkdir(parents=True, exist_ok=True)
    write_rules(output / "rules.csv", rules)
    filters, alerts = Counter(), Counter()
    with (output / "packets.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PACKET_COLUMNS)
        writer.writeheader()
        for row in packets(count, rules, seed):
            writer.writerow(row)
            filters[row["expected_result"]] += 1
            if row["expected_alert"]:
                alerts[row["expected_alert"]] += 1
    meta = dict(seed=seed, rules=rule_count, packets=count, distribution=quotas(count),
                expected_filter=dict(filters), expected_alert=dict(alerts))
    (output / "dataset.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def main():
    parser = argparse.ArgumentParser(description="生成配套的合成电力通信 CSV")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    parser.add_argument("--rules", type=int, default=DEFAULT_RULES)
    parser.add_argument("--output", type=Path, default=Path("data"))
    args = parser.parse_args()
    print(json.dumps(generate(args.output, args.count, args.rules, args.seed), indent=2))


if __name__ == "__main__":
    main()
