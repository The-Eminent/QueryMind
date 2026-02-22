from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from faker import Faker


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "querymind.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"

fake = Faker()


PRODUCT_CATEGORIES = [
    "Electronics",
    "Clothing",
    "Food",
    "Home & Kitchen",
    "Office Supplies",
    "Sports",
    "Beauty",
]

PRODUCT_NAMES = {
    "Electronics": [
        "Wireless Earbuds",
        "Bluetooth Speaker",
        "4K Monitor",
        "Smartwatch",
        "Mechanical Keyboard",
        "Gaming Mouse",
        "USB-C Dock",
        "Portable SSD",
    ],
    "Clothing": [
        "Classic Denim Jacket",
        "Cotton Hoodie",
        "Performance T-Shirt",
        "Slim Fit Chinos",
        "Running Shorts",
        "Wool Sweater",
        "Casual Sneakers",
    ],
    "Food": [
        "Organic Coffee Beans",
        "Dark Chocolate Pack",
        "Granola Variety Box",
        "Protein Snack Mix",
        "Premium Olive Oil",
        "Sparkling Water Case",
    ],
    "Home & Kitchen": [
        "Nonstick Pan Set",
        "Vacuum Flask",
        "Air Purifier",
        "LED Desk Lamp",
        "Bamboo Cutting Board",
        "Ceramic Mug Set",
    ],
    "Office Supplies": [
        "Ergonomic Chair",
        "A4 Notebook Bundle",
        "Gel Pen Pack",
        "Cable Organizer Kit",
        "Whiteboard Starter Set",
    ],
    "Sports": [
        "Yoga Mat Pro",
        "Resistance Band Set",
        "Fitness Tracker Band",
        "Training Kettlebell",
        "Hydration Bottle",
    ],
    "Beauty": [
        "Vitamin C Serum",
        "Moisturizing Cream",
        "Sunscreen SPF 50",
        "Hair Repair Mask",
        "Facial Cleanser",
    ],
}

ORDER_STATUSES = ["pending", "shipped", "delivered", "cancelled"]
REGIONS = ["North", "South", "East", "West", "Central"]


def init_database() -> sqlite3.Connection:
    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"Schema file not found: {SCHEMA_PATH}")

    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    return conn


def seed_sales_reps(conn: sqlite3.Connection, count: int = 12) -> list[int]:
    rep_ids: list[int] = []
    for _ in range(count):
        rep_name = fake.name()
        rep_email = fake.unique.email()
        region = random.choice(REGIONS)
        hire_date = fake.date_between(start_date="-8y", end_date="-6m").isoformat()
        cursor = conn.execute(
            """
            INSERT INTO sales_reps (name, region, email, hire_date)
            VALUES (?, ?, ?, ?)
            """,
            (rep_name, region, rep_email, hire_date),
        )
        rep_ids.append(int(cursor.lastrowid))
    return rep_ids


def seed_customers(conn: sqlite3.Connection, count: int = 120) -> list[int]:
    customer_ids: list[int] = []
    for _ in range(count):
        cursor = conn.execute(
            """
            INSERT INTO customers (name, email, city, country, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                fake.name(),
                fake.unique.email(),
                fake.city(),
                fake.country(),
                fake.date_between(start_date="-4y", end_date="today").isoformat(),
            ),
        )
        customer_ids.append(int(cursor.lastrowid))
    return customer_ids


def seed_products(conn: sqlite3.Connection, count: int = 60) -> list[int]:
    product_ids: list[int] = []
    for _ in range(count):
        category = random.choice(PRODUCT_CATEGORIES)
        base_name = random.choice(PRODUCT_NAMES[category])
        branded_name = f"{fake.company()} {base_name}"
        price = round(random.uniform(8.0, 900.0), 2)
        stock = random.randint(5, 500)
        cursor = conn.execute(
            """
            INSERT INTO products (name, category, price, stock_quantity)
            VALUES (?, ?, ?, ?)
            """,
            (branded_name, category, price, stock),
        )
        product_ids.append(int(cursor.lastrowid))
    return product_ids


def seed_orders_and_items(
    conn: sqlite3.Connection,
    customer_ids: list[int],
    product_ids: list[int],
    rep_ids: list[int],
    order_count: int = 260,
) -> tuple[int, int]:
    order_rows = 0
    item_rows = 0
    today = date.today()

    for _ in range(order_count):
        customer_id = random.choice(customer_ids)
        rep_id = random.choice(rep_ids)
        status = random.choices(
            ORDER_STATUSES, weights=[0.12, 0.23, 0.55, 0.10], k=1
        )[0]
        days_ago = random.randint(1, 730)
        order_date = (today - timedelta(days=days_ago)).isoformat()

        order_cursor = conn.execute(
            """
            INSERT INTO orders (customer_id, rep_id, order_date, status, total_amount)
            VALUES (?, ?, ?, ?, 0)
            """,
            (customer_id, rep_id, order_date, status),
        )
        order_id = int(order_cursor.lastrowid)
        order_rows += 1

        product_selection = random.sample(product_ids, k=random.randint(1, 5))
        total_amount = 0.0

        for product_id in product_selection:
            quantity = random.randint(1, 6)
            unit_price_row = conn.execute(
                "SELECT price FROM products WHERE product_id = ?",
                (product_id,),
            ).fetchone()
            if unit_price_row is None:
                continue

            unit_price = float(unit_price_row[0])
            total_amount += quantity * unit_price

            conn.execute(
                """
                INSERT INTO order_items (order_id, product_id, quantity, unit_price)
                VALUES (?, ?, ?, ?)
                """,
                (order_id, product_id, quantity, unit_price),
            )
            item_rows += 1

        conn.execute(
            "UPDATE orders SET total_amount = ? WHERE order_id = ?",
            (round(total_amount, 2), order_id),
        )

    return order_rows, item_rows


def table_count(conn: sqlite3.Connection, table_name: str) -> int:
    row = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
    return int(row[0]) if row else 0


def main() -> None:
    random.seed(11)
    Faker.seed(11)
    fake.unique.clear()

    conn = init_database()
    try:
        rep_ids = seed_sales_reps(conn, count=12)
        customer_ids = seed_customers(conn, count=120)
        product_ids = seed_products(conn, count=60)
        orders_inserted, items_inserted = seed_orders_and_items(
            conn, customer_ids, product_ids, rep_ids, order_count=260
        )
        conn.commit()

        print(f"Database seeded at: {DB_PATH}")
        print(f"sales_reps: {table_count(conn, 'sales_reps')}")
        print(f"customers: {table_count(conn, 'customers')}")
        print(f"products: {table_count(conn, 'products')}")
        print(f"orders: {orders_inserted}")
        print(f"order_items: {items_inserted}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
