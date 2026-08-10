"""
清洗与特征提取主脚本：读 raw_* 表 -> 清洗/标准化/跨表关联校验 -> 写 clean_* 表。
运行时会打印每张表清洗前后的行数和真实数据可用率，不是估算数字。
"""
import re
import time

import numpy as np
import pandas as pd

from db import get_engine

CATEGORY_CANON = {
    "数码电器": "数码电器", "家居生活": "家居生活", "服饰鞋包": "服饰鞋包",
    "美妆个护": "美妆个护", "食品生鲜": "食品生鲜", "母婴玩具": "母婴玩具",
    "运动户外": "运动户外", "图书文具": "图书文具", "家电厨具": "家电厨具", "宠物用品": "宠物用品",
}

STATUS_CANON = {
    "completed": "completed", "已完成": "completed",
    "cancelled": "cancelled", "已取消": "cancelled",
    "pending": "pending", "待处理": "pending",
    "refunded": "refunded", "已退款": "refunded",
}

CHANNEL_CANON = {
    "app": "app", "pc": "web", "web": "web",
    "miniprogram": "miniprogram", "小程序": "miniprogram", "wechat_mini": "miniprogram",
    "offline": "offline", "线下": "offline",
}

QUANTITY_MIN, QUANTITY_MAX = 1, 50
DISCOUNT_MIN, DISCOUNT_MAX = 0, 0.5


def parse_mixed_date(series: pd.Series) -> pd.Series:
    """多种日期格式混杂的字段：依次尝试常见格式，解析不出来的记为 NaT"""
    result = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    remaining = series.copy()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y"):
        mask = result.isna() & remaining.notna()
        if not mask.any():
            break
        parsed = pd.to_datetime(remaining[mask], format=fmt, errors="coerce")
        result.loc[mask] = parsed
    return result


def parse_money(series: pd.Series) -> pd.Series:
    """把 '¥1,299.00' / '123.45 CNY' / 123.45(float) 统一转成 float"""
    def _one(v):
        if isinstance(v, (int, float, np.integer, np.floating)):
            return float(v)
        if v is None:
            return np.nan
        s = re.sub(r"[^\d.]", "", str(v))
        return float(s) if s else np.nan
    return series.map(_one)


def normalize_text_field(series: pd.Series, canon_map: dict) -> pd.Series:
    cleaned = series.astype(str).str.strip()
    lower_map = {k.lower(): v for k, v in canon_map.items()}
    return cleaned.map(lambda x: lower_map.get(x.lower(), lower_map.get(x, x)))


def normalize_phone(series: pd.Series) -> pd.Series:
    def _one(v):
        if v is None or (isinstance(v, float) and pd.isna(v)) or v == "":
            return np.nan
        digits = re.sub(r"\D", "", str(v))
        if digits.startswith("86") and len(digits) == 13:
            digits = digits[2:]
        return digits if len(digits) == 11 and digits.startswith("1") else np.nan
    return series.map(_one)


