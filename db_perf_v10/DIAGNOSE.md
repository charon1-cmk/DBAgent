# V1.0 第二阶段本地 SQLite 诊断工具

工具读取第一阶段已经完成的运行。调用者提交 `run_id`、记录规模和实验方案。SQL 由模块固定，范围值通过参数绑定。性能查询使用原实验的 `COUNT(*)` 和金额总和模板，聚合结果最多一行。

| 工具 | 输入 | 输出 |
|---|---|---|
| `get_table_schema` | 方案 | `orders` 的列名、声明类型、NOT NULL 标记、默认值、主键位置 |
| `list_indexes` | 方案 | 索引名称、列、唯一性、来源与是否为部分索引 |
| `explain_query_plan` | 方案、范围 | SQLite 原始 `EXPLAIN QUERY PLAN` 节点 |
| `benchmark_query` | 方案、范围、重复次数 | 实际执行计划、聚合结果、P50、P95、原始样本 |
| `compare_performance` | 范围、重复次数 | 两边的实测值和计划、结果是否一致，以及结果一致时的 P50 比值 |

公开入口只接受已完成运行的时间戳 ID、固定规模和固定方案。数据库从运行目录的约定位置选择，路径重定向会被拒绝。连接使用只读 URI 和 `query_only`。最多预热 5 次、测量 20 次，默认 1 次和 5 次。预算为每条语句约 3 秒、整次调用约 15 秒，并使用 SQLite progress handler 定期检查时间和 VM 指令次数。预算由 SQLite 回调周期检查，连接的锁等待上限为 250 ms。时间范围覆盖执行、读取聚合结果以及预算检查的开销，因此不要求与第一阶段原始计时完全相同。P95 使用最近秩，5 个样本时它等于其中最大值。

## 用已有的 Windows 运行复现

将 ZIP 解压到 `C:\path\to\DBAgent`，保留第一阶段的数据库和 `benchmark.json`，运行下面这条：

```powershell
.\.venv-service\Scripts\python.exe -m db_perf_v10.diagnose --run-id 20261130T111321924982Z --size 1000000 compare_performance --lower 1000 --upper 1500
```

`indexed_over_unindexed_p50` 小于 1 表示本次索引方案更快。计划、匹配行数、金额和结果一致性均在 JSON 中。一个有价值的练习是换成 `--lower 0 --upper 1000`，检查 10% 的右侧索引方案是否仍采用 SEARCH，并用实测比值判断收益。

查看同一份库的计划可以运行：

```powershell
.\.venv-service\Scripts\python.exe -m db_perf_v10.diagnose --run-id 20261130T111321924982Z --size 1000000 explain_query_plan --variant with_index --lower 1000 --upper 1500
```

本阶段使用本地 CLI 和 Python 方法。已有的第一阶段脚本，包括你自己添加的 5% 工作负载，仍在原文件中。
