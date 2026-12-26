"""Shared SQLAlchemy declarative base and metadata registry."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# Implemented domain modules import their models here when the first schema is approved.
# This keeps Alembic metadata discovery explicit without a monolithic models.py.