def clean_customers(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df = raw.copy()
    raw_n = len(df)

    df["city"] = df["city"].astype(str).str.strip()
    df["phone"] = normalize_phone(df["phone"])
    df["register_date"] = parse_mixed_date(df["register_date"])

    before_dedup = len(df)
    df = df.drop_duplicates(subset="customer_id", keep="first")
    dup_dropped = before_dedup - len(df)

    stats = {
        "raw_rows": raw_n,
        "duplicate_rows_dropped": dup_dropped,
        "missing_phone": int(df["phone"].isna().sum()),
        "missing_register_date": int(df["register_date"].isna().sum()),
        "clean_rows": len(df),
    }
    return df, stats


def clean_products(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df = raw.copy()
    raw_n = len(df)

    df["category"] = normalize_text_field(df["category"], CATEGORY_CANON)
    df["price"] = parse_money(df["price"])
    df["cost"] = parse_money(df["cost"])

    invalid_price = df["price"].isna() | (df["price"] <= 0)
    df = df[~invalid_price]

    stats = {
        "raw_rows": raw_n,
        "invalid_price_dropped": int(invalid_price.sum()),
        "clean_rows": len(df),
    }
    return df, stats


def clean_orders(raw: pd.DataFrame, valid_customer_ids: set) -> tuple[pd.DataFrame, dict]:
    df = raw.copy()
    raw_n = len(df)

    df["order_date"] = parse_mixed_date(df["order_date"])
    df["status"] = normalize_text_field(df["status"], STATUS_CANON)
    df["channel"] = normalize_text_field(df["channel"], CHANNEL_CANON)

    orphan_customer = ~df["customer_id"].isin(valid_customer_ids)
    missing_date = df["order_date"].isna()
    drop_mask = orphan_customer | missing_date
    stats = {
        "raw_rows": raw_n,
        "orphan_customer_ref_dropped": int(orphan_customer.sum()),
        "unparseable_date_dropped": int((missing_date & ~orphan_customer).sum()),
        "clean_rows": raw_n - int(drop_mask.sum()),
    }
    return df[~drop_mask], stats


def clean_order_items(raw: pd.DataFrame, valid_order_ids: set, valid_product_ids: set) -> tuple[pd.DataFrame, dict]:
    df = raw.copy()
    raw_n = len(df)

    before_dedup = len(df)
    df = df.drop_duplicates(subset="order_item_id", keep="first")
    dup_dropped = before_dedup - len(df)

    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce")
    df["unit_price"] = parse_money(df["unit_price"])
    df["discount"] = pd.to_numeric(df["discount"], errors="coerce")

    orphan_order = ~df["order_id"].isin(valid_order_ids)
    orphan_product = ~df["product_id"].isin(valid_product_ids)
    bad_quantity = df["quantity"].isna() | (df["quantity"] < QUANTITY_MIN) | (df["quantity"] > QUANTITY_MAX)
    bad_price = df["unit_price"].isna() | (df["unit_price"] <= 0)
    bad_discount = df["discount"].isna() | (df["discount"] < DISCOUNT_MIN) | (df["discount"] > DISCOUNT_MAX)

    drop_mask = orphan_order | orphan_product | bad_quantity | bad_price | bad_discount
    clean = df[~drop_mask].copy()
    clean["net_amount"] = (clean["quantity"] * clean["unit_price"] * (1 - clean["discount"])).round(2)

    stats = {
        "raw_rows": raw_n,
        "duplicate_rows_dropped": dup_dropped,
        "orphan_order_ref_dropped": int(orphan_order.sum()),
        "orphan_product_ref_dropped": int(orphan_product.sum()),
        "invalid_quantity_dropped": int(bad_quantity.sum()),
        "invalid_price_dropped": int(bad_price.sum()),
        "invalid_discount_dropped": int(bad_discount.sum()),
        "clean_rows": len(clean),
        "usable_rate": round(len(clean) / raw_n * 100, 2),
    }
    return clean, stats


def main():
    engine = get_engine()
    t0 = time.perf_counter()

    raw_customers = pd.read_sql("SELECT * FROM raw_customers", engine)
    raw_products = pd.read_sql("SELECT * FROM raw_products", engine)
    raw_orders = pd.read_sql("SELECT * FROM raw_orders", engine)
    raw_order_items = pd.read_sql("SELECT * FROM raw_order_items", engine)
    t_load = time.perf_counter()

    customers, customers_stats = clean_customers(raw_customers)
    products, products_stats = clean_products(raw_products)
    orders, orders_stats = clean_orders(raw_orders, set(customers["customer_id"]))
    order_items, items_stats = clean_order_items(
        raw_order_items, set(orders["order_id"]), set(products["product_id"]))
    t_clean = time.perf_counter()

    customers.to_sql("clean_customers", engine, if_exists="replace", index=False, chunksize=5000)
    products.to_sql("clean_products", engine, if_exists="replace", index=False, chunksize=5000)
    orders.to_sql("clean_orders", engine, if_exists="replace", index=False, chunksize=5000)
    order_items.to_sql("clean_order_items", engine, if_exists="replace", index=False, chunksize=5000)
    t_write = time.perf_counter()

    print("=" * 60)
    for name, stats in [("customers", customers_stats), ("products", products_stats),
                         ("orders", orders_stats), ("order_items", items_stats)]:
        print(f"[{name}] {stats}")
    print("-" * 60)
    print(f"读取耗时: {t_load - t0:.2f}s | 清洗耗时: {t_clean - t_load:.2f}s | "
          f"写回耗时: {t_write - t_clean:.2f}s | 总耗时: {t_write - t0:.2f}s")
    print(f"order_items 数据可用率（清洗后可用行数 / 原始行数）: {items_stats['usable_rate']}%")
    print("=" * 60)


if __name__ == "__main__":
    main()
