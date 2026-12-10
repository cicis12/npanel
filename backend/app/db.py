import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def database_url() -> str:
    # No checked-in credentials or implicit production database.
    return os.environ["DATABASE_URL"]


def make_engine():
    return create_engine(database_url(), pool_pre_ping=True)
