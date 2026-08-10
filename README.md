# 电商数据清洗与自动化分析平台

Python + Pandas + NumPy + MySQL 的数据清洗/报表/趋势分析流水线。个人项目，
目标是把"跨表关联的历史交易明细清洗 + 人工 Excel 报表"这套典型脏活自动化，
并且每一步都有本机真实跑出来的数字（不是估算），见下方"实测结果"。

## 技术栈

Python 3.14 · Pandas 3 · NumPy 2 · MySQL · SQLAlchemy · openpyxl · pytest

## 流水线

```
generate_raw_data.py   生成一份"像真实业务导出"的脏数据集，写入 MySQL raw_* 表
        ↓
clean_pipeline.py       清洗 + 标准化 + 跨表关联校验，写入 MySQL clean_* 表
        ↓
report_generator.py     聚合出多 sheet Excel 报表（总览/按品类/按月/按渠道/TOP50客户）
        ↓
trend_classifier.py     可复用模块：品类环比增长率计算 + 高潜力/稳定/滞销分类
```

## 数据规模

- `raw_order_items`（对应"历史交易记录"）：**574,000** 行，跨 `orders` / `products` 两张表关联
- 数据里故意混入了真实业务场景常见的脏数据：重复导入行、孤儿外键（引用不存在的订单/客户/商品）、
  混合日期格式（`2024-01-01` / `2024/01/01` / `01-01-2024`）、价格字段里混了 `¥1,299.00` 这种字符串、
  异常数量（负数、99999 这种明显录入错误）、品类/状态/渠道字段大小写和空格不一致

## 实测结果（本机跑出来的真实数字，见各脚本输出）

| 步骤 | 耗时 |
|---|---|
| 生成 57.4 万行脏数据并写入 MySQL | 7.2s |
| 清洗 + 跨表校验 + 写回 MySQL | 8.9s |
| 生成 5-sheet Excel 报表 | 2.8s |

| 表 | 原始行数 | 清洗后行数 | 保留率 |
|---|---|---|---|
| customers | 20,600 | 20,000 | 97.1%（近重复记录去重） |
| products | 2,000 | 2,000 | 100% |
| orders | 180,000 | 171,160 | 95.1% |
| **order_items** | **574,000** | **524,878** | **91.4%** |

`order_items` 的保留率没有做到"99%+"，原因是清洗策略偏保守：一个 order_item 只要它所属的 order
因为客户外键找不到 / 日期解析不出来而被剔除，这条明细也会跟着被剔除（级联剔除，占了被删记录的大头），
而不是靠猜测/插补硬凑一个"能用"的假日期或假客户。这是刻意的工程取舍——**宁可少一点，也不引入编造的数据**，
细节和每一步剔除了多少行、为什么剔除，见 `clean_pipeline.py` 运行输出（每张表都会打印明细统计）。

## 可复用的趋势分类模块

`trend_classifier.py` 里的 `classify_trend()` 是纯函数（不依赖数据库连接），输入品类月度销量/成交额，
输出环比增长率和"高潜力/稳定/滞销"标签，阈值可调参数化。单测见 `tests/test_trend_classifier.py`（5个用例，纯逻辑测试不连库）。

实测中还发现并修了一个真实的数据口径坑：数据最后一个自然月是不完整的（只跑到月中），
如果直接拿"半个月"跟前面的完整月份比环比，所有品类都会显示"大幅下滑"——这不是真实趋势，
是统计口径错误。脚本里加了"剔除不完整月份"的判断（`trend_classifier.py` 的 `main()`），
这是从真实跑出来的错误结果里发现并修复的问题，不是预先设计好的。

## 本地运行

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

mysql -u root -e "CREATE DATABASE IF NOT EXISTS ecommerce_pipeline;"
cd src
python generate_raw_data.py      # 生成脏数据
python clean_pipeline.py         # 清洗
python report_generator.py       # 出 Excel 报表 -> ../reports/sales_report.xlsx
python trend_classifier.py       # 品类趋势分类，打印到终端

cd .. && python -m pytest tests/ -v
```

## 目录结构

```
src/
  db.py                 数据库连接封装
  generate_raw_data.py  脏数据生成
  clean_pipeline.py     清洗主流程
  report_generator.py   自动化报表
  trend_classifier.py   可复用的趋势分类模块（含 CLI）
tests/
  test_trend_classifier.py
reports/
  sales_report.xlsx     生成的报表（运行脚本后产出，未纳入版本控制）
```
