"""Build paired synthetic SQLite databases for the V1.0 lab."""

import hashlib
import random
import sqlite3
import struct
from contextlib import closing
from pathlib import Path


SEED = 20261130
SIZES = (100_000, 500_000, 1_000_000)
BUCKET_COUNT = 10_000
CHANNELS = ("web", "mobile", "store")
DAY_COUNT = 365
AMOUNT_CENTS = (100, 200_000)
SCHEMA = """
CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    customer_bucket INTEGER NOT NULL,
    amount_cents INTEGER NOT NULL,
    created_day INTEGER NOT NULL,
    channel TEXT NOT NULL
)
""".strip()
INDEX = "CREATE INDEX idx_orders_customer_bucket ON orders(customer_bucket)"


def build_pair(directory: Path, size: int):
    if type(size) is not int or size <= 0 or size % BUCKET_COUNT:
        raise ValueError(f"记录数必须是 {BUCKET_COUNT} 的正整数倍。")
    directory.mkdir(parents=True)
    baseline = directory / "without_index.sqlite3"
    indexed = directory / "with_index.sqlite3"

    rng = random.Random(SEED)
    rows_per_bucket = size // BUCKET_COUNT
    buckets = list(range(BUCKET_COUNT)) * rows_per_bucket
    rng.shuffle(buckets)
    amount_by_bucket = [0] * BUCKET_COUNT
    fingerprint = hashlib.sha256()

    def rows():
        for order_id, bucket in enumerate(buckets, start=1):
            amount = rng.randint(*AMOUNT_CENTS)
            day = rng.randrange(DAY_COUNT)
            channel = rng.randrange(len(CHANNELS))
            amount_by_bucket[bucket] += amount
            fingerprint.update(struct.pack("<IIHIB", order_id, bucket, day, amount, channel))
            yield order_id, bucket, amount, day, CHANNELS[channel]

    with closing(sqlite3.connect(baseline)) as connection:
        with connection:
            connection.execute(SCHEMA)
            connection.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?)", rows())
            connection.execute("ANALYZE")
        with closing(sqlite3.connect(indexed)) as copy:
            connection.backup(copy)
            with copy:
                copy.execute(INDEX)
                copy.execute("ANALYZE")

    return {
        "row_count": size,
        "rows_per_bucket": rows_per_bucket,
        "logical_rows_sha256": fingerprint.hexdigest(),
        "amount_by_bucket": amount_by_bucket,
        "paths": {"without_index": baseline, "with_index": indexed},
    }
