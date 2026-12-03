"""
Flask web application for Robot Framework Library Registry.
"""

from functools import wraps
import os
import secrets
import threading
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / '.env')
load_dotenv(Path(__file__).parent / '.env.local')

from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from backend.categorization import (
    CLASSIFIER_VERSION,
    FILTERABLE_CATEGORY_IDS,
    taxonomy_public,
)
from backend.detector import RFDetector
from backend.pypi_scanner import PyPIScanner
from backend.storage import (
    ALLOWED_SORTS,
    DEFAULT_PER_PAGE,
    FEEDBACK_TYPES,
    FLAG_REASONS,
    LOCKABLE_FIELDS,
    MAX_PER_PAGE,
    SUBMISSION_STATUSES,
    Storage,
    normalize_locked_fields,
)

app = Flask(
    __name__,
    template_folder='frontend/templates',
    static_folder='frontend/static',
)
app.config['JSON_SORT_KEYS'] = False
app.config['SECRET_KEY'] = os.getenv('FLASK_SECRET_KEY') or secrets.token_hex(32)

# MongoDB via MONGODB_URI / MONGODB_DB (see movie-tracker / README).
# Lazy so unit tests can inject mongomock without resolving Atlas SRV on import.
_storage = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = Storage()
    return _storage


class _StorageProxy:
    """Module-level `storage` that supports test reassignment."""

    def _resolve(self):
        return get_storage()

    def __getattr__(self, name):
        return getattr(self._resolve(), name)


storage = _StorageProxy()

ADMIN_TOKEN = os.getenv('ADMIN_TOKEN', '').strip()


def _parse_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _admin_configured() -> bool:
    return bool(ADMIN_TOKEN)


def _request_admin_token() -> str:
    auth = request.headers.get('Authorization', '')
    if auth.lower().startswith('bearer '):
        return auth[7:].strip()
    header_token = request.headers.get('X-Admin-Token', '').strip()
    if header_token:
        return header_token
    if request.is_json:
        body = request.get_json(silent=True) or {}
        if isinstance(body, dict) and body.get('token'):
            return str(body.get('token')).strip()
    return (request.form.get('token') or request.args.get('token') or '').strip()


def _is_admin_authenticated() -> bool:
    if not _admin_configured():
        return False
    if session.get('admin_authenticated') is True:
        return True
    token = _request_admin_token()
    return bool(token) and secrets.compare_digest(token, ADMIN_TOKEN)


