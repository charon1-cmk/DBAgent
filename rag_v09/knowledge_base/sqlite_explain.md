来源：https://sqlite.org/eqp.html
# SQLite EXPLAIN QUERY PLAN 的 SCAN 与 SEARCH
SCAN 表示扫描该表的全部记录，其中也包括按某个索引的顺序遍历全表。SEARCH 表示通过条件限定了访问范围，只访问表中的一部分行。是否使用索引可以通过 detail 中额外显示的访问路径判断。

## SQLite USING COVERING INDEX
SQLite 会在覆盖索引优化适用时在计划中显示 USING COVERING INDEX。查询需要的列可从该索引直接取得，查询因此可以省去按行标识读取原表的步骤。普通 USING INDEX 仅表明用到了索引。

## SQLite USE TEMP B-TREE
计划中的 USE TEMP B-TREE FOR ORDER BY 表示为排序使用临时 B-tree。GROUP BY 或 DISTINCT 也可能需要这种结构，并在该行显示对应的操作。当访问路径能提供需要的顺序时，计划可以利用索引避免临时排序。
