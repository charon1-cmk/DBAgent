from rag_retrieve import retrieve

queries = [
    ("LSM-Tree 的内存表写满后，磁盘上会生成什么文件？", "lsm_tree.md", 1),
    ("数据库的内存表写不下时，后台会把数据保存成什么文件？", "lsm_tree.md", 1),
    ("数据库的内存表写不下时，后台会把数据刷盘成什么文件？", "lsm_tree.md", 1),
    ("数据库的内存表写不下时，后台会怎么把数据刷盘？", "lsm_tree.md", 1),
    ("后台为什么要合并？", "lsm_tree.md", 2),
    ("B+Tree 如何执行范围扫描？", "b_plus_tree.md", 2),
]
top_1_hits = 0
top_2_hits = 0

for query, expected_source, expected_chunk_id in queries:
    results = retrieve(query, top_k=2)

    target_rank = None
    for rank, item in enumerate(results, start=1):
        if item["source"] == expected_source and item["chunk_id"] == expected_chunk_id:
            target_rank = rank
            break

    print("问题", query)
    print("期望找到的文本块", expected_chunk_id)
    print("该文本块的实际排名", target_rank)

    if target_rank == 1:
        top_1_hits += 1
    if target_rank is not None:
        top_2_hits += 1

print(f"\nTop-1 命中 {top_1_hits}/{len(queries)}")
print(f"Top-2 命中 {top_2_hits}/{len(queries)}")

# 用一道复合题单独检查证据覆盖
coverage_query = "LSM-Tree 的内存表写满后如何刷盘，后台为什么要合并？"
coverage_results = retrieve(coverage_query, top_k=1)

expected_chunk_ids = [1, 2]
found_chunk_ids = []

for item in coverage_results:
    chunk_id = item["chunk_id"]
    if item["source"] == "lsm_tree.md" and chunk_id in expected_chunk_ids:
        found_chunk_ids.append(chunk_id)

print("\n复合问题", coverage_query)
print("找到的文本块", found_chunk_ids)
print(f"证据覆盖 {len(found_chunk_ids)}/{len(expected_chunk_ids)}")