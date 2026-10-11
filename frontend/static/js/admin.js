(() => {
    'use strict';

    const els = {};
    let selectedCrawlId = null;
    let crawlsRefreshTimer = null;
    let activeTab = 'submissions';

    function $(id) {
        return document.getElementById(id);
    }

    function escapeHtml(text) {
        if (text == null) return '';
        const div = document.createElement('div');
        div.textContent = String(text);
        return div.innerHTML;
    }

    let statusTimer = null;

    function setStatus(message, kind = 'info') {
        if (!els.status) return;
        const text = (message || '').trim();
        if (!text) {
            els.status.hidden = true;
            els.status.textContent = '';
            els.status.classList.remove('is-error', 'is-success');
            return;
        }
        els.status.hidden = false;
        els.status.textContent = text;
        els.status.classList.toggle('is-error', kind === 'error');
        els.status.classList.toggle('is-success', kind === 'success');
        if (statusTimer) window.clearTimeout(statusTimer);
        statusTimer = window.setTimeout(() => {
            els.status.hidden = true;
        }, 4200);
    }

    function setTabCount(id, count) {
        const el = $(id);
        if (!el) return;
        if (count == null || Number.isNaN(Number(count))) {
            el.hidden = true;
            el.textContent = '';
            return;
        }
        el.hidden = false;
        el.textContent = String(count);
    }

    function emptyState(message) {
        return `<div class="admin-empty">${escapeHtml(message)}</div>`;
    }

    function statusClass(status) {
        const value = String(status || '').toLowerCase();
        if (value === 'open' || value === 'running' || value === 'approved' || value === 'completed') {
            return `badge badge--${value === 'completed' ? 'completed' : value === 'running' ? 'running' : value === 'approved' ? 'approved' : 'open'}`;
        }
        if (value === 'failed' || value === 'rejected') return `badge badge--${value}`;
        if (value === 'dismissed') return 'badge badge--dismissed';
        return 'badge badge--muted';
    }

    async function refreshOverview() {
        try {
            const [subs, flags, crawls, packages] = await Promise.all([
                api('/api/admin/submissions?status=open'),
                api('/api/admin/flags?status=open'),
                api('/api/admin/crawls?limit=1'),
                api('/api/admin/libraries?page=1&per_page=1&sort=name'),
            ]);
            const openSubs = subs.count ?? (subs.submissions || []).length;
            const openFlags = flags.count ?? (flags.flags || []).length;
            const latest = (crawls.runs || [])[0];
            const packageTotal = packages.total ?? (packages.libraries || []).length;

            if (els.kpiSubmissions) els.kpiSubmissions.textContent = String(openSubs);
            if (els.kpiFlags) els.kpiFlags.textContent = String(openFlags);
            if (els.kpiPackages) els.kpiPackages.textContent = Number(packageTotal).toLocaleString();
            if (els.kpiCrawl) {
                els.kpiCrawl.textContent = latest
                    ? `#${latest.id} · ${latest.status || 'unknown'}`
                    : 'None yet';
            }
            setTabCount('tab-count-submissions', openSubs);
            setTabCount('tab-count-flags', openFlags);
        } catch (error) {
            // Overview is optional; keep the panel usable if one endpoint fails.
            console.warn('Admin overview refresh failed', error);
        }
    }

    async function api(url, options = {}) {
        const response = await fetch(url, {
            headers: {
                'Content-Type': 'application/json',
                ...(options.headers || {}),
            },
            credentials: 'same-origin',
            ...options,
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(data.error || `Request failed (${response.status})`);
        }
        return data;
    }

    function reasonLabel(reason) {
        const map = {
            not_rf_library: 'Not an RF library',
            wrong_metadata: 'Wrong metadata',
            spam_or_malware: 'Spam / malware concern',
            other: 'Other',
        };
        return map[reason] || reason;
    }

    function switchTab(tab) {
        activeTab = tab;
        document.querySelectorAll('.admin-tab').forEach((button) => {
            const active = button.getAttribute('data-tab') === tab;
            button.classList.toggle('is-active', active);
            button.setAttribute('aria-selected', active ? 'true' : 'false');
        });
        document.querySelectorAll('.admin-panel').forEach((panel) => {
            const active = panel.getAttribute('data-panel') === tab;
            panel.classList.toggle('is-hidden', !active);
            panel.hidden = !active;
        });
        if (tab === 'submissions') loadSubmissions();
        if (tab === 'flags') loadFlags();
        if (tab === 'crawls') {
            loadCrawls();
            startCrawlsAutoRefresh();
        } else {
            stopCrawlsAutoRefresh();
        }
        if (tab === 'packages') loadPackages();
        if (tab === 'exclusions') loadExclusions();
    }

    function formatWhen(value) {
        if (!value) return '—';
        try {
            return new Date(value).toLocaleString();
        } catch (e) {
            return value;
        }
    }

    function statusBadge(status) {
        const safe = escapeHtml(status || 'unknown');
        return `<span class="${statusClass(status)}">${safe}</span>`;
    }

    function skippedReasonLabel(reason) {
        const map = {
            not_rf: 'Not an RF library',
            excluded: 'Excluded',
            fetch_failed: 'Fetch failed',
            save_failed: 'Save failed',
            not_saved: 'Not saved',
            error: 'Error',
            unknown: 'Unknown',
        };
        return map[reason] || reason || 'Unknown';
    }

    function renderSkippedPackages(run) {
        const skipped = Array.isArray(run.skipped_packages) ? run.skipped_packages : [];
        if (!skipped.length) {
            const count = Number(run.packages_skipped || 0);
            if (count > 0) {
                return `
                    <h3>Skipped packages</h3>
                    <div class="admin-empty" style="min-height:auto;padding:14px">
                        ${count} package${count === 1 ? '' : 's'} skipped, but names were not recorded for this run.
                        Newer crawls store skipped package names automatically.
                    </div>
                `;
            }
            return `
                <h3>Skipped packages</h3>
                <div class="admin-empty" style="min-height:auto;padding:14px">No skipped packages.</div>
            `;
        }

        const byReason = {};
        skipped.forEach((item) => {
            const reason = item.reason || 'unknown';
            if (!byReason[reason]) byReason[reason] = [];
            byReason[reason].push(item.name);
        });

        const groups = Object.keys(byReason).sort().map((reason) => {
            const names = byReason[reason].slice().sort((a, b) =>
                String(a).localeCompare(String(b))
            );
            return `
                <details class="skipped-group" open>
                    <summary>
                        ${escapeHtml(skippedReasonLabel(reason))}
                        <span class="badge badge--muted">${names.length}</span>
                    </summary>
                    <ul class="skipped-list">
                        ${names.map((name) => {
                            const href = `https://pypi.org/project/${encodeURIComponent(name)}/`;
                            return `
                                <li>
                                    <a href="${href}" target="_blank" rel="noopener noreferrer">
                                        ${escapeHtml(name)}
                                    </a>
                                </li>
                            `;
                        }).join('')}
                    </ul>
                </details>
            `;
        }).join('');

        const derivedNote = run.skipped_packages_derived
            ? '<p class="admin-muted">Recovered from this run’s debug artifact (approximate for older crawls).</p>'
            : '';

        return `
            <h3>Skipped packages (${skipped.length})</h3>
            ${derivedNote}
            <div class="skipped-groups">${groups}</div>
        `;
    }

    function startCrawlsAutoRefresh() {
        stopCrawlsAutoRefresh();
        if (!els.crawlsAutoRefresh || !els.crawlsAutoRefresh.checked) return;
        crawlsRefreshTimer = window.setInterval(() => {
            if (activeTab === 'crawls') {
                loadCrawls({ silent: true });
                if (selectedCrawlId) loadCrawlDetail(selectedCrawlId, { silent: true });
            }
        }, 5000);
    }

    function stopCrawlsAutoRefresh() {
        if (crawlsRefreshTimer) {
            window.clearInterval(crawlsRefreshTimer);
            crawlsRefreshTimer = null;
        }
    }

    async function loadCrawls(options = {}) {
        if (!options.silent) {
            els.crawlsList.innerHTML = emptyState('Loading crawl history…');
        }
        try {
            const data = await api('/api/admin/crawls?limit=50');
            const runs = data.runs || [];
            if (!runs.length) {
                els.crawlsList.innerHTML = emptyState(
                    'No crawl runs yet. Start one with python backend/crawler.py'
                );
                els.crawlDetail.innerHTML = emptyState('Select a crawl run to inspect details.');
                return;
            }
            if (!selectedCrawlId && runs[0]) {
                selectedCrawlId = runs[0].id;
            }
            els.crawlsList.innerHTML = runs.map((run) => {
                const selected = Number(run.id) === Number(selectedCrawlId) ? ' is-selected' : '';
                const progress = run.packages_discovered
                    ? `${run.packages_processed || 0}/${run.packages_discovered}`
                    : `${run.packages_processed || 0}`;
                return `
                    <article class="admin-item${selected}" data-crawl-id="${run.id}">
                        <div class="admin-item__main">
                            <div class="admin-item__title">
                                <span class="admin-item__name">Run #${run.id}</span>
                                ${statusBadge(run.status)}
                                <span class="badge badge--muted">${escapeHtml(run.current_phase || '—')}</span>
                            </div>
                            <div class="admin-item__meta">
                                <span>Started ${escapeHtml(formatWhen(run.started_at))}</span>
                                ${run.finished_at ? `<span>Finished ${escapeHtml(formatWhen(run.finished_at))}</span>` : '<span>In progress</span>'}
                            </div>
                            <div class="admin-item__meta">
                                <span>Progress ${escapeHtml(progress)}</span>
                                <span>Detected ${escapeHtml(String(run.packages_detected || 0))}</span>
                                <span>Skipped ${escapeHtml(String(run.packages_skipped || 0))}</span>
                            </div>
                        </div>
                    </article>
                `;
            }).join('');

            if (selectedCrawlId) {
                await loadCrawlDetail(selectedCrawlId, { silent: options.silent });
            }
        } catch (error) {
            els.crawlsList.innerHTML = emptyState(error.message);
        }
    }

    async function loadCrawlDetail(runId, options = {}) {
        if (!els.crawlDetail) return;
        if (!options.silent) {
            els.crawlDetail.innerHTML = emptyState('Loading crawl detail…');
        }
        try {
            const data = await api(`/api/admin/crawls/${runId}`);
            const run = data.run || {};
            const events = run.events || [];
            const stats = [
                ['Status', run.status],
                ['Phase', run.current_phase || '—'],
                ['Workers', run.workers ?? '—'],
                ['Discovered', run.packages_discovered ?? 0],
                ['Processed', run.packages_processed ?? 0],
                ['Detected', run.packages_detected ?? 0],
                ['Skipped', run.packages_skipped ?? 0],
                ['Download retries', run.download_retries ?? 0],
                ['Retries succeeded', run.download_retries_succeeded ?? 0],
                ['Retries failed', run.download_retries_failed ?? 0],
                ['Libraries before', run.library_count_before ?? '—'],
                ['Libraries after', run.library_count_after ?? '—'],
            ];
            const timeline = events.length
                ? events.map((event) => {
                    const levelClass = event.level === 'error'
                        ? ' is-error'
                        : event.level === 'warning'
                            ? ' is-warning'
                            : '';
                    return `
                        <li class="${levelClass.trim()}">
                            <div class="crawl-timeline__meta">
                                ${escapeHtml(formatWhen(event.created_at))}
                                · ${escapeHtml(event.level || 'info')}
                                ${event.phase ? ` · ${escapeHtml(event.phase)}` : ''}
                            </div>
                            <div class="crawl-timeline__msg">${escapeHtml(event.message)}</div>
                        </li>
                    `;
                }).join('')
                : '<li><div class="crawl-timeline__msg">No events recorded yet.</div></li>';

            els.crawlDetail.innerHTML = `
                <h3>Run #${run.id}</h3>
                <div class="admin-item__meta">
                    <span>Started ${escapeHtml(formatWhen(run.started_at))}</span>
                    <span>${run.finished_at ? `Finished ${escapeHtml(formatWhen(run.finished_at))}` : 'In progress…'}</span>
                    ${run.debug_file ? `<span>Debug: <code>${escapeHtml(run.debug_file)}</code></span>` : ''}
                </div>
                ${run.error_message ? `<p class="admin-error">${escapeHtml(run.error_message)}</p>` : ''}
                <dl class="crawl-stats">
                    ${stats.map(([label, value]) => `
                        <div>
                            <dt>${escapeHtml(label)}</dt>
                            <dd>${escapeHtml(String(value))}</dd>
                        </div>
                    `).join('')}
                </dl>
                ${renderSkippedPackages(run)}
                <h3>Event log</h3>
                <ol class="crawl-timeline">${timeline}</ol>
            `;
        } catch (error) {
            els.crawlDetail.innerHTML = emptyState(error.message);
        }
    }

    async function loadSubmissions() {
        els.submissionsList.innerHTML = emptyState('Loading submissions…');
        try {
            const data = await api('/api/admin/submissions?status=open');
            const submissions = data.submissions || [];
            setTabCount('tab-count-submissions', submissions.length);
            if (els.kpiSubmissions) els.kpiSubmissions.textContent = String(submissions.length);
            if (!submissions.length) {
                els.submissionsList.innerHTML = emptyState('No open submissions.');
                return;
            }
            els.submissionsList.innerHTML = submissions.map((item) => {
                const pypiUrl = item.pypi_url
                    || `https://pypi.org/project/${encodeURIComponent(item.package_name)}/`;
                return `
                    <article class="admin-item" data-submission-id="${item.id}">
                        <div class="admin-item__main">
                            <div class="admin-item__title">
                                <span class="admin-item__name">${escapeHtml(item.package_name)}</span>
                            </div>
                            <p class="admin-item__comment">${escapeHtml(item.comment)}</p>
                            <div class="admin-item__meta">
                                <span>#${item.id}</span>
                                <span>${escapeHtml(formatWhen(item.created_at))}</span>
                                ${item.submitter_email ? `<span>${escapeHtml(item.submitter_email)}</span>` : ''}
                                <a href="${escapeHtml(pypiUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(pypiUrl)}</a>
                            </div>
                        </div>
                        <div class="admin-item__actions">
                            <button type="button" class="btn btn--primary btn--small" data-action="approve">Approve &amp; add</button>
                            <button type="button" class="btn btn--small" data-action="reject">Reject</button>
                        </div>
                    </article>
                `;
            }).join('');
        } catch (error) {
            els.submissionsList.innerHTML = emptyState(error.message);
            setStatus(error.message, 'error');
        }
    }

    async function loadFlags() {
        els.flagsList.innerHTML = emptyState('Loading flags…');
        try {
            const data = await api('/api/admin/flags?status=open');
            const flags = data.flags || [];
            setTabCount('tab-count-flags', flags.length);
            if (els.kpiFlags) els.kpiFlags.textContent = String(flags.length);
            if (!flags.length) {
                els.flagsList.innerHTML = emptyState('No open flags.');
                return;
            }
            els.flagsList.innerHTML = flags.map((flag) => {
                const shouldExclude = flag.reason === 'not_rf_library'
                    || flag.reason === 'spam_or_malware';
                const excludeLabel = shouldExclude
                    ? 'Exclude &amp; remove'
                    : 'Remove package';
                const excludeConfirm = flag.reason === 'not_rf_library'
                    ? 'Remove this package and add it to the exclusion list (not an RF library)?'
                    : flag.reason === 'spam_or_malware'
                        ? 'Remove this package and add it to the exclusion list (spam/malware)?'
                        : 'Remove this package from the registry and block re-crawl?';
                return `
                    <article class="admin-item" data-flag-id="${flag.id}" data-flag-reason="${escapeHtml(flag.reason || '')}">
                        <div class="admin-item__main">
                            <div class="admin-item__title">
                                <span class="admin-item__name">${escapeHtml(flag.package_name)}</span>
                                <span class="badge badge--warning">${escapeHtml(reasonLabel(flag.reason))}</span>
                            </div>
                            <p class="admin-item__comment">${escapeHtml(flag.comment)}</p>
                            <div class="admin-item__meta">
                                <span>#${flag.id}</span>
                                <span>${escapeHtml(formatWhen(flag.created_at))}</span>
                            </div>
                        </div>
                        <div class="admin-item__actions">
                            <button type="button" class="btn btn--primary btn--small" data-action="remove" data-confirm="${escapeHtml(excludeConfirm)}">${excludeLabel}</button>
                            <button type="button" class="btn btn--small" data-action="dismiss">Ignore</button>
                        </div>
                    </article>
                `;
            }).join('');
        } catch (error) {
            els.flagsList.innerHTML = emptyState(error.message);
            setStatus(error.message, 'error');
        }
    }

    async function loadPackages() {
        const search = (els.packageSearch.value || '').trim();
        const params = new URLSearchParams({ page: '1', per_page: '50', sort: 'name' });
        if (search) params.set('search', search);
        els.packagesList.innerHTML = emptyState('Loading packages…');
        try {
            const data = await api(`/api/admin/libraries?${params}`);
            const libraries = data.libraries || [];
            if (!search && els.kpiPackages && data.total != null) {
                els.kpiPackages.textContent = Number(data.total).toLocaleString();
            }
            if (!libraries.length) {
                els.packagesList.innerHTML = emptyState('No packages found.');
                return;
            }
            els.packagesList.innerHTML = libraries.map((lib) => `
                <article class="admin-item" data-package-name="${escapeHtml(lib.name)}">
                    <div class="admin-item__main">
                        <div class="admin-item__title">
                            <span class="admin-item__name">${escapeHtml(lib.name)}</span>
                            ${lib.version ? `<span class="badge badge--version">${escapeHtml(lib.version)}</span>` : ''}
                        </div>
                        <p class="admin-item__comment">${escapeHtml(lib.description || 'No description')}</p>
                        <div class="admin-item__meta">
                            ${lib.license ? `<span>License: ${escapeHtml(lib.license)}</span>` : ''}
                            <span>Confidence: ${escapeHtml(String(lib.confidence_score ?? '—'))}</span>
                        </div>
                    </div>
                    <div class="admin-item__actions">
                        <button type="button" class="btn btn--small" data-action="delete-package">Remove</button>
                    </div>
                </article>
            `).join('');
        } catch (error) {
            els.packagesList.innerHTML = emptyState(error.message);
            setStatus(error.message, 'error');
        }
    }

    async function loadExclusions() {
        els.exclusionsList.innerHTML = emptyState('Loading exclusions…');
        try {
            const data = await api('/api/admin/exclusions');
            const exclusions = data.exclusions || [];
            if (!exclusions.length) {
                els.exclusionsList.innerHTML = emptyState('No exclusions yet.');
                return;
            }
            els.exclusionsList.innerHTML = exclusions.map((item) => `
                <article class="admin-item" data-exclusion-name="${escapeHtml(item.name)}">
                    <div class="admin-item__main">
                        <div class="admin-item__title">
                            <span class="admin-item__name">${escapeHtml(item.name)}</span>
                            ${item.source ? `<span class="badge">${escapeHtml(item.source)}</span>` : ''}
                        </div>
                        <div class="admin-item__meta">
                            <span>${escapeHtml(item.reason || 'No reason')}</span>
                            <span>${escapeHtml(formatWhen(item.created_at))}</span>
                        </div>
                    </div>
                    <div class="admin-item__actions">
                        <button type="button" class="btn btn--small" data-action="clear-exclusion">Allow again</button>
                    </div>
                </article>
            `).join('');
        } catch (error) {
            els.exclusionsList.innerHTML = emptyState(error.message);
            setStatus(error.message, 'error');
        }
    }

    function bindEvents() {
        document.querySelectorAll('.admin-tab').forEach((button) => {
            button.addEventListener('click', () => switchTab(button.getAttribute('data-tab')));
        });

        els.refreshSubmissions.addEventListener('click', loadSubmissions);
        els.refreshFlags.addEventListener('click', loadFlags);
        els.refreshCrawls.addEventListener('click', () => loadCrawls());
        els.crawlsAutoRefresh.addEventListener('change', () => {
            if (els.crawlsAutoRefresh.checked && activeTab === 'crawls') {
                startCrawlsAutoRefresh();
            } else {
                stopCrawlsAutoRefresh();
            }
        });
        els.crawlsList.addEventListener('click', (event) => {
            const item = event.target.closest('[data-crawl-id]');
            if (!item) return;
            selectedCrawlId = Number(item.getAttribute('data-crawl-id'));
            loadCrawls({ silent: true });
        });
        els.refreshPackages.addEventListener('click', loadPackages);
        els.packageSearch.addEventListener('keydown', (event) => {
            if (event.key === 'Enter') {
                event.preventDefault();
                loadPackages();
            }
        });
        els.refreshExclusions.addEventListener('click', loadExclusions);

        if (els.exclusionAddForm) {
            els.exclusionAddForm.addEventListener('submit', async (event) => {
                event.preventDefault();
                const name = (els.exclusionName.value || '').trim();
                const reason = (els.exclusionReason.value || '').trim() || 'Added by admin';
                if (!name) return;
                try {
                    await api('/api/admin/exclusions', {
                        method: 'POST',
                        body: JSON.stringify({ name, reason }),
                    });
                    setStatus(`Excluded ${name}`, 'success');
                    els.exclusionAddForm.reset();
                    await loadExclusions();
                    refreshOverview();
                } catch (error) {
                    setStatus(error.message, 'error');
                }
            });
        }

        els.submissionsList.addEventListener('click', async (event) => {
            const button = event.target.closest('[data-action]');
            if (!button) return;
            const item = button.closest('[data-submission-id]');
            if (!item) return;
            const submissionId = item.getAttribute('data-submission-id');
            const action = button.getAttribute('data-action');
            button.disabled = true;
            try {
                if (action === 'approve') {
                    if (!window.confirm('Fetch this package from PyPI and add it to the registry?')) {
                        button.disabled = false;
                        return;
                    }
                    setStatus(`Approving submission #${submissionId}…`);
                    const result = await api(`/api/admin/submissions/${submissionId}/approve`, {
                        method: 'POST',
                        body: JSON.stringify({ admin_note: 'Approved by admin' }),
                    });
                    const name = (result.library && result.library.name) || 'package';
                    setStatus(`Approved and added ${name}`, 'success');
                } else if (action === 'reject') {
                    if (!window.confirm('Reject and permanently delete this submission?')) {
                        button.disabled = false;
                        return;
                    }
                    await api(`/api/admin/submissions/${submissionId}/reject`, {
                        method: 'POST',
                        body: JSON.stringify({ admin_note: 'Rejected by admin' }),
                    });
                    setStatus(`Deleted rejected submission #${submissionId}`, 'success');
                }
                await loadSubmissions();
                refreshOverview();
            } catch (error) {
                setStatus(error.message, 'error');
                button.disabled = false;
            }
        });

        els.flagsList.addEventListener('click', async (event) => {
            const button = event.target.closest('[data-action]');
            if (!button) return;
            const item = button.closest('[data-flag-id]');
            if (!item) return;
            const flagId = item.getAttribute('data-flag-id');
            const action = button.getAttribute('data-action');
            button.disabled = true;
            try {
                if (action === 'dismiss') {
                    await api(`/api/admin/flags/${flagId}/dismiss`, {
                        method: 'POST',
                        body: JSON.stringify({ admin_note: 'Ignored by admin' }),
                    });
                    setStatus(`Ignored flag #${flagId}`, 'success');
                } else if (action === 'remove') {
                    const confirmMsg = button.getAttribute('data-confirm')
                        || 'Remove this package from the registry and block re-crawl?';
                    if (!window.confirm(confirmMsg)) {
                        button.disabled = false;
                        return;
                    }
                    const result = await api(`/api/admin/flags/${flagId}/remove-package`, {
                        method: 'POST',
                        body: JSON.stringify({}),
                    });
                    const pkg = (result && result.package_name) || 'package';
                    setStatus(`Excluded ${pkg} and resolved flag #${flagId}`, 'success');
                }
                await loadFlags();
                refreshOverview();
            } catch (error) {
                setStatus(error.message, 'error');
                button.disabled = false;
            }
        });

        els.packagesList.addEventListener('click', async (event) => {
            const button = event.target.closest('[data-action="delete-package"]');
            if (!button) return;
            const item = button.closest('[data-package-name]');
            const name = item && item.getAttribute('data-package-name');
            if (!name) return;
            if (!window.confirm(`Remove "${name}" and exclude it from future crawls?`)) return;
            button.disabled = true;
            try {
                await api(`/api/admin/libraries/${encodeURIComponent(name)}`, {
                    method: 'DELETE',
                    body: JSON.stringify({ exclude: true }),
                });
                setStatus(`Removed ${name}`, 'success');
                await loadPackages();
                refreshOverview();
            } catch (error) {
                setStatus(error.message, 'error');
                button.disabled = false;
            }
        });

        els.exclusionsList.addEventListener('click', async (event) => {
            const button = event.target.closest('[data-action="clear-exclusion"]');
            if (!button) return;
            const item = button.closest('[data-exclusion-name]');
            const name = item && item.getAttribute('data-exclusion-name');
            if (!name) return;
            button.disabled = true;
            try {
                await api(`/api/admin/exclusions/${encodeURIComponent(name)}`, {
                    method: 'DELETE',
                });
                setStatus(`Cleared exclusion for ${name}`, 'success');
                await loadExclusions();
            } catch (error) {
                setStatus(error.message, 'error');
                button.disabled = false;
            }
        });

        els.addPackageForm.addEventListener('submit', async (event) => {
            event.preventDefault();
            const form = new FormData(els.addPackageForm);
            const payload = Object.fromEntries(form.entries());
            els.addPackageStatus.textContent = 'Saving…';
            try {
                await api('/api/admin/libraries', {
                    method: 'POST',
                    body: JSON.stringify(payload),
                });
                els.addPackageStatus.textContent = `Added ${payload.name}`;
                setStatus(`Added ${payload.name}`, 'success');
                els.addPackageForm.reset();
                await loadPackages();
                refreshOverview();
            } catch (error) {
                els.addPackageStatus.textContent = error.message;
                setStatus(error.message, 'error');
            }
        });
    }

    document.addEventListener('DOMContentLoaded', () => {
        els.submissionsList = $('submissions-list');
        els.refreshSubmissions = $('refresh-submissions');
        els.flagsList = $('flags-list');
        els.refreshFlags = $('refresh-flags');
        els.crawlsList = $('crawls-list');
        els.crawlDetail = $('crawl-detail');
        els.refreshCrawls = $('refresh-crawls');
        els.crawlsAutoRefresh = $('crawls-auto-refresh');
        els.packageSearch = $('package-search');
        els.packagesList = $('packages-list');
        els.refreshPackages = $('refresh-packages');
        els.exclusionsList = $('exclusions-list');
        els.refreshExclusions = $('refresh-exclusions');
        els.exclusionAddForm = $('exclusion-add-form');
        els.exclusionName = $('exclusion-name');
        els.exclusionReason = $('exclusion-reason');
        els.addPackageForm = $('add-package-form');
        els.addPackageStatus = $('add-package-status');
        els.status = $('admin-status');
        els.kpiSubmissions = $('kpi-submissions');
        els.kpiFlags = $('kpi-flags');
        els.kpiCrawl = $('kpi-crawl');
        els.kpiPackages = $('kpi-packages');
        bindEvents();
        refreshOverview();
        loadSubmissions();
    });
})();
