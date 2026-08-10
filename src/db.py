"""数据库连接封装，统一管理 SQLAlchemy engine。"""
import os
from sqlalchemy import create_engine

DB_HOST = os.environ.get("ECOM_DB_HOST", "127.0.0.1")
DB_PORT = os.environ.get("ECOM_DB_PORT", "3306")
DB_USER = os.environ.get("ECOM_DB_USER", "root")
DB_PASSWORD = os.environ.get("ECOM_DB_PASSWORD", "")
DB_NAME = os.environ.get("ECOM_DB_NAME", "ecommerce_pipeline")


def get_engine(db_name: str = DB_NAME):
    url = f"mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{db_name}?charset=utf8mb4"
    return create_engine(url, pool_recycle=3600)
