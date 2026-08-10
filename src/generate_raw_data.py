"""
生成一份"看起来像真实业务导出"的脏数据集，写入 MySQL 的 raw_ 前缀表，
供 clean_pipeline.py 清洗。所有随机性用固定 seed，保证可复现。

规模（可用 --scale 调整，默认对应约 55 万条 order_items 明细）：
  customers ~20,000（含约 3% 近重复记录）
  products  ~2,000
  orders    ~180,000
  order_items ~560,000  <- "50万+ 历史交易记录" 对应这张表
"""
import argparse
import time

import numpy as np
import pandas as pd

from db import get_engine

RNG = np.random.default_rng(42)

SURNAMES = list("王李张刘陈杨黄赵周吴徐孙马朱胡林郭何高罗")
GIVEN = list("伟芳娜敏静丽强磊洋艳勇军杰娟涛明超霞平刚萍鹏华雪")
CITIES_CLEAN = ["北京", "上海", "广州", "深圳", "杭州", "成都", "武汉", "西安", "南京", "重庆"]
CATEGORIES_CLEAN = ["数码电器", "家居生活", "服饰鞋包", "美妆个护", "食品生鲜",
                    "母婴玩具", "运动户外", "图书文具", "家电厨具", "宠物用品"]
STATUS_CLEAN = ["completed", "cancelled", "pending", "refunded"]
CHANNELS_CLEAN = ["app", "web", "miniprogram", "offline"]


def _messy_city(city):
    """随机打乱大小写/空白，模拟不同系统导出的城市字段"""
    r = RNG.random()
    if r < 0.15:
        return city.upper()
    if r < 0.30:
        return f" {city} "
    if r < 0.40:
        return city.lower() if city.isascii() else city
    return city


def _messy_phone(i):
    r = RNG.random()
    if r < 0.05:
        return None
    if r < 0.08:
        return ""
    base = f"1{RNG.integers(3, 9)}{RNG.integers(0, 10**9):09d}"
    if r < 0.25:
        return f"{base[:3]}-{base[3:7]}-{base[7:]}"
    if r < 0.32:
        return f"+86 {base}"
    return base


def _messy_date(base_date, fmt_pool):
    r = RNG.random()
    if r < 0.02:
        return None
    if r < 0.04:
        return "unknown"
    fmt = fmt_pool[RNG.integers(0, len(fmt_pool))]
    return base_date.strftime(fmt)


def gen_customers(n):
    ids = np.arange(1, n + 1)
    names = [SURNAMES[RNG.integers(0, len(SURNAMES))] + GIVEN[RNG.integers(0, len(GIVEN))] for _ in ids]
    cities = [_messy_city(CITIES_CLEAN[RNG.integers(0, len(CITIES_CLEAN))]) for _ in ids]
    phones = [_messy_phone(i) for i in ids]
    emails = [f"user{i}@example.com" if RNG.random() > 0.08 else None for i in ids]
    reg_dates = pd.to_datetime("2021-01-01") + pd.to_timedelta(
        RNG.integers(0, 1500, size=n), unit="D")
    fmt_pool = ["%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y"]
    reg_date_strs = [_messy_date(d, fmt_pool) for d in reg_dates]

    df = pd.DataFrame({
        "customer_id": ids,
        "name": names,
        "phone": phones,
        "email": emails,
        "city": cities,
        "register_date": reg_date_strs,
    })

    # 追加约 3% 近重复记录：同一个 customer_id 因为重复导入又出现一次，
    # 部分字段有轻微差异（典型的"没做好幂等"脏数据）
    dup_n = int(n * 0.03)
    dup_idx = RNG.choice(n, size=dup_n, replace=False)
    dup_rows = df.iloc[dup_idx].copy()
    dup_rows["city"] = [_messy_city(CITIES_CLEAN[RNG.integers(0, len(CITIES_CLEAN))]) for _ in range(dup_n)]
    return pd.concat([df, dup_rows], ignore_index=True)


def gen_products(n):
    ids = np.arange(1, n + 1)
    categories = []
    for _ in ids:
        cat = CATEGORIES_CLEAN[RNG.integers(0, len(CATEGORIES_CLEAN))]
        r = RNG.random()
        if r < 0.10:
            cat = cat.upper()
        elif r < 0.18:
            cat = f" {cat}  "
        categories.append(cat)

    base_price = RNG.gamma(shape=2.0, scale=80, size=n) + 10
    price_str = []
    for p in base_price:
        r = RNG.random()
        if r < 0.12:
            price_str.append(f"¥{p:,.2f}")
        else:
            price_str.append(round(float(p), 2))

    cost = np.round(base_price * RNG.uniform(0.4, 0.75, size=n), 2)

    return pd.DataFrame({
        "product_id": ids,
        "product_name": [f"商品{c}{i:05d}" for i, c in zip(ids, categories)],
        "category": categories,
        "price": price_str,
        "cost": cost,
    })


