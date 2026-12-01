来源：https://www.postgresql.org/docs/18/indexes-index-only-scans.html
# PostgreSQL 索引仅扫描的前提
要有机会执行 index-only scan，索引的访问方法必须能够返回查询所需的列值，查询用到的列也必须都能从该索引取得。例如 B-tree 可以返回所存的值。满足这些条件后仍需要确认行对当前快照可见。

## PostgreSQL 可见性映射与回表
索引条目找到候选记录后，index-only scan 检查对应堆页在 visibility map 中的全可见位。置位时可以跳过堆页访问。未置位时需要读取堆页来验证当前查询能否看到该行。

## PostgreSQL INCLUDE 的负载列
例如索引 ON tab(x) INCLUDE (y) 让 y 随索引条目保存，可供查询输出使用。y 属于负载列，索引依据 x 导航。若这个索引带有 UNIQUE，唯一性约束针对 x。
