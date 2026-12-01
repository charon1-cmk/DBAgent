from rag_retrieve import retrieve

query = "LSM-Tree 的内存表写满后如何刷盘，后台为什么要合并？"
min_score = 0.75
results = retrieve(query, top_k=2)

kept = []
for item in results:
    if item["score"] >= min_score:
          kept.append(item)
print("筛选前的条数", len(results))
print("筛选后的条数", len(kept))
for item in kept:
    print(item["source"], item["chunk_id"], item["score"])
if len(kept) == 0:
    print("没有文本块达到最低分")