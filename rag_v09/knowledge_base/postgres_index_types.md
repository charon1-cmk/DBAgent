来源：https://www.postgresql.org/docs/18/indexes-types.html
# PostgreSQL B-tree 与 Hash 索引
B-tree 可支持等值和有序范围条件，例如 score = 10 或 score >= 10。Hash 索引保存由列值计算出的哈希码，支持简单等值查找。需要在索引上执行按键值边界限定的范围查询时，可以考虑 B-tree。

## PostgreSQL BRIN 索引
Block Range Index 为相邻的一组物理数据块保存摘要，例如记录这一组块的最小值和最大值。若列值与表中记录的物理顺序相关性较强，这些摘要更容易排除与查询条件无关的块范围。

## PostgreSQL GIN 倒排索引
GIN 适用于值中包含多个可检索元素的情况。索引可以按元素组织哪些行包含它，例如对数组使用支持的包含或重叠运算。能使用哪些运算符取决于 GIN 的运算符类。
