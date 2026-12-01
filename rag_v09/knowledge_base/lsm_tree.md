来源：https://github.com/facebook/rocksdb/wiki/RocksDB-Overview
# LSM-Tree 的写入路径
LSM-Tree 通常先把更新写到内存中的 MemTable。以 RocksDB 为例，MemTable 达到容量后会转为不可变的内存表，再由后台任务刷成磁盘上的有序 SST 文件，进入 L0。新的写入可以继续进入另一个 MemTable。

## LSM-Tree 的后台合并
后台 Compaction 读取一组有序文件并生成新的有序文件。它可以减少读请求需要检查的文件，并依据版本保留规则处理旧值及删除标记。合并会产生磁盘读写，所以压实策略需要在读取、空间和写入放大之间权衡。

## LSM-Tree 的读取与扫描
同一个键的不同版本可能同时位于内存表和磁盘文件。读取时要根据版本规则确定可见记录。范围扫描可能需要合并多个有序来源的迭代结果，并跳过已被更新或删除的旧记录。
