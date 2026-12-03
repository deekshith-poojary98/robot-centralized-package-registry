"""
MongoDB client helpers (same env pattern as movie-tracker).

Env:
  MONGODB_URI  – Atlas / server connection string (required for production)
  MONGODB_DB   – database name (default: rf_registry)
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Optional

from pymongo import MongoClient
from pymongo.database import Database


def get_mongo_uri() -> str:
    uri = (os.getenv('MONGODB_URI') or '').strip()
    if not uri:
        raise RuntimeError(
            'MONGODB_URI is not set. Copy it from movie-tracker (.env.local) '
            'or set it in .env — see README.'
        )
    return uri


def get_db_name() -> str:
    return (os.getenv('MONGODB_DB') or 'rf_registry').strip() or 'rf_registry'


def _mongo_client_kwargs() -> dict:
    """Timeouts suitable for Render free instances (gunicorn ~30s worker limit)."""
    return {
        'serverSelectionTimeoutMS': int(os.getenv('MONGO_SERVER_SELECTION_TIMEOUT_MS', '5000')),
        'connectTimeoutMS': int(os.getenv('MONGO_CONNECT_TIMEOUT_MS', '5000')),
        'socketTimeoutMS': int(os.getenv('MONGO_SOCKET_TIMEOUT_MS', '15000')),
    }


@lru_cache(maxsize=1)
def get_mongo_client(uri: Optional[str] = None) -> MongoClient:
    """Process-wide MongoClient (reuse across Flask + crawler workers)."""
    return MongoClient(uri or get_mongo_uri(), **_mongo_client_kwargs())


def get_db(uri: Optional[str] = None, db_name: Optional[str] = None) -> Database:
    client = get_mongo_client(uri) if uri else get_mongo_client()
    return client[db_name or get_db_name()]


def reset_mongo_client_cache() -> None:
    """Clear cached client (tests)."""
    get_mongo_client.cache_clear()
