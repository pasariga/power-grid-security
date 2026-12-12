# Power Grid Security

[![CI](https://github.com/pasariga/power-grid-security/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/pasariga/power-grid-security/actions/workflows/ci.yml)

[简体中文](README.zh-CN.md) · [Latest release](https://github.com/pasariga/power-grid-security/releases/latest) · [Benchmark methodology](docs/benchmarking.md)

A power grid communication security simulation platform featuring five-tuple whitelist filtering, multiple packet-matching algorithms, anomaly detection, and reproducible performance benchmarking.

Explore how exact-match access control behaves on synthetic communication between a dispatch center, substations and monitoring devices. A record passes when its normalized source IP, destination IP, source port, destination port and transport protocol exactly match an enabled rule. Invalid records and unmatched tuples are denied by default.

![Security overview after replaying the 100,000-record synthetic dataset](docs/images/01-overview.png)

## Features

- Compare sequential scan, full-tuple hashing and a five-level index under the same policy semantics.
- Create, edit, enable, disable, search and delete rules. Import and export CSV rules with validation and duplicate detection.
- Inspect the matched rule, lookup steps and elapsed time for a single record. Replay a CSV against a fixed policy version and page through the persisted results.
- Detect bursts with a sliding window that groups by source IP and decision. View authorized and denied bursts independently of the whitelist outcome.
- Explore traffic, decision and anomaly distributions in Vue and ECharts. Query SQLite-backed logs and export benchmark results.

| Policy management | Single-record decision |
| --- | --- |
| ![Searchable whitelist and policy controls](docs/images/02-whitelist.png) | ![An authorized record with a visible index lookup path](docs/images/03-packet-allowed.png) |
| **Batch replay** | **Anomaly alerts** |
| ![Progress, decisions and paginated records from a CSV replay](docs/images/05-batch-results.png) | ![Authorized and denied bursts in the anomaly log](docs/images/06-alerts.png) |

## Quick start

**Download a release.** Extract the [runtime package](https://github.com/pasariga/power-grid-security/releases/latest). It includes the built frontend, source code and full synthetic dataset. Install Python 3.12. Node.js is needed to build the frontend from source or after changing it.

**Run from source.** Use Python 3.12, Node.js 22 or later, and npm. The launcher creates a project-local virtual environment, installs dependencies and builds the frontend on first use. It reuses those files on subsequent starts.

```sh
git clone https://github.com/pasariga/power-grid-security.git
cd power-grid-security
python3 scripts/manage.py start
```

On Windows, double-click `启动平台.cmd` or run `python scripts/manage.py start`. Open [the loopback dashboard](http://127.0.0.1:8765/) and import `data/packets.csv` under **批量报文检测**. The source repository includes 2,000 example records. A fresh SQLite database starts with the corresponding 100 rules. To stop, run `python3 scripts/manage.py stop` or open `停止平台.cmd` on Windows.

The interactive dashboard was tested on Windows 11. [GitHub Actions](https://github.com/pasariga/power-grid-security/actions/workflows/ci.yml) passed Pytest, the frontend build and a loopback startup check on Windows, Ubuntu and macOS.

## Architecture

![Vue and ECharts send loopback requests to FastAPI, which dispatches requests to versioned matching, anomaly detection and SQLite persistence; benchmarks run independently](docs/images/architecture.png)

FastAPI serves the compiled Vue application and the local API. Rule edits build all three indexes from the same enabled-rule snapshot and publish it after the SQLite transaction commits. A background worker replays CSV records in bounded batches using the version captured on submission. The benchmark runner measures lookup in a separate process. The performance page reads its saved JSON and CSV.

| Algorithm | Design | Lookup | Extra space |
| --- | --- | --- | --- |
| Sequential | Scan enabled tuples in rule order and return the first exact hit | O(1) for a first-entry hit, O(n) worst case | O(1) beyond the shared rule sequence |
| Hash | Map the complete normalized tuple to a rule ID | O(1) on average, O(n) worst case | O(n) |
| Multi-level | Look up protocol → destination IP → source IP → destination port → source port | Up to five dictionary lookups. Worst-case collisions can make lookup O(n) | O(n) worst case, with shared prefixes |

The sequential scan is useful as an interpretable baseline and can be competitive for small or front-loaded lists. Hashing favors exact lookup with one dictionary. The multi-level index makes decision paths explicit, exits early on missing branches and shares storage across common prefixes. Its additional dictionary lookups and per-node cost matter in practice. See the [matching diagram](docs/images/algorithms.png) and [index diagram](docs/images/hierarchy.png).

## Dataset and measured results

| Reference workload | Measured result |
| --- | ---: |
| Synthetic records replayed | 100,000 |
| Allowed / denied | 72,500 / 27,500 |
| Burst alerts | 100 (50 authorized, 50 denied) |
| Filter / alert label mismatches | 0 / 0 |
| Python tests | 27 passed |
| Benchmark scenarios | 14, with 42 aggregate rows and 126 timed runs |
| Lookup correctness and cross-algorithm agreement in those scenarios | 100% |

The reference run used Windows 11, Python 3.12.10, an Intel Core i7-13650HX and seed `20261212`. With 10,000 rules and 100,000 tuples at 72.5% hits, median lookup times were **33,483.14 ms** (sequential), **23.47 ms** (hash) and **68.90 ms** (multi-level). Hashing was fastest across these measured workloads. At 1,000 rules in the prefix-sharing comparison, retained memory for the multi-level index dropped from 800,048 B with distributed addresses to 49,952 B with concentrated addresses. [Aggregate CSV](results/benchmark.csv) · [Per-run CSV](results/benchmark-runs.csv) · [Lookup timing chart](docs/images/performance.png)

[![Performance page with throughput and P95 latency](docs/images/07-benchmark.png)](docs/benchmarking.md)

To regenerate the full dataset or rerun the tests and benchmark:

```sh
python3 scripts/manage.py dataset --count 100000 --rules 100 --seed 20261212 --output data/full
python3 scripts/manage.py test
python3 scripts/manage.py benchmark --repeats 3 --seed 20261212
```

The timing comparison uses pre-normalized tuples, warms up each matcher and rotates the run order. Throughput and mean latency come from median batch time. P95 is measured separately. The [methodology](docs/benchmarking.md) documents all cases, index timing, memory accounting and dataset labels.

## Scope

Power Grid Security simulates policy decisions on synthetic user-space records. It has no real grid connectivity, network packet interception, industrial protocol session handling, or industrial cryptographic authentication. The fixed burst threshold and the results of these scenarios characterize the tested conditions.

## License

Original code, synthetic data and project-generated diagrams are available under the [MIT License](LICENSE). Included third-party libraries and icons retain their [licenses and notices](THIRD_PARTY_NOTICES.md).