def gen_orders(n, n_customers):
    ids = np.arange(1, n + 1)
    # ~1% 订单引用了不存在的客户（脏外键，比如客户表清理时漏同步）
    customer_ids = RNG.integers(1, n_customers + 1, size=n)
    bad_ref_mask = RNG.random(n) < 0.01
    customer_ids = np.where(bad_ref_mask, RNG.integers(n_customers + 1, n_customers + 500, size=n), customer_ids)

    order_dates = pd.to_datetime("2023-01-01") + pd.to_timedelta(RNG.integers(0, 900, size=n), unit="D")
    fmt_pool = ["%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S"]
    order_date_strs = [_messy_date(d, fmt_pool) for d in order_dates]

    status_variants = {
        "completed": ["completed", "Completed", "COMPLETED", "已完成"],
        "cancelled": ["cancelled", "Cancelled", "已取消"],
        "pending": ["pending", "Pending", "待处理"],
        "refunded": ["refunded", "已退款"],
    }
    status = []
    for _ in ids:
        base = STATUS_CLEAN[RNG.integers(0, len(STATUS_CLEAN))]
        variants = status_variants[base]
        status.append(variants[RNG.integers(0, len(variants))])

    channel_variants = {
        "app": ["app", "APP", "App"],
        "web": ["web", "WEB", "pc"],
        "miniprogram": ["miniprogram", "小程序", "wechat_mini"],
        "offline": ["offline", "线下"],
    }
    channel = []
    for _ in ids:
        base = CHANNELS_CLEAN[RNG.integers(0, len(CHANNELS_CLEAN))]
        variants = channel_variants[base]
        channel.append(variants[RNG.integers(0, len(variants))])

    return pd.DataFrame({
        "order_id": ids,
        "customer_id": customer_ids,
        "order_date": order_date_strs,
        "status": status,
        "channel": channel,
    })


def gen_order_items(n, n_orders, n_products):
    ids = np.arange(1, n + 1)
    order_ids = RNG.integers(1, n_orders + 1, size=n)
    product_ids = RNG.integers(1, n_products + 1, size=n)

    # ~0.8% 明细引用了不存在的订单/商品
    bad_order = RNG.random(n) < 0.004
    bad_product = RNG.random(n) < 0.004
    order_ids = np.where(bad_order, RNG.integers(n_orders + 1, n_orders + 2000, size=n), order_ids)
    product_ids = np.where(bad_product, RNG.integers(n_products + 1, n_products + 2000, size=n), product_ids)

    quantity = RNG.integers(1, 6, size=n).astype(object)
    outlier_mask = RNG.random(n) < 0.003
    neg_mask = RNG.random(n) < 0.002
    quantity[outlier_mask] = RNG.integers(500, 99999, size=outlier_mask.sum())
    quantity[neg_mask] = -RNG.integers(1, 5, size=neg_mask.sum())

    unit_price = RNG.gamma(shape=2.0, scale=80, size=n) + 10
    unit_price_out = []
    for p in unit_price:
        r = RNG.random()
        if r < 0.10:
            unit_price_out.append(f"{p:,.2f} CNY")
        else:
            unit_price_out.append(round(float(p), 2))

    discount = RNG.choice([0, 0, 0, 0.05, 0.1, 0.2, 0.3], size=n)
    bad_discount = RNG.random(n) < 0.001
    discount = np.where(bad_discount, 1.5, discount)  # 明显错误的折扣率

    df = pd.DataFrame({
        "order_item_id": ids,
        "order_id": order_ids,
        "product_id": product_ids,
        "quantity": quantity,
        "unit_price": unit_price_out,
        "discount": discount,
    })

    # ~2.5% 重复行（重复提交/重复导入）
    dup_n = int(n * 0.025)
    dup_idx = RNG.choice(n, size=dup_n, replace=False)
    dup_rows = df.iloc[dup_idx].copy()
    return pd.concat([df, dup_rows], ignore_index=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scale", type=float, default=1.0, help="缩放因子，1.0 对应约55万条order_items")
    args = parser.parse_args()

    n_customers = int(20_000 * args.scale)
    n_products = int(2_000 * args.scale)
    n_orders = int(180_000 * args.scale)
    n_order_items = int(560_000 * args.scale)

    t0 = time.perf_counter()
    customers = gen_customers(n_customers)
    products = gen_products(n_products)
    orders = gen_orders(n_orders, n_customers)
    order_items = gen_order_items(n_order_items, n_orders, n_products)
    print(f"生成完成: customers={len(customers)}, products={len(products)}, "
          f"orders={len(orders)}, order_items={len(order_items)}, "
          f"耗时 {time.perf_counter() - t0:.2f}s")

    engine = get_engine()
    t1 = time.perf_counter()
    customers.to_sql("raw_customers", engine, if_exists="replace", index=False, chunksize=5000)
    products.to_sql("raw_products", engine, if_exists="replace", index=False, chunksize=5000)
    orders.to_sql("raw_orders", engine, if_exists="replace", index=False, chunksize=5000)
    order_items.to_sql("raw_order_items", engine, if_exists="replace", index=False, chunksize=5000)
    print(f"写入 MySQL 完成，耗时 {time.perf_counter() - t1:.2f}s")


if __name__ == "__main__":
    main()
