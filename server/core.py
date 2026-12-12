"""五元组规范化、白名单查找与事件窗口。"""
from collections import Counter, deque
from dataclasses import dataclass
from ipaddress import ip_address
from re import fullmatch
from types import MappingProxyType
from time import perf_counter_ns
from typing import Mapping

FIELDS = ("src_ip", "dst_ip", "src_port", "dst_port", "protocol")
LABELS = ("源 IP", "目的 IP", "源端口", "目的端口", "传输层协议")
ALGORITHMS = ("sequential", "hash", "hierarchical")
Key = tuple[str, str, int, int, str]
Entry = tuple[Key, int]


# 去除输入两端空白并规范 IP、端口和协议，拒绝无效字段。
def parse_key(data: Mapping) -> Key:
    addresses = []
    for field, label in zip(FIELDS[:2], LABELS[:2]):
        value = data.get(field)
        try:
            if not isinstance(value, str) or "%" in value:
                raise ValueError
            addresses.append(ip_address(value.strip()).compressed)
        except ValueError:
            raise ValueError(f"{label}地址无效") from None
    ports = []
    for field, label in zip(FIELDS[2:4], LABELS[2:4]):
        value = data.get(field)
        raw = str(value).strip()
        if not fullmatch(r"[0-9]{1,5}", raw) or not 1 <= int(raw) <= 65535:
            raise ValueError(f"{label}必须是 1–65535 的整数")
        ports.append(int(raw))
    protocol = str(data.get("protocol", "")).strip().upper()
    if protocol not in ("TCP", "UDP"):
        raise ValueError("传输层协议须为 TCP 或 UDP")
    return addresses[0], addresses[1], ports[0], ports[1], protocol


@dataclass(frozen=True, slots=True)
class Rule:
    id: int
    key: Key
    name: str
    scene: str
    enabled: bool = True

    def record(self):
        return dict(zip(FIELDS, self.key), id=self.id, name=self.name,
                    scene=self.scene, enabled=self.enabled)


class Sequential:
    __slots__ = ("entries",)

    def __init__(self, entries: tuple[Entry, ...]):
        self.entries = entries

    # 从规则首部扫描，首个命中即返回。
    def match(self, key: Key) -> int | None:
        for candidate, number in self.entries:
            if candidate == key:
                return number
        return None


class Hashed:
    __slots__ = ("index",)

    def __init__(self, entries: tuple[Entry, ...]):
        self.index = MappingProxyType(dict(entries))

    def match(self, key: Key) -> int | None:
        return self.index.get(key)


def freeze_tree(branch):
    return MappingProxyType({key: freeze_tree(value) if isinstance(value, dict) else value
                             for key, value in branch.items()})


class Hierarchical:
    __slots__ = ("index",)
    order = (4, 1, 0, 3, 2)

    def __init__(self, entries: tuple[Entry, ...]):
        index = {}
        # 协议 → 目的 IP → 源 IP → 目的端口 → 源端口。
        for (src, dst, sport, dport, protocol), number in entries:
            branch = index.setdefault(protocol, {}).setdefault(dst, {})
            branch.setdefault(src, {}).setdefault(dport, {})[sport] = number
        self.index = freeze_tree(index)

    def match(self, key: Key) -> int | None:
        src, dst, sport, dport, protocol = key
        branch = self.index.get(protocol)
        if branch is None:
            return None
        branch = branch.get(dst)
        if branch is None:
            return None
        branch = branch.get(src)
        if branch is None:
            return None
        branch = branch.get(dport)
        if branch is None:
            return None
        return branch.get(sport)


MATCHERS = dict(zip(ALGORITHMS, (Sequential, Hashed, Hierarchical)))


