# Reproducing the benchmarks

The retained [aggregate table](../results/benchmark.csv) and [run samples](../results/benchmark-runs.csv) are from Windows 11 (build 26300), Python 3.12.10 and a 20-logical-processor Intel Core i7-13650HX. The dataset seed is `20261212`. Times characterize this implementation and workload. The application loads the same [JSON results](../results/benchmark.json).

## Inputs

The application dataset uses IEC 60870-5-104, Modbus TCP, DNP3 and SNMP service ports as scenario context. Each row is a synthetic record. Protocol is the TCP or UDP transport value. The generator chooses known allowed tuples or mutates individual fields and independently verifies membership. Separate columns encode expected whitelist decisions and whether the burst first crossed the alert threshold.

| Reference input class | Records | Expected allowed | Expected denied |
| --- | ---: | ---: | ---: |
| Normal traffic | 70,000 | 70,000 | 0 |
| Unauthorized source | 8,000 | 0 | 8,000 |
| Unauthorized destination | 5,000 | 0 | 5,000 |
| Invalid port combination | 6,000 | 0 | 6,000 |
| Transport mismatch | 4,000 | 0 | 4,000 |
| Bursts | 5,000 | 2,500 | 2,500 |
| Malformed records | 2,000 | 0 | 2,000 |

The detector counts by source address and whitelist decision over the previous five seconds. The 20th matching group record raises one alert. Further records suppress duplicate alerts until the group falls below the threshold. A missing or out-of-order batch timestamp skips rate accounting for that record. CSVs are processed in file order.

Generate the 100,000-row dataset and matching rules with `python3 -m server.dataset --count 100000 --rules 100 --seed 20261212 --output data/full`. Use `data/full/packets.csv` with the starter 100-rule policy. For larger rule sets, the same-seed rule files share a stable prefix. Import only additional rules into an installation that already has part of that prefix. The repository's 2,000-row example has 1,450 allowed, 550 denied and two threshold crossings.

## Scenarios

| Suite | Rules | Records | Cases |
| --- | ---: | ---: | --- |
| Rule scaling | 10, 100, 1,000, 5,000, 10,000 | 100,000 | 72.5% hits in each case |
| Volume scaling | 1,000 | 10,000 and 50,000 | 72.5% hits; reuse the 100,000-record scaling case for comparison |
| Access pattern | 1,000 | 20,000 | First hit, last hit, all miss, 20% random hits, 95% random hits |
| Index shape | 1,000 | 20,000 | 72.5% hits with distributed addresses or a common address prefix |

The benchmark constructs pre-normalized tuples separately from application CSV replay, including synthetic misses known to lack an authorized source. The benchmark matches rule IDs and checks each against the generated reference. The first- and last-hit workloads repeatedly target their respective entries. With concentrated addresses the transport and address branches can be shared.

## Measurement

- Each algorithm warms up on up to 1,600 records. Three timed batches rotate matcher order. Batch time includes collecting returned rule IDs. It excludes tuple parsing, database operations, logging, HTTP and rendering.
- Mean latency divides the median batch time by packet count. Throughput divides packet count by the same median. P95 comes from an independent per-record run and includes clock overhead for each lookup.
- Build time measures constructing an index over shared parsed rules. Update time measures replacing one key and constructing a fresh index, followed by separate correctness checks. It does not include SQLite transaction latency.
- The retained-memory figure is the difference in live allocations measured by Python `tracemalloc` across index construction. It omits input storage and temporary peak allocations.
- Accuracy compares each returned rule ID, or miss, to the generated reference. Agreement compares the algorithms' results to the sequential baseline. Both were 100% in all 14 cases.

Run `python3 -m server.benchmark --seed 20261212 --repeats 3 --output results/reproduced` on an idle machine. These runs are opt-in and take several minutes in the largest sequential cases. The main results and new output directory can be compared without overwriting the released record.

## Reference validation

The 100,000-row browser-driven replay produced 72,500 allowed, 27,500 denied and 100 window alerts. The persisted whitelist decisions and threshold crossings were checked against every CSV row. The [summary](../results/validation.json) records the observed totals without machine-local details. The dashboard overview can also include single-record requests, depending on how it was used before replay.
