# 电力通信安全与报文过滤平台

[![CI](https://github.com/pasariga/power-grid-security/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/pasariga/power-grid-security/actions/workflows/ci.yml)

[English](README.md) · [下载最新版本](https://github.com/pasariga/power-grid-security/releases/latest) · [性能评估方法](docs/benchmarking.md)

Power Grid Security 面向电力通信安全、访问控制算法验证和可复现性能评估。平台模拟调度主站、变电站和监控设备之间的通信。只有源 IP、目的 IP、源端口、目的端口、传输层协议五项全部匹配一条已启用规则时，系统才允许该记录。格式错误和未命中记录默认拒绝。

![重放 100,000 条合成报文后的安全态势总览](docs/images/01-overview.png)

## 主要功能

- 在相同策略语义下比较顺序扫描、五元组哈希和多级索引。
- 管理规则的增删改、启停和筛选。支持 CSV 导入导出、字段校验与重复检测。
- 显示单条报文的命中规则、查找路径和耗时。批量任务捕获固定策略版本，结果分页写入 SQLite。
- 按源 IP 和过滤结果执行滑动窗口异常检测，支持对已授权和被拒绝的突发分别告警。
- 使用 Vue 和 ECharts 展示流量、过滤结果和异常分布，支持日志查询及性能结果导出。

| 策略管理 | 单条检测 |
| --- | --- |
| ![白名单策略列表与操作](docs/images/02-whitelist.png) | ![合法五元组及索引查找过程](docs/images/03-packet-allowed.png) |
| **批量分析** | **异常告警** |
| ![批量处理进度与分页结果](docs/images/05-batch-results.png) | ![已授权及被拒绝的流量突发](docs/images/06-alerts.png) |

## 快速开始

**使用发布包。** 解压 [运行包](https://github.com/pasariga/power-grid-security/releases/latest)。其中包含已构建的前端、源码及 100,000 条合成报文。请安装 Python 3.12。仅从源码构建或修改前端后重建时才需要 Node.js。

**使用源码。** 需要 Python 3.12、Node.js 22 或更新版本及 npm。启动器首次运行时会建立项目内虚拟环境、安装依赖并构建前端。

```sh
git clone https://github.com/pasariga/power-grid-security.git
cd power-grid-security
python3 scripts/manage.py start
```

Windows 可双击 `启动平台.cmd`，也可以执行 `python scripts/manage.py start`。打开 [本机平台](http://127.0.0.1:8765/)，在「批量报文检测」导入 `data/packets.csv`。源码仓库包含 2,000 条示例记录，新数据库会初始化相应的 100 条白名单。执行 `python3 scripts/manage.py stop`，或在 Windows 双击 `停止平台.cmd` 停止。

交互界面已在 Windows 11 验证。[GitHub Actions](https://github.com/pasariga/power-grid-security/actions/workflows/ci.yml) 在 Windows、Ubuntu 和 macOS 上均通过 Pytest、前端构建和回环服务启动检查。

## 系统架构

![Vue、ECharts、FastAPI、策略快照、窗口告警、SQLite 和独立性能测试的架构](docs/images/architecture.png)

FastAPI 同源提供前端静态资源和 API。策略修改在 SQLite 事务中构建全部索引，提交后发布新版本。批任务在提交时捕获快照，分批写入判定和告警。性能脚本独立运行，页面读取实测 JSON 和 CSV。

| 算法 | 查找过程 | 时间复杂度 | 额外空间 |
| --- | --- | --- | --- |
| 顺序匹配 | 按规则顺序比较完整五元组 | 首项 O(1)，最坏 O(n) | 复用条目序列，额外 O(1) |
| 哈希匹配 | 用规范五元组查询规则编号 | 平均 O(1)，最坏 O(n) | O(n) |
| 多级索引 | 协议 → 目的 IP → 源 IP → 目的端口 → 源端口 | 最多访问五层字典，最坏 O(n) | 最坏 O(n)，可共享前缀 |

顺序扫描适合小规模规则和前部命中较多的场景。哈希用一次完整键查询完成精确查找。多级索引便于展示决策路径，分支缺失时可以提前退出，共同地址前缀也可减少额外存储。层级访问和节点构建均有成本。详见 [三种算法原理](docs/images/algorithms.png) 和 [多级索引结构](docs/images/hierarchy.png)。

## 数据集与实测结果

| 验证项 | 结果 |
| --- | ---: |
| 合成报文 | 100,000 条 |
| 允许 / 拒绝 | 72,500 / 27,500 条 |
| 高频告警 | 100 条，已授权和被拒绝各 50 条 |
| 过滤标签 / 告警标签差异 | 0 / 0 |
| 自动化测试 | 27 项通过 |
| 性能场景 | 14 组，42 行汇总，126 次计时 |
| 已测场景的过滤正确率和算法一致性 | 100% |

实测环境为 Windows 11、Python 3.12.10、Intel Core i7-13650HX，随机种子为 `20261212`。在 10,000 条规则及 100,000 条报文、72.5% 命中率的对照中，顺序、哈希与多级索引的中位查找时间分别为 **33,483.14 ms、23.47 ms、68.90 ms**。哈希在这 14 组场景中耗时最低。1,000 条规则的分布对照显示，多级索引的保留内存从分散地址场景的 800,048 B 降至前缀集中场景的 49,952 B。[性能汇总](results/benchmark.csv) · [逐轮数据](results/benchmark-runs.csv) · [实测图](docs/images/performance.png)

[![算法吞吐量及 P95 延迟对比](docs/images/07-benchmark.png)](docs/benchmarking.md)

```sh
python3 scripts/manage.py dataset --count 100000 --rules 100 --seed 20261212 --output data/full
python3 scripts/manage.py test
python3 scripts/manage.py benchmark --repeats 3 --seed 20261212
```

计时前已规范化五元组，各算法先预热并轮换运行顺序。整批时间取中位数，用于计算平均延迟和吞吐量。P95 通过单独的逐条计时采集。[技术文档](docs/benchmarking.md)记录了场景、构建和更新成本、空间计量及预期标签语义。

## 适用范围

平台处理用户态合成通信记录，模拟白名单判定及行为告警。真实电网接入、网络报文拦截、完整工业协议会话和工业加密认证均在实现范围之外。固定阈值和准确率只适用于相应的验证条件。

## 开源协议

原创源码、合成数据和项目图示采用 [MIT 协议](LICENSE)。第三方库和图标沿用其[原始许可与声明](THIRD_PARTY_NOTICES.md)。