class Snapshot:
    # 新版本一次性构建全部索引，查询只读取本次获配的版本。
    def __init__(self, rules: list[Rule], version: int):
        self.version = version
        self.rules = MappingProxyType({rule.id: rule for rule in rules})
        self.entries = tuple((rule.key, rule.id) for rule in rules if rule.enabled)
        self.indexes = MappingProxyType({name: factory(self.entries)
                                         for name, factory in MATCHERS.items()})
        self.sources = frozenset(key[0] for key, _ in self.entries)
        self.destinations = frozenset(key[1] for key, _ in self.entries)
        self.endpoints = frozenset(key[:2] for key, _ in self.entries)
        self.flows = frozenset(key[:4] for key, _ in self.entries)

    def classify_miss(self, key: Key):
        if not self.entries:
            return "unclassified", "当前没有启用的允许规则"
        if key[0] not in self.sources:
            return "unauthorized_source", "启用规则中无此源地址"
        if key[1] not in self.destinations:
            return "unauthorized_destination", "启用规则中无此目的地址"
        if key[:4] in self.flows:
            return "protocol_mismatch", "地址和端口对应的规则使用其他传输层协议"
        if key[:2] in self.endpoints:
            return "invalid_port", "此地址对没有允许指定端口组合的规则"
        return "unclassified", "没有完整五元组匹配的启用规则"

    def explain(self, key: Key, algorithm: str, rule_id: int | None) -> list[str]:
        if algorithm == "sequential":
            compared = next((i for i, (_, number) in enumerate(self.entries, 1)
                             if number == rule_id), len(self.entries))
            return [f"按规则编号逐项比较完整五元组，共检查 {compared} 条",
                    f"在第 {compared} 项命中规则 #{rule_id}" if rule_id else "遍历完成，无完全匹配"]
        if algorithm == "hash":
            return [f"使用规范五元组作为字典键（启用索引 {len(self.entries)} 项）",
                    f"哈希键存在，命中规则 #{rule_id}" if rule_id else "哈希键不存在"]
        matcher = self.indexes["hierarchical"]
        branch = matcher.index
        steps = []
        for field in matcher.order:
            branch = branch.get(key[field])
            state = "存在" if branch is not None else "缺失，停止查找"
            steps.append(f"{LABELS[field]} {key[field]}，分支{state}")
            if branch is None:
                break
        return steps


def evaluate(snapshot: Snapshot, packet: Mapping, algorithm: str) -> dict:
    # 单条耗时覆盖规范化和核心查询，解释与持久化在计时之外。
    start = perf_counter_ns()
    try:
        key = parse_key(packet)
    except ValueError as error:
        return dict(key=None, rule_id=None, result="deny", anomaly="malformed",
                    reason=str(error), latency_ns=perf_counter_ns() - start)
    number = snapshot.indexes[algorithm].match(key)
    elapsed = perf_counter_ns() - start
    anomaly, reason = ("normal", "完整五元组命中启用规则") if number is not None else snapshot.classify_miss(key)
    return dict(key=key, rule_id=number, result="allow" if number is not None else "deny",
                anomaly=anomaly, reason=reason, latency_ns=elapsed)


class RateWindow:
    """按源地址与放行结果分组，统计 (t-window, t]。"""
    def __init__(self, window_seconds=5, threshold=20):
        self.window_seconds = window_seconds
        self.threshold = threshold
        self.events = deque()
        self.counts = Counter()
        self.last_time = -float("inf")

    # 每条记录最多入队、出队一次，跨越阈值时触发一次合并告警。
    def observe(self, timestamp: float, identifier: tuple[str, str]) -> tuple[int, bool]:
        if timestamp < self.last_time:
            raise ValueError("事件时间早于先前已观测报文")
        self.last_time = timestamp
        boundary = timestamp - self.window_seconds
        while self.events and self.events[0][0] <= boundary:
            _, expired = self.events.popleft()
            self.counts[expired] -= 1
            if self.counts[expired] == 0:
                del self.counts[expired]
        self.events.append((timestamp, identifier))
        self.counts[identifier] += 1
        count = self.counts[identifier]
        return count, count == self.threshold
