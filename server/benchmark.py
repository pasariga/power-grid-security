"""独立于 API、SQLite 和界面的匹配基准，输出测量值及逐轮样本。"""
import argparse
import csv
from dataclasses import dataclass
from datetime import datetime
import gc
import json
import os
from pathlib import Path
import platform
from random import Random
from statistics import median
from time import perf_counter_ns
import tracemalloc

from .core import ALGORITHMS, MATCHERS
from .dataset import DEFAULT_SEED, make_rules


@dataclass(frozen=True)
class Case:
    suite: str
    scenario: str
    rules: int
    packets: int
    hit_rate: float


CASES = [
    *(Case("rules", "mixed", count, 100_000, 0.725) for count in (10, 100, 1000, 5000, 10000)),
    *(Case("volume", "mixed", 1000, count, 0.725) for count in (10_000, 50_000)),
    Case("access", "front", 1000, 20_000, 1),
    Case("access", "tail", 1000, 20_000, 1),
    Case("access", "miss", 1000, 20_000, 0),
    Case("access", "mixed", 1000, 20_000, 0.20),
    Case("access", "mixed", 1000, 20_000, 0.95),
    Case("distribution", "uniform", 1000, 20_000, 0.725),
    Case("distribution", "concentrated", 1000, 20_000, 0.725),
]


def inputs(case, entries, seed):
    # 规则来自生成器。已知规则直接指定规则编号，未授权源保证不存在。
    rng = Random(seed)
    count = round(case.packets * case.hit_rate)
    if case.scenario == "front":
        candidates = [entries[0]]
    elif case.scenario == "tail":
        candidates = [entries[-1]]
    else:
        candidates = entries
    data = [rng.choice(candidates) for _ in range(count)]
    for _ in range(case.packets - count):
        key, _ = rng.choice(entries)
        data.append((("198.18.0.1", *key[1:]), None))
    rng.shuffle(data)
    return tuple(key for key, _ in data), [expected for _, expected in data]


def benchmark_pass(matcher, stream):
    # 只计已规范五元组的查找及收集结果，完整输出用于逐项校验。
    match = matcher.match
    start = perf_counter_ns()
    output = [match(key) for key in stream]
    return perf_counter_ns() - start, output


def latency_p95(matcher, stream):
    match = matcher.match
    samples = []
    for key in stream:
        start = perf_counter_ns()
        match(key)
        samples.append(perf_counter_ns() - start)
    samples.sort()
    return samples[(len(samples) * 95 + 99) // 100 - 1]


def extra_memory(factory, entries):
    gc.collect()
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    matcher = factory(entries)
    allocated = tracemalloc.get_traced_memory()[0] - before
    tracemalloc.stop()
    del matcher
    return allocated


def compare_case(case, seed, repeats):
    entries = tuple((rule.key, rule.id) for rule in make_rules(case.rules, seed, case.scenario == "concentrated"))
    stream, expected = inputs(case, entries, seed)
    owners, elapsed, build, updates, agreement = {}, {}, {}, {}, {}
    original_key, original_id = entries[0]
    new_key = "198.18.0.2", *original_key[1:]
    for name, factory in MATCHERS.items():
        owners[name] = factory(entries)
        elapsed[name], build[name], updates[name] = [], [], []
        benchmark_pass(owners[name], stream[: min(len(stream), 1600)])

    for repeat in range(repeats):
        names = ALGORITHMS[repeat % len(ALGORITHMS):] + ALGORITHMS[:repeat % len(ALGORITHMS)]
        for name in names:
            factory = MATCHERS[name]
            start = perf_counter_ns()
            matcher = factory(entries)
            build[name].append(perf_counter_ns() - start)
            start = perf_counter_ns()
            changed = ((new_key, original_id),) + entries[1:]
            after = factory(changed)
            updates[name].append(perf_counter_ns() - start)
            update_correct = (matcher.match(original_key) == original_id
                              and matcher.match(new_key) is None
                              and after.match(original_key) is None
                              and after.match(new_key) == original_id
                              and all(after.match(key) == number for key, number in entries[1:]))
            if not update_correct:
                raise AssertionError(f"更新前后匹配错误：{case} {name}")
            duration, output = benchmark_pass(matcher, stream)
            elapsed[name].append(duration)
            if output != expected:
                raise AssertionError(f"匹配输出与生成标签不一致：{case} {name}")
            agreement[name] = output

    rows, samples = [], []
    baseline = agreement["sequential"]
    for name, factory in MATCHERS.items():
        duration = median(elapsed[name])
        accuracy = sum(actual == target for actual, target in zip(agreement[name], expected)) / case.packets
        same = sum(actual == other for actual, other in zip(agreement[name], baseline)) / case.packets
        p95_ns = latency_p95(owners[name], stream)
        rows.append(dict(suite=case.suite, scenario=case.scenario, rules=case.rules,
                         packets=case.packets, hit_rate=case.hit_rate, algorithm=name,
                         total_ms=duration / 1e6, mean_us=duration / case.packets / 1e3,
                         p95_us=p95_ns / 1e3, pps=case.packets * 1e9 / duration,
                         build_ms=median(build[name]) / 1e6, update_ms=median(updates[name]) / 1e6,
                         memory_bytes=extra_memory(factory, entries),
                         accuracy=accuracy, agreement=same, update_correct=True))
        for i, (timed, built, updated) in enumerate(zip(elapsed[name], build[name], updates[name]), 1):
            samples.append(dict(suite=case.suite, scenario=case.scenario, rules=case.rules,
                                packets=case.packets, hit_rate=case.hit_rate, algorithm=name,
                                repeat=i, lookup_ns=timed, build_ns=built, update_ns=updated))
    return rows, samples


def processor():
    if os.name == "nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    return platform.processor() or platform.machine()


def save_csv(path, rows):
    temp = path.with_suffix(".csv.tmp")
    with temp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)


def run(output, repeats, seed):
    rows, samples = [], []
    environment = dict(os=platform.platform(), python=platform.python_version(), cpu=processor(),
                       logical_processors=os.cpu_count(), seed=seed, repeats=repeats,
                       measured_at=datetime.now().astimezone().isoformat(timespec="seconds"))
    for case in CASES:
        print(f"{case.suite:12s} {case.scenario:12s} rules={case.rules:5d} packets={case.packets:6d} "
              f"hit={case.hit_rate:6.1%}", flush=True)
        measured, repetition = compare_case(case, seed, repeats)
        rows.extend(measured)
        samples.extend(repetition)
        print("  " + " ".join(f"{row['algorithm']}={row['total_ms']:.3f} ms" for row in measured), flush=True)
    output.mkdir(parents=True, exist_ok=True)
    save_csv(output / "benchmark.csv", rows)
    save_csv(output / "benchmark-runs.csv", samples)
    temp = output / "benchmark.json.tmp"
    temp.write_text(json.dumps({"environment": environment, "rows": rows}, indent=2), encoding="utf-8")
    temp.replace(output / "benchmark.json")
    print(f"Saved {len(rows)} aggregate rows and {len(samples)} timed repetitions.", flush=True)


def main():
    parser = argparse.ArgumentParser(description="运行三种五元组匹配算法的独立性能测试")
    parser.add_argument("--output", type=Path, default=Path("results"))
    parser.add_argument("--repeats", type=int, default=3, choices=range(1, 11))
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    run(args.output, args.repeats, args.seed)


if __name__ == "__main__":
    main()
