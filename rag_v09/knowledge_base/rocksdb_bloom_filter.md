来源：https://github.com/meta/rocksdb/wiki/RocksDB-Bloom-Filter
# RocksDB Bloom filter 的阴性与假阳性
配置了布隆过滤器后，RocksDB 可用 SST 的过滤器初筛点查的键。正确构建的过滤器返回阴性时，可以跳过这份 SST。返回阳性只说明键可能存在，查找路径还需要验证，因为过滤器允许假阳性（false positives）。

## RocksDB 全键过滤与前缀过滤
全键 Bloom filter 根据完整键为点查询做过滤。配置 prefix extractor 后，可把键前缀加入过滤器，在满足前缀检索适用条件时辅助 Seek。这类过滤通过检查前缀排除候选文件。

## RocksDB 每键位数的成本
在相同类型的 Bloom filter 下，提高每键位数通常降低假阳性率，进而减少不必要的 SST 查询。过滤器也会占用更多空间，影响磁盘与内存开销。适合的配置取决于读负载、内存预算与实际误判成本。
