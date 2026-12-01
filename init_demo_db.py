import sqlite3
from contextlib import closing
from pathlib import Path


DATABASE_PATH = Path(__file__).resolve().with_name("demo_experiments.sqlite3")

# 以下六条记录均为模拟数据，延迟单位为毫秒。
DEMO_ROWS = [
    (1, "Demo-A", "Books", 8, 100_000),
    (2, "Demo-B", "Books", 13, 100_000),
    (3, "Demo-A", "Power", 10, 120_000),
    (4, "Demo-B", "Power", 17, 120_000),
    (5, "Demo-A", "OSM", 12, 150_000),
    (6, "Demo-B", "OSM", 18, 150_000),
]


def create_demo_database():
    with closing(sqlite3.connect(DATABASE_PATH, autocommit=False)) as connection:
        cursor = connection.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS experiments (
                id INTEGER PRIMARY KEY,
                index_name TEXT NOT NULL,
                dataset TEXT NOT NULL,
                latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0),
                records INTEGER NOT NULL CHECK (records > 0)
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


if __name__ == "__main__":
    rows_added, total_rows = create_demo_database()
    print("数据库文件", DATABASE_PATH)
    print("数据来源", "simulated（模拟数据）")
    print("本次插入记录数", rows_added)
    print("实验记录总数", total_rows)
