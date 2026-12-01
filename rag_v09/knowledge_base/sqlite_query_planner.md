来源：https://www.sqlite.org/queryplanner.html
# SQLite 多列索引的排序规则
在普通 rowid 表中，多列索引先按最左列排序，相同值再按后面的列排序，最后可用 rowid 区分条目。例如索引 (fruit, state) 会把同一种 fruit 的条目集中放在一起，同组之内再按 state 排序。

## SQLite 同时查找和排序
对 (fruit, state) 索引，WHERE fruit = 'Orange' 可定位连续的 Orange 条目。顺序遍历该段自然得到 state 的顺序，因此在使用此索引的计划里，同方向的 ORDER BY state 可以省去额外排序。

## SQLite ANALYZE 和索引选择
ANALYZE 收集优化器用于估计查询成本的统计信息。若两个索引都能用于查询，优化器可借助这些统计信息估计各自会找到多少行，优先考虑能更有效缩小候选行的访问路径。
