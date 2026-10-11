#!/usr/bin/env python3
"""
One-shot: copy libraries (+ related tables) from registry.db into MongoDB Atlas.

Usage:
  python scripts/migrate_sqlite_to_mongo.py
  python scripts/migrate_sqlite_to_mongo.py --db-path registry.db --clear
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / '.env')
load_dotenv(ROOT / '.env.local')

from pymongo import UpdateOne

from backend.storage import Storage


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,),
    ).fetchone()
    return row is not None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--db-path',
        default=str(ROOT / 'registry.db'),
        help='Path to SQLite registry.db',
    )
    parser.add_argument(
        '--clear',
        action='store_true',
        help='Drop Mongo libraries/exclusions/flags/crawl collections first',
    )
    args = parser.parse_args()

    db_path = Path(args.db_path)
    if not db_path.exists():
        print(f'SQLite file not found: {db_path}')
        return 1

    print('Connecting to MongoDB…')
    storage = Storage()
    print(f'Using database: {storage.db.name}')

    if args.clear:
        for name in (
            'libraries',
            'package_exclusions',
            'package_flags',
            'crawl_runs',
            'crawl_run_events',
            'counters',
        ):
            storage.db[name].delete_many({})
        print('Cleared MongoDB collections')

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    libraries = conn.execute('SELECT * FROM libraries').fetchall()
    print(f'Loaded {len(libraries)} libraries from SQLite')

    now = datetime.now().isoformat()
    ops = []
    for row in libraries:
        data = dict(row)
        name = data.get('name')
        if not name or storage.is_excluded(name):
            continue
        doc = {
            'name': name,
            'version': data.get('version'),
            'description': data.get('description'),
            'author': data.get('author'),
            'license': data.get('license'),
            'homepage': data.get('homepage'),
            'pypi_url': data.get('pypi_url'),
            'github_url': data.get('github_url'),
            'last_update': data.get('last_update'),
            'requires_python': data.get('requires_python'),
            'downloads_total': data.get('downloads_total'),
            'downloads_last_month': data.get('downloads_last_month'),
            'downloads_last_week': data.get('downloads_last_week'),
            'confidence_score': data.get('confidence_score') or 0.0,
            'detected_at': data.get('detected_at') or now,
            'updated_at': data.get('updated_at') or now,
        }
        ops.append(
            UpdateOne({'name': name}, {'$set': doc}, upsert=True)
        )

    if ops:
        result = storage.libraries.bulk_write(ops, ordered=False)
        print(
            f'Libraries upserted: matched={result.matched_count} '
            f'upserted={result.upserted_count} modified={result.modified_count}'
        )
    else:
        print('No libraries to migrate')

    if table_exists(conn, 'package_exclusions'):
        rows = conn.execute('SELECT * FROM package_exclusions').fetchall()
        excl_ops = []
        for row in rows:
            data = dict(row)
            excl_ops.append(
                UpdateOne(
                    {'name': data['name']},
                    {
                        '$set': {
                            'name': data['name'],
                            'reason': data.get('reason'),
                            'created_at': data.get('created_at') or now,
                        }
                    },
                    upsert=True,
                )
            )
        if excl_ops:
            storage.exclusions.bulk_write(excl_ops, ordered=False)
        print(f'Migrated {len(excl_ops)} exclusions')

    if table_exists(conn, 'package_flags'):
        rows = conn.execute('SELECT * FROM package_flags ORDER BY id').fetchall()
        max_id = 0
        flag_ops = []
        for row in rows:
            doc = dict(row)
            max_id = max(max_id, int(doc['id']))
            flag_ops.append(
                UpdateOne(
                    {'id': doc['id']},
                    {'$set': {
                        'id': doc['id'],
                        'package_name': doc['package_name'],
                        'reason': doc['reason'],
                        'comment': doc['comment'],
                        'status': doc['status'],
                        'created_at': doc['created_at'],
                        'resolved_at': doc.get('resolved_at'),
                        'admin_note': doc.get('admin_note'),
                    }},
                    upsert=True,
                )
            )
        if flag_ops:
            storage.flags.bulk_write(flag_ops, ordered=False)
        if max_id:
            storage.counters.update_one(
                {'_id': 'package_flags'},
                {'$set': {'seq': max_id}},
                upsert=True,
            )
        print(f'Migrated {len(flag_ops)} flags')

    if table_exists(conn, 'crawl_runs'):
        runs = conn.execute('SELECT * FROM crawl_runs ORDER BY id').fetchall()
        max_run = 0
        run_ops = []
        for row in runs:
            doc = dict(row)
            max_run = max(max_run, int(doc['id']))
            run_ops.append(
                UpdateOne({'id': doc['id']}, {'$set': dict(doc)}, upsert=True)
            )
        if run_ops:
            storage.crawl_runs.bulk_write(run_ops, ordered=False)
        if max_run:
            storage.counters.update_one(
                {'_id': 'crawl_runs'},
                {'$set': {'seq': max_run}},
                upsert=True,
            )
        print(f'Migrated {len(run_ops)} crawl runs')

    if table_exists(conn, 'crawl_run_events'):
        events = conn.execute('SELECT * FROM crawl_run_events ORDER BY id').fetchall()
        max_event = 0
        event_ops = []
        for row in events:
            doc = dict(row)
            max_event = max(max_event, int(doc['id']))
            event_ops.append(
                UpdateOne({'id': doc['id']}, {'$set': dict(doc)}, upsert=True)
            )
        if event_ops:
            storage.crawl_events.bulk_write(event_ops, ordered=False)
        if max_event:
            storage.counters.update_one(
                {'_id': 'crawl_run_events'},
                {'$set': {'seq': max_event}},
                upsert=True,
            )
        print(f'Migrated {len(event_ops)} crawl events')

    conn.close()
    print(f'Done. MongoDB library count: {storage.get_library_count()}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