def require_admin(view):
    """Protect admin API/HTML routes."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not _admin_configured():
            if request.path.startswith('/api/'):
                return jsonify({
                    'error': 'Admin is not configured. Set ADMIN_TOKEN in the environment.',
                }), 503
            return render_template(
                'admin.html',
                configured=False,
                authenticated=False,
            ), 503
        if not _is_admin_authenticated():
            if request.path.startswith('/api/'):
                return jsonify({'error': 'Unauthorized'}), 401
            return redirect(url_for('admin_login'))
        return view(*args, **kwargs)

    return wrapped


@app.route('/')
def index():
    """Main page with library listing."""
    return render_template('index.html')


@app.route('/api/health')
def health():
    """Liveness check (no database)."""
    return jsonify({'ok': True, 'service': 'rf-registry'})


@app.route('/api/health/db')
def health_db():
    """Mongo connectivity check with short client timeouts."""
    try:
        from backend.mongo import get_mongo_client, get_db_name
        client = get_mongo_client()
        ping = client.admin.command('ping')
        db = client[get_db_name()]
        count = db.libraries.estimated_document_count()
        return jsonify({
            'ok': True,
            'ping': ping.get('ok'),
            'db': get_db_name(),
            'libraries': count,
        })
    except Exception as exc:  # noqa: BLE001 — surface for deploy diagnosis
        return jsonify({
            'ok': False,
            'error': type(exc).__name__,
            'message': str(exc)[:500],
        }), 503


@app.route('/api/libraries')
def get_libraries():
    """Paginated library search with server-side filters and sorting."""
    search_query = request.args.get('search', '').strip()
    min_confidence = _parse_float(request.args.get('min_confidence', 0.0), 0.0)
    if min_confidence < 0:
        min_confidence = 0.0
    if min_confidence > 1:
        min_confidence = 1.0

    license_filter = request.args.get('license', '').strip()
    python_version = request.args.get('python', '').strip()
    has_github = request.args.get('has_github', '').strip().lower()
    if has_github not in ('', 'yes', 'no'):
        return jsonify({'error': 'Invalid has_github. Use yes, no, or omit.'}), 400

    updated_raw = request.args.get('updated_within_days', '').strip()
    updated_within_days = None
    if updated_raw:
        updated_within_days = _parse_int(updated_raw)
        if updated_within_days is None or updated_within_days < 1:
            return jsonify({
                'error': 'Invalid updated_within_days. Use a positive integer.'
            }), 400

    category = request.args.get('category', '').strip().lower()
    if category and category not in FILTERABLE_CATEGORY_IDS:
        return jsonify({
            'error': (
                'Unknown category. Use a taxonomy id such as api-testing, '
                'or omit the parameter. See GET /api/categories.'
            ),
            'categories': sorted(FILTERABLE_CATEGORY_IDS),
        }), 400

    sort = request.args.get('sort', 'downloads').strip().lower() or 'downloads'
    if sort not in ALLOWED_SORTS:
        return jsonify({
            'error': f'Invalid sort. Allowed: {", ".join(sorted(ALLOWED_SORTS))}.'
        }), 400

    # Pagination: prefer page/per_page; accept legacy limit as per_page alias.
    page = _parse_int(request.args.get('page'), 1)
    per_page = _parse_int(request.args.get('per_page'))
    legacy_limit = _parse_int(request.args.get('limit'))
    if per_page is None and legacy_limit is not None:
        per_page = legacy_limit
    if page is None or page < 1:
        page = 1
    if per_page is None:
        per_page = DEFAULT_PER_PAGE
    if per_page < 1:
        return jsonify({'error': 'per_page must be a positive integer.'}), 400
    if per_page > MAX_PER_PAGE:
        per_page = MAX_PER_PAGE

    result = storage.query_libraries(
        search=search_query,
        min_confidence=min_confidence,
        license_filter=license_filter or None,
        python_version=python_version or None,
        has_github=has_github or None,
        updated_within_days=updated_within_days,
        category=category or None,
        sort=sort,
        page=page,
        per_page=per_page,
    )

    # Preserve legacy `total` as total matching rows (not catalog size).
    return jsonify({
        'libraries': result['libraries'],
        'count': result['count'],
        'total': result['total'],
        'page': result['page'],
        'per_page': result['per_page'],
        'total_pages': result['total_pages'],
        'sort': result['sort'],
        'category': category or None,
        'catalog_total': storage.get_library_count(),
    })


@app.route('/api/categories')
def get_categories():
    """Taxonomy definitions and optional live package counts."""
    include_counts = request.args.get('counts', '1').strip().lower() not in (
        '0', 'false', 'no',
    )
    categories = storage.get_categories() if include_counts else taxonomy_public()
    return jsonify({
        'categories': categories,
        'classifier_version': CLASSIFIER_VERSION,
    })


@app.route('/api/stats')
def get_stats():
    """API endpoint to get registry statistics."""
    return jsonify(storage.get_registry_stats())


@app.route('/api/trending')
def get_trending():
    """API endpoint to get trending libraries (last 30 days)."""
    limit = _parse_int(request.args.get('limit'), 6) or 6
    limit = max(1, min(limit, 50))
    libraries = storage.get_trending_libraries(limit=limit)
    return jsonify({
        'libraries': libraries,
        'count': len(libraries),
    })


@app.route('/api/top')
def get_top():
    """API endpoint to get all-time most downloaded libraries."""
    limit = _parse_int(request.args.get('limit'), 6) or 6
    limit = max(1, min(limit, 50))
    libraries = storage.get_top_libraries(limit=limit)
    return jsonify({
        'libraries': libraries,
        'count': len(libraries),
    })


@app.route('/api/recent')
def get_recent():
    """API endpoint to get recently updated libraries."""
    limit = _parse_int(request.args.get('limit'), 6) or 6
    limit = max(1, min(limit, 50))
    libraries = storage.get_recently_updated_libraries(limit=limit)
    return jsonify({
        'libraries': libraries,
        'count': len(libraries),
    })


@app.route('/api/feedback', methods=['POST'])
def create_feedback():
    """Public endpoint: submit a bug report or suggestion for admins."""
    data = request.get_json(silent=True) or {}
    feedback_type = (data.get('type') or data.get('feedback_type') or '').strip().lower()
    message = (data.get('message') or data.get('comment') or '').strip()
    email = (data.get('email') or '').strip() or None
    page_url = (data.get('page_url') or data.get('url') or '').strip() or None

    if feedback_type not in FEEDBACK_TYPES:
        return jsonify({
            'error': f'Invalid type. Allowed: {", ".join(sorted(FEEDBACK_TYPES))}.',
        }), 400
    if not message:
        return jsonify({'error': 'message is required.'}), 400
    if len(message) > 4000:
        return jsonify({'error': 'message must be 4000 characters or fewer.'}), 400

    item = storage.create_feedback(
        feedback_type,
        message,
        email=email,
        page_url=page_url,
    )
    if not item:
        return jsonify({'error': 'Unable to submit feedback.'}), 400
    return jsonify({'feedback': item}), 201


@app.route('/api/flags', methods=['POST'])
def create_flag():
    """Public endpoint: flag a package with a reason and comment."""
    data = request.get_json(silent=True) or {}
    package_name = (data.get('package_name') or '').strip()
    reason = (data.get('reason') or '').strip()
    comment = (data.get('comment') or '').strip()

    if not package_name:
        return jsonify({'error': 'package_name is required.'}), 400
    if reason not in FLAG_REASONS:
        return jsonify({
            'error': f'Invalid reason. Allowed: {", ".join(sorted(FLAG_REASONS))}.'
        }), 400
    if not comment:
        return jsonify({'error': 'comment is required.'}), 400
    if len(comment) > 2000:
        return jsonify({'error': 'comment must be 2000 characters or fewer.'}), 400

    # Allow flagging packages that exist, or names users believe should not be listed.
    flag = storage.create_flag(package_name, reason, comment)
    if not flag:
        return jsonify({'error': 'Unable to create flag.'}), 400
    return jsonify({'flag': flag}), 201


@app.route('/api/submissions', methods=['POST'])
def create_submission():
    """Public endpoint: suggest a missing package for admin review."""
    data = request.get_json(silent=True) or {}
    package_name = (data.get('package_name') or '').strip()
    pypi_url = (data.get('pypi_url') or data.get('pypi_link') or '').strip()
    comment = (data.get('comment') or '').strip()
    submitter_email = (data.get('submitter_email') or data.get('email') or '').strip()

    # Allow submitting with only a PyPI URL; derive the package name from it.
    if not package_name and pypi_url:
        derived = storage.package_name_from_pypi_url(pypi_url)
        if derived:
            package_name = derived

    if not package_name:
        return jsonify({'error': 'package_name is required.'}), 400
    if not storage.is_valid_package_name(package_name):
        return jsonify({
            'error': 'Invalid package_name. Use a PyPI-style name (letters, digits, ., _, -).',
        }), 400
    if not pypi_url:
        pypi_url = storage.normalize_pypi_url(package_name)
    else:
        extracted = storage.package_name_from_pypi_url(pypi_url)
        if not extracted:
            return jsonify({
                'error': 'pypi_url must look like https://pypi.org/project/<package>/',
            }), 400
        if extracted.lower() != package_name.lower():
            return jsonify({
                'error': 'Package name and PyPI link do not refer to the same package.',
            }), 400
        pypi_url = storage.normalize_pypi_url(package_name, pypi_url)
    if not comment:
        return jsonify({'error': 'comment is required.'}), 400
    if len(comment) > 2000:
        return jsonify({'error': 'comment must be 2000 characters or fewer.'}), 400

    if storage.get_library_by_name(package_name):
        return jsonify({
            'error': f'“{package_name}” is already in the registry.',
        }), 409

    if storage.has_open_submission(package_name):
        return jsonify({
            'error': f'“{package_name}” already has an open submission awaiting review.',
        }), 409

    submission = storage.create_submission(
        package_name,
        comment,
        submitter_email=submitter_email or None,
        pypi_url=pypi_url,
    )
    if not submission:
        return jsonify({'error': 'Unable to create submission.'}), 400
    return jsonify({'submission': submission}), 201


# --- Admin UI + API ---------------------------------------------------------


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    """Admin login page (token-based)."""
    if not _admin_configured():
        return render_template(
            'admin.html',
            configured=False,
            authenticated=False,
        ), 503

    error = None
    if request.method == 'POST':
        token = (request.form.get('token') or '').strip()
        if token and secrets.compare_digest(token, ADMIN_TOKEN):
            session['admin_authenticated'] = True
            return redirect(url_for('admin_panel'))
        error = 'Invalid admin token.'

    if _is_admin_authenticated():
        return redirect(url_for('admin_panel'))

    return render_template(
        'admin.html',
        configured=True,
        authenticated=False,
        error=error,
    )


@app.route('/admin/logout', methods=['POST', 'GET'])
def admin_logout():
    session.pop('admin_authenticated', None)
    return redirect(url_for('admin_login'))


@app.route('/admin')
@require_admin
def admin_panel():
    """Admin control panel."""
    return render_template(
        'admin.html',
        configured=True,
        authenticated=True,
    )


@app.route('/api/admin/libraries')
@require_admin
def admin_list_libraries():
    search_query = request.args.get('search', '').strip()
    page = _parse_int(request.args.get('page'), 1) or 1
    per_page = _parse_int(request.args.get('per_page'), 50) or 50
    per_page = max(1, min(per_page, MAX_PER_PAGE))
    needs_review_raw = request.args.get('needs_review', '').strip().lower()
    needs_review = None
    if needs_review_raw in ('1', 'true', 'yes'):
        needs_review = True
    elif needs_review_raw in ('0', 'false', 'no'):
        needs_review = False
    result = storage.query_libraries(
        search=search_query or None,
        min_confidence=0.0,
        needs_review=needs_review,
        sort='name',
        page=page,
        per_page=per_page,
        include_excluded=True,
    )
    return jsonify(result)


@app.route('/api/admin/libraries', methods=['POST'])
@require_admin
def admin_create_library():
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'name is required.'}), 400

    primary = (data.get('primary_category') or data.get('category') or '').strip()
    if primary and primary not in FILTERABLE_CATEGORY_IDS:
        return jsonify({
            'error': 'Invalid primary_category.',
            'categories': sorted(FILTERABLE_CATEGORY_IDS),
        }), 400

    storage.remove_exclusion(name)
    payload = {
        'name': name,
        'version': (data.get('version') or '').strip() or None,
        'description': (data.get('description') or '').strip() or 'No description available',
        'author': (data.get('author') or '').strip() or None,
        'license': (data.get('license') or '').strip() or None,
        'home_page': (data.get('homepage') or data.get('home_page') or '').strip() or None,
        'pypi_url': (
            (data.get('pypi_url') or '').strip()
            or f'https://pypi.org/project/{name}/'
        ),
        'github_url': (data.get('github_url') or '').strip() or None,
        'last_update': (data.get('last_update') or '').strip() or None,
        'requires_python': (data.get('requires_python') or '').strip() or None,
        'downloads_total': data.get('downloads_total'),
        'downloads_last_month': data.get('downloads_last_month'),
        'downloads_last_week': data.get('downloads_last_week'),
        'confidence_score': _parse_float(data.get('confidence_score', 1.0), 1.0),
    }
    ok = storage.add_library(payload)
    if not ok:
        return jsonify({'error': 'Unable to add library (may still be excluded).'}), 400

    if primary:
        library = storage.set_category_override(
            name,
            primary_category=primary,
            secondary_categories=data.get('secondary_categories') or [],
            reason=(data.get('category_reason') or 'Set when adding package').strip(),
            set_by='admin',
        )
    else:
        library = storage.get_library_by_name(name)
    return jsonify({'library': library}), 201


@app.route('/api/admin/libraries/<path:name>', methods=['PUT', 'PATCH'])
@require_admin
def admin_update_library(name):
    data = request.get_json(silent=True) or {}
    # Map homepage alias
    if 'homepage' in data and 'home_page' not in data:
        data = {**data, 'homepage': data.get('homepage')}
    if 'admin_locked_fields' in data:
        data = {
            **data,
            'admin_locked_fields': normalize_locked_fields(
                data.get('admin_locked_fields')
            ),
        }
    updated = storage.update_library(name, data)
    if not updated:
        return jsonify({'error': 'Library not found.'}), 404
    return jsonify({'library': updated})


@app.route('/api/admin/libraries/<path:name>/locks', methods=['PUT', 'POST'])
@require_admin
def admin_set_library_locks(name):
    """Set which metadata fields are protected from crawl overwrites."""
    data = request.get_json(silent=True) or {}
    merge = bool(data.get('merge'))
    fields = data.get('fields', data.get('admin_locked_fields'))
    updated = storage.set_field_locks(name, fields, merge=merge)
    if not updated:
        return jsonify({'error': 'Library not found.'}), 404
    return jsonify({
        'library': updated,
        'admin_locked_fields': updated.get('admin_locked_fields') or [],
        'lockable_fields': sorted(LOCKABLE_FIELDS),
    })


@app.route('/api/admin/libraries/<path:name>/category', methods=['PUT', 'POST'])
@require_admin
def admin_set_library_category(name):
    """Set a manual category override (survives auto reclassification)."""
    data = request.get_json(silent=True) or {}
    primary = (data.get('primary_category') or data.get('category') or '').strip()
    if not primary:
        return jsonify({'error': 'primary_category is required.'}), 400
    if primary not in FILTERABLE_CATEGORY_IDS:
        return jsonify({
            'error': 'Invalid primary_category.',
            'categories': sorted(FILTERABLE_CATEGORY_IDS),
        }), 400
    reason = (data.get('reason') or data.get('admin_note') or 'Admin category override').strip()
    secondary = data.get('secondary_categories') or []
    if isinstance(secondary, str):
        secondary = [s.strip() for s in secondary.split(',') if s.strip()]
    updated = storage.set_category_override(
        name,
        primary_category=primary,
        secondary_categories=secondary,
        reason=reason,
        set_by='admin',
    )
    if not updated:
        return jsonify({'error': 'Library not found.'}), 404
    return jsonify({'library': updated, 'ok': True})


@app.route('/api/admin/libraries/<path:name>/category', methods=['DELETE'])
@require_admin
def admin_clear_library_category(name):
    """Clear manual override and re-run automatic classification."""
    updated = storage.clear_category_override(name)
    if not updated:
        return jsonify({'error': 'Library not found.'}), 404
    return jsonify({'library': updated, 'ok': True})


@app.route('/api/admin/libraries/<path:name>', methods=['DELETE'])
@require_admin
def admin_delete_library(name):
    data = request.get_json(silent=True) or {}
    exclude = data.get('exclude', True)
    if isinstance(exclude, str):
        exclude = exclude.lower() not in ('0', 'false', 'no')
    note = (data.get('admin_note') or 'Removed by admin').strip()
    deleted = storage.delete_library(
        name,
        exclude=bool(exclude),
        exclusion_reason=note,
    )
    if not deleted and not storage.is_excluded(name):
        # Still allow excluding a name that was never indexed.
        if exclude:
            storage.add_exclusion(name, reason=note)
            storage.resolve_open_flags_for_package(
                name, status='resolved_removed', admin_note=note
            )
            return jsonify({'ok': True, 'deleted': False, 'excluded': True})
        return jsonify({'error': 'Library not found.'}), 404

    storage.resolve_open_flags_for_package(
        name, status='resolved_removed', admin_note=note
    )
    return jsonify({'ok': True, 'deleted': deleted, 'excluded': bool(exclude)})


@app.route('/api/admin/flags')
@require_admin
def admin_list_flags():
    status = (request.args.get('status') or 'open').strip().lower()
    if status not in ('open', 'dismissed', 'resolved_removed', 'all'):
        return jsonify({'error': 'Invalid status filter.'}), 400
    flags = storage.list_flags(status=status)
    return jsonify({'flags': flags, 'count': len(flags)})


@app.route('/api/admin/feedback')
@require_admin
def admin_list_feedback():
    status = (request.args.get('status') or 'open').strip().lower()
    if status not in ('open', 'resolved', 'all'):
        return jsonify({'error': 'Invalid status filter.'}), 400
    items = storage.list_feedback(status=status)
    return jsonify({'feedback': items, 'count': len(items)})


@app.route('/api/admin/feedback/<int:feedback_id>/resolve', methods=['POST'])
@require_admin
def admin_resolve_feedback(feedback_id):
    data = request.get_json(silent=True) or {}
    note = (data.get('admin_note') or 'Resolved by admin').strip()
    item = storage.resolve_feedback(feedback_id, admin_note=note)
    if not item:
        return jsonify({'error': 'Feedback not found.'}), 404
    return jsonify({'ok': True, 'deleted': True, 'feedback': item})


@app.route('/api/admin/submissions')
@require_admin
def admin_list_submissions():
    status = (request.args.get('status') or 'open').strip().lower()
    if status not in SUBMISSION_STATUSES and status != 'all':
        return jsonify({
            'error': f'Invalid status. Allowed: all, {", ".join(sorted(SUBMISSION_STATUSES))}.',
        }), 400
    submissions = storage.list_submissions(status=status)
    return jsonify({'submissions': submissions, 'count': len(submissions)})


@app.route('/api/admin/submissions/<int:submission_id>/approve', methods=['POST'])
@require_admin
def admin_approve_submission(submission_id):
    """Approve a missing-package submission: fetch from PyPI and add to registry."""
    submission = storage.get_submission(submission_id)
    if not submission:
        return jsonify({'error': 'Submission not found.'}), 404
    if submission.get('status') != 'open':
        return jsonify({'error': 'Submission is not open.'}), 400

    data = request.get_json(silent=True) or {}
    note = (data.get('admin_note') or f'Approved submission #{submission_id}').strip()
    package_name = submission['package_name']

    scanner = PyPIScanner(rate_limit_delay=0)
    package_info = scanner.get_package_info(package_name)
    if not package_info:
        return jsonify({
            'error': (
                f'Could not fetch “{package_name}” from PyPI. '
                'Check the name and try again.'
            ),
        }), 404

    detector = RFDetector()
    package_info['confidence_score'] = detector.get_confidence_score(package_info)

    storage.remove_exclusion(package_name)
    ok = storage.add_library(package_info)
    if not ok:
        return jsonify({'error': 'Unable to add library to the registry.'}), 400

    # Approved submissions are removed from the queue (not retained).
    deleted = storage.delete_submission(submission_id) or submission
    deleted['status'] = 'approved'
    deleted['admin_note'] = note
    library = storage.get_library_by_name(package_info.get('name') or package_name)
    return jsonify({
        'ok': True,
        'deleted': True,
        'submission': deleted,
        'library': library,
    })


@app.route('/api/admin/submissions/<int:submission_id>/reject', methods=['POST'])
@require_admin
def admin_reject_submission(submission_id):
    submission = storage.get_submission(submission_id)
    if not submission:
        return jsonify({'error': 'Submission not found.'}), 404
    if submission.get('status') != 'open':
        return jsonify({'error': 'Submission is not open.'}), 400

    data = request.get_json(silent=True) or {}
    note = (data.get('admin_note') or 'Rejected by admin').strip()
    # Rejected submissions are removed from the DB entirely.
    deleted = storage.delete_submission(submission_id)
    if not deleted:
        return jsonify({'error': 'Submission not found.'}), 404
    deleted['status'] = 'rejected'
    deleted['admin_note'] = note
    return jsonify({'ok': True, 'deleted': True, 'submission': deleted})


@app.route('/api/admin/flags/<int:flag_id>/dismiss', methods=['POST'])
@require_admin
def admin_dismiss_flag(flag_id):
    data = request.get_json(silent=True) or {}
    note = (data.get('admin_note') or 'Ignored by admin').strip()
    flag = storage.resolve_flag(flag_id, status='dismissed', admin_note=note)
    if not flag:
        return jsonify({'error': 'Flag not found.'}), 404
    return jsonify({'ok': True, 'deleted': True, 'flag': flag})


@app.route('/api/admin/flags/<int:flag_id>/edit', methods=['POST'])
@require_admin
def admin_edit_package_from_flag(flag_id):
    """Update the flagged package (metadata / category) and clear the flag."""
    flag = storage.get_flag(flag_id)
    if not flag:
        return jsonify({'error': 'Flag not found.'}), 404
    if flag.get('status') and flag.get('status') != 'open':
        return jsonify({'error': 'Flag is not open.'}), 400

    data = request.get_json(silent=True) or {}
    name = flag['package_name']
    library = storage.get_library_by_name(name)
    if not library:
        return jsonify({
            'error': f'Package “{name}” is not in the registry. Remove or ignore this flag.',
        }), 404

    # Validate category before mutating metadata so a bad payload cannot
    # partially apply updates and then 400.
    primary = (data.get('primary_category') or data.get('category') or '').strip()
    if primary and primary not in FILTERABLE_CATEGORY_IDS:
        return jsonify({
            'error': 'Invalid primary_category.',
            'categories': sorted(FILTERABLE_CATEGORY_IDS),
        }), 400

    updates = {}
    for key in (
        'version', 'description', 'author', 'license', 'homepage',
        'pypi_url', 'github_url', 'requires_python',
    ):
        if key in data and data.get(key) is not None:
            updates[key] = (data.get(key) or '').strip() or None

    if 'admin_locked_fields' in data:
        updates['admin_locked_fields'] = normalize_locked_fields(
            data.get('admin_locked_fields')
        )
    elif data.get('lock_edited_fields'):
        # Lock only the metadata fields included in this edit.
        updates['admin_locked_fields'] = normalize_locked_fields(
            list(library.get('admin_locked_fields') or [])
            + [key for key in updates if key in LOCKABLE_FIELDS]
        )

    if updates:
        library = storage.update_library(name, updates) or library

    if primary:
        reason = (
            data.get('category_reason')
            or data.get('admin_note')
            or f'Corrected from flag #{flag_id}'
        ).strip()
        library = storage.set_category_override(
            name,
            primary_category=primary,
            secondary_categories=data.get('secondary_categories') or [],
            reason=reason,
            set_by='admin',
        ) or library

    note = (data.get('admin_note') or f'Edited from flag #{flag_id}').strip()
    storage.resolve_flag(flag_id, status='dismissed', admin_note=note)
    return jsonify({
        'ok': True,
        'deleted': True,
        'library': library,
        'package_name': name,
    })


@app.route('/api/admin/flags/<int:flag_id>/remove-package', methods=['POST'])
@require_admin
def admin_remove_package_from_flag(flag_id):
    flag = storage.get_flag(flag_id)
    if not flag:
        return jsonify({'error': 'Flag not found.'}), 404
    data = request.get_json(silent=True) or {}
    reason = flag.get('reason') or ''
    exclusion_defaults = {
        'not_rf_library': (
            'Not a Robot Framework library',
            'not_rf_flag',
        ),
        'spam_or_malware': (
            'Spam or malware concern',
            'spam_malware_flag',
        ),
    }
    default_note, source = exclusion_defaults.get(
        reason,
        (f'Removed due to flag #{flag_id}', 'flag'),
    )
    note = (data.get('admin_note') or default_note).strip()
    name = flag['package_name']
    deleted = storage.delete_library(
        name,
        exclude=True,
        exclusion_reason=note,
        exclusion_source=source,
    )
    if not deleted:
        storage.add_exclusion(name, reason=note, source=source)
    storage.resolve_open_flags_for_package(
        name, status='resolved_removed', admin_note=note
    )
    flag['status'] = 'resolved_removed'
    flag['admin_note'] = note
    return jsonify({
        'ok': True,
        'deleted': deleted,
        'excluded': True,
        'flag': flag,
        'package_name': name,
    })


@app.route('/api/admin/exclusions', methods=['GET'])
@require_admin
def admin_list_exclusions():
    return jsonify({
        'exclusions': storage.list_exclusions(),
        'count': len(storage.get_excluded_names()),
    })


@app.route('/api/admin/exclusions', methods=['POST'])
@require_admin
def admin_add_exclusion():
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or data.get('package_name') or '').strip()
    if not name:
        return jsonify({'error': 'name is required.'}), 400
    reason = (data.get('reason') or 'Added by admin').strip()
    # Remove from catalog if present, then record exclusion.
    deleted = storage.delete_library(name, exclude=True, exclusion_reason=reason)
    if not deleted:
        storage.add_exclusion(name, reason=reason, source='admin')
    storage.resolve_open_flags_for_package(
        name, status='resolved_removed', admin_note=reason
    )
    return jsonify({
        'ok': True,
        'deleted': deleted,
        'name': name,
        'reason': reason,
    }), 201


@app.route('/api/admin/exclusions/<path:name>', methods=['DELETE'])
@require_admin
def admin_remove_exclusion(name):
    removed = storage.remove_exclusion(name)
    if not removed:
        return jsonify({'error': 'Exclusion not found.'}), 404
    return jsonify({'ok': True, 'name': name})


_crawl_thread_lock = threading.Lock()
_crawl_thread = None  # type: threading.Thread | None


def _crawl_thread_running() -> bool:
    return _crawl_thread is not None and _crawl_thread.is_alive()


@app.route('/api/admin/crawls')
@require_admin
def admin_list_crawls():
    limit = _parse_int(request.args.get('limit'), 50) or 50
    limit = max(1, min(limit, 200))
    runs = storage.list_crawl_runs(limit=limit)
    latest = runs[0] if runs else None
    active = storage.get_active_crawl_run()
    return jsonify({
        'runs': runs,
        'count': len(runs),
        'latest': latest,
        'active': active,
        'worker_running': _crawl_thread_running(),
    })


@app.route('/api/admin/crawls/start', methods=['POST'])
@require_admin
def admin_start_crawl():
    """
    Start a PyPI crawl in a background thread.
    Progress is written to crawl history (Admin → Crawls).

    force=True may clear a stale DB "running" row when no local worker is
    alive. It never starts a second in-process crawl while one is running.
    """
    global _crawl_thread
    data = request.get_json(silent=True) or {}
    force = bool(data.get('force'))

    with _crawl_thread_lock:
        # Force cannot stop a live thread — never allow overlapping workers.
        if _crawl_thread_running():
            return jsonify({
                'error': 'A crawl worker is already running in this process.',
                'active': storage.get_active_crawl_run(),
                'worker_running': True,
                'force_allowed': False,
            }), 409

        active = storage.get_active_crawl_run()
        if active and not force:
            return jsonify({
                'error': 'A crawl is already running.',
                'active': active,
                'worker_running': False,
                'force_allowed': True,
            }), 409

        if active and force:
            storage.finish_crawl_run(
                active['id'],
                status='failed',
                error_message='Marked failed so a new admin-triggered crawl could start.',
            )

        def _run_crawl():
            try:
                from backend.crawler import main as crawl_main
                crawl_main()
            except Exception as exc:  # noqa: BLE001 — surface in crawl history / logs
                print(f'Admin-triggered crawl failed: {exc}')

        _crawl_thread = threading.Thread(
            target=_run_crawl,
            name='rf-admin-crawler',
            daemon=True,
        )
        _crawl_thread.start()

    return jsonify({
        'ok': True,
        'started': True,
        'message': 'Crawl started in the background. Refresh Crawls for progress.',
    }), 202


@app.route('/api/admin/crawls/<int:run_id>')
@require_admin
def admin_get_crawl(run_id):
    run = storage.get_crawl_run(run_id, include_events=True)
    if not run:
        return jsonify({'error': 'Crawl run not found.'}), 404
    return jsonify({'run': run})


if __name__ == '__main__':
    port = int(os.getenv('PORT', 5001))  # Default to 5001 to avoid AirPlay conflict
    debug = os.getenv('FLASK_DEBUG', '').strip().lower() in ('1', 'true', 'yes')
    app.run(debug=debug, host='0.0.0.0', port=port)
