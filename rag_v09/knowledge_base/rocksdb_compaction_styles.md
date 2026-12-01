来源：https://github.com/meta/rocksdb/wiki/Universal-Compaction
# RocksDB Leveled Compaction 的合并方式
分层压实（Leveled Compaction）通常会较积极地把较小的有序运行合并进更大的有序运行。合并时，较大运行的部分数据可能随着新写入反复重写，影响写放大。

## RocksDB Universal Compaction 的合并方式
Universal Compaction 属于 tiered 一类。输入是按写入时间组织的多个有序运行（sorted runs），合并选择时间相邻的运行，生成一个新运行。该方式可让合并等待多个运行积累后再做。

## RocksDB 两种压实策略的放大权衡
Universal 的目标之一是降低写放大。与此同时，它可能积累更多有序运行，使读取需要考虑更多候选，并带来较高的空间放大。选哪种策略取决于读、写和空间约束及实际负载。
