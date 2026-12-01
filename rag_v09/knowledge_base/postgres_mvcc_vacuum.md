来源：https://www.postgresql.org/docs/18/routine-vacuuming.html
# PostgreSQL MVCC 的旧行版本
在多版本并发控制（MVCC）下，UPDATE 或 DELETE 后，旧行版本可能仍对其他事务可见。旧版本在仍可能被读到时必须保留，等相关事务都不再需要它时，清理才可回收它占用的空间。

## PostgreSQL 普通 VACUUM 的空间回收
普通 VACUUM 清理不再需要的旧行版本，把占用的空间标为可复用。通常这些空间会留在表内用于后续写入。若表尾存在整段空页且能取得所需的锁，可能截断表尾并把那部分空间还给操作系统。

## PostgreSQL VACUUM FULL 的表重写
VACUUM FULL 把有效记录写进紧凑的新表文件，可将清理出来的磁盘空间还给操作系统。重写期间旧文件和新副本会同时占用空间，同时需要对目标表持有排他锁（ACCESS EXCLUSIVE）。
