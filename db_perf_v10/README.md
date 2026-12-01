# DBAgent V1.0 第一阶段 SQLite 性能实验

在独立测试库上对比有无一个普通二级索引时，相同范围聚合查询的执行计划和延迟。测试记录由固定种子生成。执行计划、结果和延迟直接来自 SQLite。原项目里的模拟实验库继续用于原任务，实验仅在本模块的运行目录建库。

## 运行

把阶段 ZIP 解压到 `C:\path\to\DBAgent`，在该目录运行：

```powershell
.\.venv-service\Scripts\python.exe -m db_perf_v10.snapshot_v09
.\.venv-service\Scripts\python.exe -m db_perf_v10.run_experiment
```

第一条命令把实际 V0.9 源码、留出评测、回答核验和请求追踪打成快照，写入 `snapshots`。快照记录逐文件 SHA-256。项目中存在的源码和报告才会进入备份。环境变量、虚拟环境和模型缓存均不属于快照。包里的 `reference/v09_workspace_baseline.zip` 为工作区参考快照，其中的清单列出了只能在你的 Windows 项目获取的文件。

实验写入新的 `db_perf_v10/runs/<时间戳>`，其中 `data/<规模>` 含有无索引的两个数据库，`benchmark.json` 含真实计划、原始耗时和配置，`comparison.csv` 含汇总。完整实验生成约 88 MiB 数据库，阶段包内仅带生成脚本、备份和参考结果。Windows 的 Python 和 SQLite 版本可能与参考结果不同，复现时请保留报告记录的实际版本。

## 数据与查询

| 字段 | 含义 | 生成方式 |
|---|---|---|
| `order_id` | 订单编号 | 从 1 开始递增，作为 SQLite 整数主键 |
| `customer_bucket` | 客户分桶编号 | 0 至 9999 每桶条数相同，打乱后按订单编号插入 |
| `amount_cents` | 金额，单位分 | 100 至 200000 独立均匀抽样 |
| `created_day` | 合成周期内的日序号 | 0 至 364 独立均匀抽样 |
| `channel` | 渠道 | web、mobile、store 等概率抽样 |

固定种子为 `20261130`。100,000、500,000 和 1,000,000 行分别生成，均从该种子初始化随机数。每个规模首先写入无二级索引库，再用 SQLite backup API 复制一份相同的数据并添加 `idx_orders_customer_bucket`。两边都执行 `ANALYZE`。测量阶段使用只读连接。

```sql
SELECT COUNT(*), COALESCE(SUM(amount_cents), 0)
FROM orders
WHERE customer_bucket >= ? AND customer_bucket < ?
```

`WORKLOADS` 的每一项包含标签、下界和不包含的上界。五档选择率为 0.01%、0.1%、1%、10% 和 100%。选择率用匹配记录数除以总记录数，100 万行时 1% 就是 10,000 条匹配记录。金额和计数都以数据生成时独立累计的期望结果校验，每次实际查询均参与一致性核对。

## 如何读执行计划和延迟

- `EXPLAIN QUERY PLAN` 记录规划器选择的访问策略。参考运行中，无索引侧为 `SCAN orders`，有索引侧为 `SEARCH orders USING INDEX idx_orders_customer_bucket`。报告保留 SQLite 原始明细行。官方参考见 [EXPLAIN QUERY PLAN](https://sqlite.org/eqp.html)。
- SQLite 自行选择计划，两组 SQL 和参数一致。有索引方案通过索引查找分桶范围，聚合还需要 `amount_cents`，因此要访问原表。大范围匹配时，这些访问的成本可能超过扫描表的成本。官方参考见 [SQLite Query Planning](https://www.sqlite.org/queryplanner.html)。
- 每种方案、规模和选择率预热 5 次，正式测量 20 次，两方案交替执行。计时覆盖执行语句和取回一条聚合结果。建库、建索引及打开连接的时间在计时范围外。P50 用样本中位数，P95 用最近秩，即 20 个样本排序后的第 19 个。两种连接采用相同的 SQLite 缓存设置，本实验比较的是预热后查询。
- `p50_indexed_over_unindexed` 为有索引 P50 除以无索引 P50。小于 1 表示索引方案在这个案例里更快，大于 1 表示更慢。比较应结合匹配比例和实际计划。单次实验覆盖的是当前数据分布与工作负载。

参考运行使用 Linux x86_64、Python 3.12.14、SQLite 3.53.1。以下为 100 万行的实测，齐全的 15 组对照及 600 个正式计时样本在 `reference/benchmark.json` 与 `reference/comparison.csv`。

| 选择率 | 匹配记录 | 无索引 P50 / P95 (ms) | 有索引 P50 / P95 (ms) |
|---|---:|---:|---:|
| 0.01% | 100 | 31.106 / 32.448 | 0.068 / 0.122 |
| 0.1% | 1,000 | 31.128 / 32.587 | 0.453 / 0.612 |
| 1% | 10,000 | 30.675 / 32.095 | 5.083 / 5.844 |
| 10% | 100,000 | 35.889 / 37.852 | 52.407 / 54.043 |
| 100% | 1,000,000 | 50.335 / 52.683 | 525.568 / 565.605 |

## 自主练习

在 `db_perf_v10/benchmark.py` 的 `WORKLOADS` 里新增一个 5% 的任务，例如 `("5%", 1000, 1500)`。先写下你对 100 万行时索引收益的预测，然后只跑这个数据规模。

```powershell
.\.venv-service\Scripts\python.exe -m db_perf_v10.run_experiment --sizes 1000000
```

确认匹配 50,000 行，再把实际计划、P50 和 P95 与原来 1% 和 10% 的结果比较。保留新运行的报告，分别说明你观察到的变化和可能的原因。
