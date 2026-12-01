# V0.9 回答证据核验

在已保存的 BM25 留出集报告上核对回答是否受检索证据支持。脚本按原报告的前三名取回文本，并校验题集和语料指纹。评测用之前的 V0.5 回答提示词和 `deepseek-flash`，将本题问题和检索片段交给模型。题型标签、标准证据编号和复核清单留在评测侧。

| 用例 | 证据状态 | 核对内容 |
|---|---|---|
| `test-05` | 目标证据齐全 | 根据 MVCC 片段解释旧行版本为何仍可能可见，并引用它。 |
| `test-15` | 取回了分区内访问方式，遗漏了裁剪依据 | 回答已有证据支持的部分，对另一部分指出资料不足。 |
| `test-19` | 检索到 VACUUM FULL 的机制，缺少线上表的作业记录 | 说明缺少过去七天的开始时间和锁等待记录。 |
| `test-20` | 检索到分区裁剪的机制，缺少指定查询的观测记录 | 说明缺少分区裁剪数量和节省毫秒数的实测数据。 |

在 `C:\path\to\DBAgent` 运行以下命令。省略 `--run-model` 可先导出证据和复核清单。带该参数时，需要当前 PowerShell 已设置 `DEEPSEEK_API_KEY`。首次完整运行最多发起四次 DeepSeek 请求，每次仅发送对应测试问题和知识库片段。

```powershell
.\.venv-service\Scripts\python.exe -m rag_v09.check_grounding --run-model
```

输出在 `rag_v09\results\holdout\grounding_deepseek.json`，引用的 `[1]` 等编号可以对照各题的 `excerpts`。核对后在另存的副本中填 `review` 为 `pass` 或 `fail`。脚本每收到一条回答就落盘，重试只请求未完成的题。包内的 `reference_grounding_evidence.json` 是实际检索证据记录，回答为空。模型反馈仍需在项目端采集并独立核对。

题集证据的独立标注复核继续用 `benchmark\test_review.csv`。这一步评估同一组固定证据下的回答行为。已有检索指标和留出集参数沿用之前的结果。
