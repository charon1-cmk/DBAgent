import sqlite3
from contextlib import closing
from pathlib import Path


DATABASE_PATH = Path(__file__).resolve().with_name("experiments.db")

# 全部是模拟数据。每行依次是 ID、索引名、数据集、延迟（ms）、记录数。
DEMO_ROWS = [
    (1, "Demo-A", "Books", 8, 100_000),
    (2, "Demo-B", "Books", 13, 100_000),
    (3, "Demo-A", "Power", 10, 120_000),
    (4, "Demo-B", "Power", 17, 120_000),
    (5, "Demo-A", "OSM", 12, 150_000),
    (6, "Demo-B", "OSM", 18, 150_000),
    (7, "Demo-A", "Synthetic", 6, 100_000),
    (8, "Demo-B", "Synthetic", 11, 100_000),
    (9, "Demo-A", "Skewed", 14, 200_000),
    (10, "Demo-B", "Skewed", 21, 200_000),
]


def create_demo_database():
    with closing(sqlite3.connect(DATABASE_PATH, autocommit=False)) as connection:
        cursor = connection.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS experiments (
                id INTEGER PRIMARY KEY,
                index_name TEXT NOT NULL,
                dataset TEXT NOT NULL,
                latency_ms INTEGER NOT NULL,
                records INTEGER NOT NULL
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        cursor.execute("""
            INSERT INTO metadata (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO NOTHING
        """, ("data_origin", "simulated"))

        cursor.executemany("""
            INSERT INTO experiments (id, index_name, dataset, latency_ms, records)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
        """, DEMO_ROWS)
        rows_added = cursor.rowcount

        cursor.execute("SELECT COUNT(*) FROM experiments")
        total_rows = cursor.fetchone()[0]
        connection.commit()

    return rows_added, total_rows


def query_by_dataset(dataset):
    if not isinstance(dataset, str) or not dataset.strip():
        raise ValueError("数据集名称必须是非空字符串")

    dataset = dataset.strip()
    uri = DATABASE_PATH.as_uri() + "?mode=ro"

    with closing(sqlite3.connect(uri, uri=True)) as connection:
        cursor = connection.cursor()
        cursor.execute("""
            SELECT id, index_name, dataset, latency_ms, records
            FROM experiments
            WHERE dataset = ?
            ORDER BY id
        """, (dataset,))
        rows = cursor.fetchall()

    return rows

def count_experiments():
    uri = DATABASE_PATH.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        cursor = connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM experiments")
        total = cursor.fetchone()[0]
    return total
def get_lowest_avg_latency():
    uri = DATABASE_PATH.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        cursor = connection.cursor()
        cursor.execute("""
            SELECT index_name, AVG(latency_ms) AS avg_latency_ms
            FROM experiments
            GROUP BY index_name
            ORDER BY avg_latency_ms, index_name
            LIMIT 1
        """)
        return cursor.fetchone()
if __name__ == "__main__":
    rows_added, total_rows = create_demo_database()
    books = query_by_dataset("Books")
    missing = query_by_dataset("Missing-Dataset")

    assert total_rows == 10, f"预期 10 条记录，实际有 {total_rows} 条"
    assert books == [
        (1, "Demo-A", "Books", 8, 100_000),
        (2, "Demo-B", "Books", 13, 100_000),
    ], books
    assert missing == [], missing

    print("数据库文件", DATABASE_PATH)
    print("数据来源 simulated（模拟数据）")
    print("本次插入记录数", rows_added)
    print("实验记录总数", total_rows)
    print("Books 查询结果", books)
    print("不存在的数据集查询结果", missing)
    power_rows = query_by_dataset("Power")
    print(power_rows[0][3])
    print("查询到的实验记录总数", count_experiments())
    print("平均延迟最低的索引", get_lowest_avg_latency())
    print("三项测试通过")