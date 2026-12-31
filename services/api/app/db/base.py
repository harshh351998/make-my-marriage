"""Shared SQLAlchemy declarative base, PostgreSQL 18 types, and schema helpers."""

from sqlalchemy import MetaData, func
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import UserDefinedType

MMM_SCHEMA = "mmm"

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class XID8(UserDefinedType[str]):
    """PostgreSQL 64-bit transaction identifier (xid8)."""

    cache_ok = True

    def get_col_spec(self, **kw: object) -> str:
        return "xid8"


# PostgreSQL server-side clock/identity expressions used across foundation models.
PG_GEN_RANDOM_UUID = func.gen_random_uuid()
PG_CLOCK_TIMESTAMP = func.clock_timestamp()
PG_CURRENT_XACT_ID = func.pg_current_xact_id()
PG_BACKEND_PID = func.pg_backend_pid()


class Base(DeclarativeBase):
    """Declarative base bound to the dedicated `mmm` PostgreSQL schema."""

    metadata = MetaData(schema=MMM_SCHEMA, naming_convention=NAMING_CONVENTION)
