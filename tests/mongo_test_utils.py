"""Helpers for Mongo-backed unit tests (mongomock, no Atlas required)."""

from __future__ import annotations

import mongomock

from backend.storage import Storage


def make_test_storage() -> Storage:
    client = mongomock.MongoClient()
    return Storage(db=client['rf_registry_test'])
