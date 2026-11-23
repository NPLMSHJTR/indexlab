"""Build a SQLite workload database for indexlab.

The schema is a small star: customers, products, orders. Nothing is indexed
beyond the primary keys, so every recommendation the tool makes is earned by a
measured speedup rather than by a rule of thumb.
"""

from __future__ import annotations

import random
import sqlite3
from pathlib import Path

REGIONS = ["east", "west", "north", "south", "central"]
STATUSES = ["new", "paid", "shipped"]


def build(
    path: Path, orders: int = 600_000, customers: int = 30_000, products: int = 6_000, seed: int = 5
) -> dict[str, int]:
    if path.exists():
        path.unlink()
    rng = random.Random(seed)
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        PRAGMA journal_mode = OFF;
        PRAGMA synchronous = OFF;
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            region TEXT NOT NULL,
            tier INTEGER NOT NULL
        );
        CREATE TABLE products (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            price REAL NOT NULL
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            amount REAL NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    connection.executemany(
        "INSERT INTO customers VALUES (?, ?, ?, ?)",
        [
            (index, f"customer{index}", REGIONS[index % len(REGIONS)], index % 5 + 1)
            for index in range(customers)
        ],
    )
    connection.executemany(
        "INSERT INTO products VALUES (?, ?, ?, ?)",
        [
            (
                index,
                f"{rng.choice(['widget', 'gadget', 'cable', 'dock'])}{index}",
                f"cat{index % 12}",
                round(rng.uniform(5, 900), 2),
            )
            for index in range(products)
        ],
    )
    connection.executemany(
        "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)",
        (
            (
                index,
                rng.randrange(customers),
                rng.randrange(products),
                STATUSES[index % len(STATUSES)],
                round(rng.uniform(1, 2000), 2),
                f"2026-{1 + index % 12:02d}-{1 + index % 28:02d}T{index % 24:02d}:00:00",
            )
            for index in range(orders)
        ),
    )
    connection.commit()
    connection.execute("ANALYZE")
    connection.commit()
    sizes = {
        "customers": customers,
        "products": products,
        "orders": orders,
    }
    connection.close()
    return sizes


def queries() -> list[dict[str, str]]:
    """A workload with known helpful and known useless index candidates."""
    return [
        {
            "id": "q01",
            "sql": "SELECT c.region, COUNT(*), SUM(o.amount) FROM orders o JOIN customers c ON o.customer_id = c.id WHERE c.region = 'east' AND o.created_at >= '2026-06-01' GROUP BY c.region",  # noqa: E501
        },
        {
            "id": "q02",
            "sql": "SELECT id, amount FROM orders WHERE customer_id = 4242 ORDER BY created_at DESC LIMIT 20",
        },
        {
            "id": "q03",
            "sql": "SELECT id, amount, created_at FROM orders WHERE created_at >= '2026-11-01' ORDER BY created_at DESC LIMIT 50",  # noqa: E501
        },
        {
            "id": "q04",
            "sql": "SELECT c.region, COUNT(*) FROM customers c JOIN orders o ON o.customer_id = c.id GROUP BY c.region",  # noqa: E501
        },
        {"id": "q05", "sql": "SELECT COUNT(*) FROM orders WHERE status = 'paid'"},
        {"id": "q06", "sql": "SELECT id, name FROM products WHERE name LIKE '%widget12%'"},
        {"id": "q07", "sql": "SELECT COUNT(*) FROM orders WHERE amount > 0"},
        {"id": "q08", "sql": "SELECT status, COUNT(*) FROM orders GROUP BY status"},
        {
            "id": "q09",
            "sql": "SELECT c.name, SUM(o.amount) FROM customers c JOIN orders o ON o.customer_id = c.id WHERE c.region = 'west' AND o.created_at >= '2026-09-01' GROUP BY c.id ORDER BY 2 DESC LIMIT 10",  # noqa: E501
        },
        {"id": "q10", "sql": "SELECT id FROM orders ORDER BY created_at DESC LIMIT 20"},
        {"id": "q11", "sql": "SELECT name FROM customers WHERE id = 777"},
        {"id": "q12", "sql": "SELECT AVG(amount) FROM orders"},
    ]
