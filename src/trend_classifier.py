"""
销售趋势分类模块：把"环比增长率 + 销量规模"封装成一个可复用的分类函数，
不依赖数据库连接，输入输出都是 DataFrame，方便单测和在别的脚本里直接 import 使用。

分类规则（可通过参数调整阈值）：
  高潜力: 环比增长率 >= growth_high 且 销量不是长尾（>= volume_floor）
  滞销:   环比增长率 <= growth_low  或 销量长期在长尾（< volume_floor 且没有增长）
  稳定:   其余
"""
import argparse

import pandas as pd

from db import get_engine


def compute_monthly_category_sales(order_items: pd.DataFrame, orders: pd.DataFrame,
                                     products: pd.DataFrame) -> pd.DataFrame:
    """把清洗后的三张表聚合成 "品类 x 月份" 的销量/成交额矩阵"""
    merged = (order_items
              .merge(orders[["order_id", "order_date", "status"]], on="order_id", how="inner")
              .merge(products[["product_id", "category"]], on="product_id", how="inner"))
    merged = merged[merged["status"] == "completed"].copy()
    merged["order_month"] = pd.to_datetime(merged["order_date"]).dt.to_period("M").astype(str)

    monthly = (merged.groupby(["category", "order_month"], as_index=False)
               .agg(quantity=("quantity", "sum"), revenue=("net_amount", "sum")))
    return monthly.sort_values(["category", "order_month"])


def classify_trend(monthly: pd.DataFrame, growth_high: float = 0.15, growth_low: float = -0.10,
                    volume_floor_percentile: float = 0.25) -> pd.DataFrame:
    """
    输入: compute_monthly_category_sales 的输出（category, order_month, quantity, revenue）
    输出: 每个 category 最新一期的环比增长率、销量分位、分类标签
    """
    monthly = monthly.sort_values(["category", "order_month"]).copy()
    monthly["prev_revenue"] = monthly.groupby("category")["revenue"].shift(1)
    monthly["growth_rate"] = (monthly["revenue"] - monthly["prev_revenue"]) / monthly["prev_revenue"]

    latest = monthly.groupby("category", as_index=False).tail(1).copy()
    volume_floor = latest["quantity"].quantile(volume_floor_percentile)

    def _tier(row):
        if pd.isna(row["growth_rate"]):
            return "数据不足"
        if row["growth_rate"] >= growth_high and row["quantity"] >= volume_floor:
            return "高潜力"
        if row["growth_rate"] <= growth_low or row["quantity"] < volume_floor:
            return "滞销"
        return "稳定"

    latest["tier"] = latest.apply(_tier, axis=1)
    latest["volume_floor_used"] = volume_floor
    return latest[["category", "order_month", "quantity", "revenue", "growth_rate", "tier"]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--growth-high", type=float, default=0.15)
    parser.add_argument("--growth-low", type=float, default=-0.10)
    args = parser.parse_args()

    engine = get_engine()
    order_items = pd.read_sql("SELECT * FROM clean_order_items", engine)
    orders = pd.read_sql("SELECT order_id, order_date, status FROM clean_orders", engine)
    products = pd.read_sql("SELECT product_id, category FROM clean_products", engine)

    monthly = compute_monthly_category_sales(order_items, orders, products)

    # 数据的最后一个自然月往往是不完整的（跑到月中就截止），
    # 直接拿"半个月"跟前面的完整月份比环比会系统性地显示"下滑"，是数据口径问题不是真实趋势，
    # 所以要先判断最新月份是否完整，不完整就从环比计算里剔除。
    completed_dates = pd.to_datetime(orders.loc[orders["status"] == "completed", "order_date"])
    max_date = completed_dates.max()
    period_end = max_date.to_period("M").end_time.normalize()
    if max_date < period_end:
        incomplete_month = max_date.to_period("M").strftime("%Y-%m")
        monthly = monthly[monthly["order_month"] != incomplete_month]
        print(f"提示: {incomplete_month} 数据不完整（只到 {max_date.date()}），已从环比计算中剔除\n")

    result = classify_trend(monthly, growth_high=args.growth_high, growth_low=args.growth_low)

    pd.set_option("display.unicode.east_asian_width", True)
    print(result.sort_values("growth_rate", ascending=False).to_string(index=False))


if __name__ == "__main__":
    main()
