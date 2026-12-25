from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def normalize_database_url(raw_url: str) -> tuple[str, dict]:
    """Convert Postgres URLs to asyncpg format and handle sslmode for Supabase."""
    url = raw_url.strip()
    connect_args: dict = {}

    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]

    if url.startswith("postgresql+asyncpg://"):
        parts = urlsplit(url)
        query_items = []
        for key, value in parse_qsl(parts.query, keep_blank_values=True):
            if key.lower() == "sslmode":
                if value.lower() in {"require", "verify-ca", "verify-full"}:
                    connect_args["ssl"] = value.lower()
                elif value.lower() == "disable":
                    connect_args["ssl"] = False
            else:
                query_items.append((key, value))
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query_items), parts.fragment))
        # Safe with Supabase PgBouncer poolers (session or transaction mode).
        connect_args["statement_cache_size"] = 0

    return url, connect_args


def make_engine(raw_url: str) -> AsyncEngine:
    url, connect_args = normalize_database_url(raw_url)
    kwargs: dict = {"connect_args": connect_args, "future": True}

    if not url.startswith("sqlite"):
        # Keep the pool small for Supabase free-tier connection limits.
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 5
        kwargs["pool_pre_ping"] = True

    return create_async_engine(url, **kwargs)


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
