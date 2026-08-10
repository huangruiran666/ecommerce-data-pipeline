"""
自动化报表模块：读 clean_* 表，产出一份多 sheet 的 Excel 报表，
替代"每次人工在 Excel 里做透视表"的重复劳动。运行一次打印真实耗时。
"""
import time

import pandas as pd

from db import get_engine

OUTPUT_PATH = "../reports/sales_report.xlsx"


def build_report(engine) -> dict:
    order_items = pd.read_sql("SELECT * FROM clean_order_items", engine)
    orders = pd.read_sql("SELECT order_id, customer_id, order_date, status, channel FROM clean_orders", engine)
    products = pd.read_sql("SELECT product_id, product_name, category FROM clean_products", engine)
    customers = pd.read_sql("SELECT customer_id, name, city FROM clean_customers", engine)

    items = (order_items
             .merge(orders, on="order_id", how="inner")
             .merge(products, on="product_id", how="inner"))
    completed = items[items["status"] == "completed"].copy()
    completed["order_month"] = pd.to_datetime(completed["order_date"]).dt.to_period("M").astype(str)

    summary = pd.DataFrame([{
        "统计口径": "仅 status=completed 的订单明细",
        "订单明细行数": len(completed),
        "覆盖商品数": completed["product_id"].nunique(),
        "覆盖客户数": completed["customer_id"].nunique(),
        "总成交额": round(completed["net_amount"].sum(), 2),
    }])

    by_category = (completed.groupby("category", as_index=False)
                    .agg(订单明细数=("order_item_id", "count"),
                         销量=("quantity", "sum"),
                         成交额=("net_amount", "sum"))
                    .sort_values("成交额", ascending=False))
    by_category["成交额"] = by_category["成交额"].round(2)

    by_month = (completed.groupby("order_month", as_index=False)
                .agg(订单明细数=("order_item_id", "count"),
                     成交额=("net_amount", "sum"))
                .sort_values("order_month"))
    by_month["成交额"] = by_month["成交额"].round(2)

    by_channel = (completed.groupby("channel", as_index=False)
                  .agg(订单明细数=("order_item_id", "count"),
                       成交额=("net_amount", "sum"))
                  .sort_values("成交额", ascending=False))
    by_channel["成交额"] = by_channel["成交额"].round(2)

    customer_spend = (completed.merge(customers, on="customer_id", how="left")
                       .groupby(["customer_id", "name", "city"], as_index=False)
                       .agg(成交额=("net_amount", "sum"), 购买次数=("order_id", "nunique"))
                       .sort_values("成交额", ascending=False)
                       .head(50))
    customer_spend["成交额"] = customer_spend["成交额"].round(2)

    return {
        "总览": summary,
        "按品类": by_category,
        "按月份": by_month,
        "按渠道": by_channel,
        "TOP50客户": customer_spend,
    }


def main():
    engine = get_engine()
    t0 = time.perf_counter()
    sheets = build_report(engine)
    t_build = time.perf_counter()

    with pd.ExcelWriter(OUTPUT_PATH, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            df.to_excel(writer, sheet_name=sheet_name, index=False)
    t_write = time.perf_counter()

    print(f"报表已生成: {OUTPUT_PATH}")
    print(f"取数+聚合耗时: {t_build - t0:.2f}s | 写Excel耗时: {t_write - t_build:.2f}s | "
          f"总耗时: {t_write - t0:.2f}s")


if __name__ == "__main__":
    main()
