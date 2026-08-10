import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from trend_classifier import classify_trend, compute_monthly_category_sales


def _monthly(rows):
    return pd.DataFrame(rows, columns=["category", "order_month", "quantity", "revenue"])


def test_high_potential_needs_growth_and_volume():
    monthly = _monthly([
        ("A", "2024-01", 100, 1000),
        ("A", "2024-02", 130, 1300),  # +30% growth, volume above floor
        ("B", "2024-01", 100, 1000),
        ("B", "2024-02", 105, 1050),  # +5% growth -> not high-potential
    ])
    result = classify_trend(monthly, growth_high=0.15, growth_low=-0.10, volume_floor_percentile=0.0)
    tiers = dict(zip(result["category"], result["tier"]))
    assert tiers["A"] == "高潜力"
    assert tiers["B"] == "稳定"


def test_declining_category_is_tagged_slow_moving():
    monthly = _monthly([
        ("C", "2024-01", 100, 1000),
        ("C", "2024-02", 60, 600),  # -40% growth
    ])
    result = classify_trend(monthly, growth_high=0.15, growth_low=-0.10)
    assert result.iloc[0]["tier"] == "滞销"


def test_low_volume_is_slow_moving_even_with_flat_growth():
    monthly = _monthly([
        ("D", "2024-01", 1000, 10000),
        ("D", "2024-02", 1000, 10000),  # 0% growth but tiny volume vs peer
        ("E", "2024-01", 10, 100),
        ("E", "2024-02", 10, 100),
    ])
    result = classify_trend(monthly, growth_high=0.15, growth_low=-0.10, volume_floor_percentile=0.5)
    tiers = dict(zip(result["category"], result["tier"]))
    assert tiers["E"] == "滞销"


def test_first_period_has_no_growth_rate_is_insufficient_data():
    monthly = _monthly([("F", "2024-01", 50, 500)])
    result = classify_trend(monthly)
    assert result.iloc[0]["tier"] == "数据不足"
    assert pd.isna(result.iloc[0]["growth_rate"])


def test_compute_monthly_category_sales_only_counts_completed_orders():
    order_items = pd.DataFrame([
        {"order_item_id": 1, "order_id": 1, "product_id": 1, "quantity": 2, "net_amount": 200.0},
        {"order_item_id": 2, "order_id": 2, "product_id": 1, "quantity": 3, "net_amount": 300.0},
    ])
    orders = pd.DataFrame([
        {"order_id": 1, "order_date": "2024-01-15", "status": "completed"},
        {"order_id": 2, "order_date": "2024-01-20", "status": "cancelled"},
    ])
    products = pd.DataFrame([{"product_id": 1, "category": "数码电器"}])

    monthly = compute_monthly_category_sales(order_items, orders, products)
    assert len(monthly) == 1
    assert monthly.iloc[0]["quantity"] == 2
    assert monthly.iloc[0]["revenue"] == 200.0
