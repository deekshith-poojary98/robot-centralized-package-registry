(() => {
    'use strict';

    const PER_PAGE = 24;
    const SEARCH_DEBOUNCE_MS = 300;
    const THEME_KEY = 'rf-registry-theme';
    const ALLOWED_SORTS = new Set(['downloads', 'recent', 'updated', 'name']);

    const CATEGORY_LABELS = {
        'browser-automation': 'Browser Automation',
        'api-testing': 'API Testing',
        'database': 'Database',
        'mobile-testing': 'Mobile Testing',
        'desktop-automation': 'Desktop Automation',
        'cloud-infrastructure': 'Cloud and Infrastructure',
        'test-data-utilities': 'Test Data and Utilities',
        'reporting-observability': 'Reporting and Observability',
        'cicd-devtools': 'CI/CD and Developer Tools',
        'protocols-messaging': 'Protocols and Messaging',
        'other': 'Other / Unclassified',
    };

    const state = {
        search: '',
        license: '',
        python: '',
        hasGithub: '',
        updated: '',
        category: '',
        sort: 'downloads',
        page: 1,
        total: 0,
        totalPages: 0,
        requestId: 0,
        abortController: null,
        lastUrl: '',
    };

    const els = {};
    let prefersReducedMotion = false;

    function $(id) {
        return document.getElementById(id);
    }

    function escapeHtml(text) {
        if (text == null) return '';
        const div = document.createElement('div');
        div.textContent = String(text);
        return div.innerHTML;
    }

    function formatNumber(num) {
        if (num == null || Number.isNaN(num)) return null;
        if (num >= 1000000) return `${(num / 1000000).toFixed(1)}M`;
        if (num >= 1000) return `${(num / 1000).toFixed(1)}K`;
        return Number(num).toLocaleString();
    }

    function isExternalHomepage(url) {
        if (!url || typeof url !== 'string') return false;
        const trimmed = url.trim();
        if (!trimmed) return false;
        const lower = trimmed.toLowerCase();
        if (lower === 'unknown' || lower === 'none' || lower === 'n/a') return false;
        try {
            const parsed = new URL(trimmed);
            return parsed.protocol === 'http:' || parsed.protocol === 'https:';
        } catch (e) {
            return false;
        }
    }

    const META_ICONS = {
        total: '<path stroke-linecap="round" stroke-linejoin="round" d="M4 19V5m4 14V9m4 10V3m4 16v-8m4 8V7"/>',
        month: '<path stroke-linecap="round" stroke-linejoin="round" d="M8 7V3m8 4V3M5 11h14M6 5h12a2 2 0 012 2v12a2 2 0 01-2 2H6a2 2 0 01-2-2V7a2 2 0 012-2z"/>',
        week: '<path stroke-linecap="round" stroke-linejoin="round" d="M3 17l6-6 4 4 7-8"/><path stroke-linecap="round" stroke-linejoin="round" d="M14 7h6v6"/>',
        updated: '<path stroke-linecap="round" stroke-linejoin="round" d="M12 8v4l3 2m6-2a9 9 0 11-18 0 9 9 0 0118 0z"/>',
        license: '<path stroke-linecap="round" stroke-linejoin="round" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"/>',
        python: '<path stroke-linecap="round" stroke-linejoin="round" d="M8 9l-3 3 3 3m8-6l3 3-3 3M13 5l-2 14"/>',
    };

    const ACTION_ICONS = {
        pypi: '<path stroke-linecap="round" stroke-linejoin="round" d="M21 16V8a2 2 0 00-1-1.73l-7-4a2 2 0 00-2 0l-7 4A2 2 0 003 8v8a2 2 0 001 1.73l7 4a2 2 0 002 0l7-4A2 2 0 0021 16z"/><path stroke-linecap="round" stroke-linejoin="round" d="M3.3 7L12 12l8.7-5M12 22V12"/>',
        github: '<path stroke-linecap="round" stroke-linejoin="round" d="M9 19c-4.3 1.4-4.3-2.5-6-3m12 5v-3.9a3.4 3.4 0 00-.9-2.6c3.1-.3 6.3-1.5 6.3-6.7a5.2 5.2 0 00-1.4-3.6 4.8 4.8 0 00-.1-3.6s-1.1-.3-3.5 1.3a12 12 0 00-6.4 0C7.3 1.9 6.2 2.2 6.2 2.2a4.8 4.8 0 00-.1 3.6A5.2 5.2 0 004.7 9.4c0 5.2 3.2 6.3 6.3 6.7a3.4 3.4 0 00-.9 2.6V22"/>',
        homepage: '<path stroke-linecap="round" stroke-linejoin="round" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14"/>',
        flag: '<path stroke-linecap="round" stroke-linejoin="round" d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1v12z"/><path stroke-linecap="round" stroke-linejoin="round" d="M4 22V15"/>',
    };

    function metaIcon(name) {
        const path = META_ICONS[name];
        if (!path) return '';
        return `<svg class="library-row__meta-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">${path}</svg>`;
    }

    function actionIcon(name) {
        const path = ACTION_ICONS[name];
        if (!path) return '';
        return `<svg class="library-row__action-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">${path}</svg>`;
    }

    function metaItem(icon, label, valueHtml) {
        return `<span class="library-row__meta-item">${metaIcon(icon)}<span><strong>${label}:</strong> ${valueHtml}</span></span>`;
    }

    function formatDate(dateString) {
        if (!dateString) return null;
        try {
            const date = new Date(dateString);
            if (Number.isNaN(date.getTime())) return null;
            const now = new Date();
            const diffDays = Math.ceil(Math.abs(now - date) / (1000 * 60 * 60 * 24));
            if (diffDays <= 1) return 'Today';
            if (diffDays === 2) return 'Yesterday';
            if (diffDays < 7) return `${diffDays} days ago`;
            if (diffDays < 30) {
                const weeks = Math.floor(diffDays / 7);
                return weeks === 1 ? '1 week ago' : `${weeks} weeks ago`;
            }
            if (diffDays < 365) {
                const months = Math.floor(diffDays / 30);
                return months === 1 ? '1 month ago' : `${months} months ago`;
            }
            const years = Math.floor(diffDays / 365);
            return years === 1 ? '1 year ago' : `${years} years ago`;
        } catch (e) {
            return null;
        }
    }

    function formatLicenseDisplay(license) {
        if (!license || !String(license).trim()) return null;
        const raw = String(license).trim();
        const lower = raw.toLowerCase();
        if (lower === 'unknown') return null;
        if (lower.includes('mit')) return { short: 'MIT', full: raw };
        if (lower.includes('apache')) return { short: 'Apache-2.0', full: raw };
        if (lower.includes('bsd')) return { short: 'BSD', full: raw };
        if (lower.includes('lgpl')) return { short: 'LGPL', full: raw };
        if (lower.includes('gpl')) return { short: 'GPL', full: raw };
        if (lower.includes('mpl')) return { short: 'MPL', full: raw };
        return {
            short: raw.length > 36 ? `${raw.slice(0, 33)}…` : raw,
            full: raw,
        };
    }

    function categoryLabel(id) {
        if (!id) return '';
        return CATEGORY_LABELS[id] || id;
    }

    function hasActiveFilters() {
        return Boolean(
            state.search ||
            state.license ||
            state.python ||
            state.hasGithub ||
            state.updated ||
            state.category
        );
    }

    function setResultsMode(active) {
        document.body.classList.toggle('is-results-mode', active);
    }

    function readControlsIntoState() {
        state.search = els.searchInput.value.trim();
        state.license = els.licenseFilter.value;
        state.python = els.pythonFilter.value;
        state.hasGithub = els.githubFilter.value;
        state.updated = els.updatedFilter.value;
        state.category = els.categoryFilter ? els.categoryFilter.value : '';
        const sort = els.sortSelect.value || 'downloads';
        state.sort = ALLOWED_SORTS.has(sort) ? sort : 'downloads';
    }

    function writeStateToControls() {
        els.searchInput.value = state.search;
        els.licenseFilter.value = state.license;
        els.pythonFilter.value = state.python;
        els.githubFilter.value = state.hasGithub;
        els.updatedFilter.value = state.updated;
        if (els.categoryFilter) els.categoryFilter.value = state.category;
        els.sortSelect.value = ALLOWED_SORTS.has(state.sort) ? state.sort : 'downloads';
        els.searchClear.classList.toggle('is-visible', Boolean(state.search));
    }

    function buildUrlFromState() {
        const params = new URLSearchParams();
        if (state.search) params.set('q', state.search);
        if (state.license) params.set('license', state.license);
        if (state.python) params.set('python', state.python);
        if (state.hasGithub) params.set('has_github', state.hasGithub);
        if (state.updated) params.set('updated', state.updated);
        if (state.category) params.set('category', state.category);
        if (state.sort && state.sort !== 'downloads') params.set('sort', state.sort);
        if (state.page > 1) params.set('page', String(state.page));
        const query = params.toString();
        return {
            href: query ? `${window.location.pathname}?${query}` : window.location.pathname,
            display: query ? `?${query}` : window.location.pathname,
        };
    }

    function syncUrl({ push = false } = {}) {
        const next = buildUrlFromState();
        if (next.href === state.lastUrl) return;
        if (push) {
            window.history.pushState({ rfRegistry: true }, '', next.display);
        } else {
            window.history.replaceState({ rfRegistry: true }, '', next.display);
        }
        state.lastUrl = next.href;
    }

    function scrollResultsIntoView() {
        const headerH = document.querySelector('.site-header')?.offsetHeight || 0;
        const panelH = document.querySelector('.search-panel')?.offsetHeight || 0;
        const offset = headerH + panelH + 12;
        const top = els.resultsSection.getBoundingClientRect().top + window.scrollY - offset;
        window.scrollTo({
            top: Math.max(0, top),
            behavior: prefersReducedMotion ? 'auto' : 'smooth',
        });
    }

    function updateFiltersDisclosure() {
        if (!els.filtersDisclosure) return;
        const isNarrow = window.matchMedia('(max-width: 768px)').matches;
        if (!isNarrow) {
            els.filtersDisclosure.open = true;
        }
        const activeCount = [
            state.license,
            state.python,
            state.hasGithub,
            state.updated,
            state.category,
        ].filter(Boolean).length;
        if (els.filtersSummaryHint) {
            els.filtersSummaryHint.textContent = activeCount
                ? `${activeCount} active`
                : 'Refine results'
        }
    }

    function focusResultsStatus() {
        if (!els.resultsCount) return;
        try {
            els.resultsCount.focus({ preventScroll: true });
        } catch (e) { /* ignore */ }
    }

    function loadStateFromUrl() {
        const params = new URLSearchParams(window.location.search);
        state.search = (params.get('q') || params.get('search') || '').trim();
        state.license = params.get('license') || '';
        state.python = params.get('python') || '';
        state.hasGithub = params.get('has_github') || '';
        state.updated = params.get('updated') || '';
        state.category = params.get('category') || '';
        const sort = params.get('sort') || 'downloads';
        state.sort = ALLOWED_SORTS.has(sort) ? sort : 'downloads';
        state.page = Math.max(1, parseInt(params.get('page') || '1', 10) || 1);
        writeStateToControls();
    }

    function buildQueryParams() {
        const params = new URLSearchParams();
        if (state.search) params.set('search', state.search);
        if (state.license) params.set('license', state.license);
        if (state.python) params.set('python', state.python);
        if (state.hasGithub) params.set('has_github', state.hasGithub);
        if (state.updated) params.set('updated_within_days', state.updated);
        if (state.category) params.set('category', state.category);
        params.set('sort', state.sort);
        params.set('page', String(state.page));
        params.set('per_page', String(PER_PAGE));
        return params;
    }

    function renderActiveFilters() {
        // Filters are reflected in the selects; no chip badges.
        els.resetFilters.disabled = !hasActiveFilters();
        updateFiltersDisclosure();
    }

    function announce(message) {
        els.srStatus.textContent = message;
    }

    function showListLoading() {
        els.libraryList.setAttribute('aria-busy', 'true');
        els.libraryList.innerHTML = `
            <div class="state" role="status">
                <div class="spinner" aria-hidden="true"></div>
                <p>Loading libraries…</p>
            </div>
        `;
        els.pagination.classList.add('is-hidden');
    }

    function showListError(message) {
        els.libraryList.setAttribute('aria-busy', 'false');
        els.libraryList.innerHTML = `
            <div class="state" role="alert">
                <h3>Could not load libraries</h3>
                <p>${escapeHtml(message || 'Please try again.')}</p>
                <button type="button" class="btn btn--primary" id="retry-load">Retry</button>
            </div>
        `;
        const retry = $('retry-load');
        if (retry) retry.addEventListener('click', () => loadLibraries({ pushUrl: true }));
        els.pagination.classList.add('is-hidden');
    }

    function renderLibraries(libraries) {
        if (!libraries.length) {
            els.libraryList.innerHTML = `
                <div class="state">
                    <h3>No libraries found</h3>
                    <p>Try a broader search term, or clear filters that require known metadata.</p>
                    <button type="button" class="btn" id="empty-reset">Clear search and filters</button>
                </div>
            `;
            const reset = $('empty-reset');
            if (reset) reset.addEventListener('click', resetAll);
            els.pagination.classList.add('is-hidden');
            return;
        }

        els.libraryList.innerHTML = libraries.map((lib) => {
            const downloadsTotal = formatNumber(lib.downloads_total);
            const downloadsMonth = formatNumber(lib.downloads_last_month);
            const downloadsWeek = formatNumber(lib.downloads_last_week);
            const updated = formatDate(lib.last_update);
            const licenseInfo = formatLicenseDisplay(lib.license);

            const metaParts = [];
            if (downloadsTotal) {
                metaParts.push(metaItem('total', 'Tracked', downloadsTotal));
            }
            if (downloadsMonth) {
                metaParts.push(metaItem('month', 'Last month', downloadsMonth));
            }
            if (downloadsWeek) {
                metaParts.push(metaItem('week', 'Last week', downloadsWeek));
            }
            if (updated) {
                metaParts.push(metaItem('updated', 'Updated', escapeHtml(updated)));
            }
            if (licenseInfo) {
                metaParts.push(
                    metaItem(
                        'license',
                        'License',
                        `<span title="${escapeHtml(licenseInfo.full)}">${escapeHtml(licenseInfo.short)}</span>`
                    )
                );
            }
            if (lib.requires_python) {
                metaParts.push(metaItem('python', 'Python', escapeHtml(lib.requires_python)));
            }

            const actions = [];
            if (lib.pypi_url) {
                actions.push(
                    `<a class="library-row__action" href="${escapeHtml(lib.pypi_url)}" target="_blank" rel="noopener noreferrer" title="Open on PyPI">${actionIcon('pypi')}<span>PyPI</span></a>`
                );
            }
            if (lib.github_url) {
                actions.push(
                    `<a class="library-row__action" href="${escapeHtml(lib.github_url)}" target="_blank" rel="noopener noreferrer" title="Open on GitHub">${actionIcon('github')}<span>GitHub</span></a>`
                );
            } else if (isExternalHomepage(lib.homepage) && lib.homepage !== lib.pypi_url) {
                actions.push(
                    `<a class="library-row__action" href="${escapeHtml(lib.homepage)}" target="_blank" rel="noopener noreferrer" title="Open homepage">${actionIcon('homepage')}<span>Home</span></a>`
                );
            }
            actions.push(
                `<button type="button" class="library-row__action library-row__action--flag" data-flag-package="${escapeHtml(lib.name)}" title="Flag this package">${actionIcon('flag')}<span>Flag</span></button>`
            );

            const description = lib.description && lib.description !== 'No description available'
                ? escapeHtml(lib.description)
                : '<em>No description available</em>';

            return `
                <article class="library-row">
                    <div class="library-row__main">
                        <div class="library-row__title">
                            ${lib.pypi_url
                                ? `<a class="library-row__name" href="${escapeHtml(lib.pypi_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(lib.name)}</a>`
                                : `<span class="library-row__name">${escapeHtml(lib.name)}</span>`}
                            ${lib.version ? `<span class="badge badge--version">${escapeHtml(lib.version)}</span>` : ''}
                            ${lib.primary_category && lib.primary_category !== 'other'
                                ? `<span class="badge badge--category" title="Primary category">${escapeHtml(lib.primary_category_name || categoryLabel(lib.primary_category))}</span>`
                                : ''}
                            ${(lib.secondary_categories || []).slice(0, 1).map((cid, idx) => (
                                `<span class="badge badge--category-secondary" title="Secondary category">${escapeHtml((lib.secondary_category_names && lib.secondary_category_names[idx]) || categoryLabel(cid))}</span>`
                            )).join('')}
                        </div>
                        <p class="library-row__desc">${description}</p>
                        <div class="library-row__meta">${metaParts.join('')}</div>
                    </div>
                    <div class="library-row__actions">${actions.join('')}</div>
                </article>
            `;
        }).join('');
    }

    function renderPagination() {
        if (!state.total || state.totalPages <= 1) {
            els.pagination.classList.add('is-hidden');
            return;
        }

        els.pagination.classList.remove('is-hidden');
        const start = (state.page - 1) * PER_PAGE + 1;
        const end = Math.min(state.page * PER_PAGE, state.total);
        els.paginationStatus.textContent = `Showing ${start}–${end} of ${state.total.toLocaleString()}`;
        els.prevPage.disabled = state.page <= 1;
        els.nextPage.disabled = state.page >= state.totalPages;
        els.pageIndicator.textContent = `Page ${state.page} of ${state.totalPages}`;
    }

    async function loadLibraries({
        preserveScroll = false,
        pushUrl = false,
        fromHistory = false,
        moveFocus = false,
    } = {}) {
        const requestId = ++state.requestId;
        if (state.abortController) {
            state.abortController.abort();
        }
        state.abortController = new AbortController();

        setResultsMode(hasActiveFilters() || state.page > 1);
        renderActiveFilters();
        if (fromHistory) {
            state.lastUrl = window.location.pathname + window.location.search;
        } else {
            syncUrl({ push: pushUrl });
        }
        showListLoading();

        try {
            const response = await fetch(`/api/libraries?${buildQueryParams()}`, {
                signal: state.abortController.signal,
            });
            if (!response.ok) {
                let detail = 'Request failed.';
                try {
                    const err = await response.json();
                    detail = err.error || detail;
                } catch (e) { /* ignore */ }
                throw new Error(detail);
            }
            const data = await response.json();
            if (requestId !== state.requestId) return;

            state.total = data.total || 0;
            state.totalPages = data.total_pages || 0;
            state.page = data.page || state.page;

            const label = state.search
                ? `${state.total.toLocaleString()} ${state.total === 1 ? 'result' : 'results'} for “${state.search}”`
                : `${state.total.toLocaleString()} ${state.total === 1 ? 'library' : 'libraries'}`;
            els.resultsCount.innerHTML = `<strong>${escapeHtml(String(state.total.toLocaleString()))}</strong> ${state.search ? `results for “${escapeHtml(state.search)}”` : (state.total === 1 ? 'library' : 'libraries')}`;
            announce(label);

            renderLibraries(data.libraries || []);
            renderPagination();
            els.libraryList.setAttribute('aria-busy', 'false');

            if (!preserveScroll && document.body.classList.contains('is-results-mode')) {
                scrollResultsIntoView();
            }
            if (moveFocus) {
                focusResultsStatus();
            }
        } catch (error) {
            if (error.name === 'AbortError') return;
            if (requestId !== state.requestId) return;
            console.error(error);
            showListError(error.message);
            announce('Error loading libraries');
        }
    }

    function resetAll() {
        state.search = '';
        state.license = '';
        state.python = '';
        state.hasGithub = '';
        state.updated = '';
        state.category = '';
        state.sort = 'downloads';
        state.page = 1;
        writeStateToControls();
        setResultsMode(false);
        loadLibraries({ preserveScroll: true, pushUrl: true });
        window.scrollTo({
            top: 0,
            behavior: prefersReducedMotion ? 'auto' : 'smooth',
        });
    }

    function renderRankList(libs, container, metric) {
        if (!container) return;
        if (!libs || !libs.length) {
            container.innerHTML = '<li class="stats-rank-list__empty">No packages available</li>';
            return;
        }
        container.innerHTML = libs.map((lib, index) => {
            let meta = '';
            if (metric === 'recent') {
                const updated = formatDate(lib.last_update);
                meta = updated || 'Update date unknown';
            } else if (metric === 'total') {
                const total = formatNumber(lib.downloads_total);
                meta = total ? `${total} total` : 'Downloads unknown';
            } else {
                const month = formatNumber(lib.downloads_last_month);
                meta = month ? `${month} last month` : 'Downloads unknown';
            }
            const href = escapeHtml(lib.pypi_url || '#');
            return `
                <li class="stats-rank-list__item">
                    <span class="stats-rank-list__rank">${index + 1}</span>
                    <a class="stats-rank-list__name" href="${href}" target="_blank" rel="noopener noreferrer">${escapeHtml(lib.name)}</a>
                    <div class="stats-rank-list__meta">${escapeHtml(meta)}</div>
                </li>
            `;
        }).join('');
    }

    function setStatsPanelOpen(open) {
        if (!els.statsPanel || !els.statsToggle) return;
        els.statsPanel.classList.toggle('is-hidden', !open);
        els.statsPanel.hidden = !open;
        els.statsToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    }

    function openFlagDialog(packageName) {
        if (!els.flagDialog || !packageName) return;
        els.flagPackageName.value = packageName;
        els.flagPackageLabel.textContent = packageName;
        els.flagComment.value = '';
        els.flagReason.value = 'not_rf_library';
        els.flagStatus.textContent = '';
        els.flagSubmit.disabled = false;
        if (typeof els.flagDialog.showModal === 'function') {
            els.flagDialog.showModal();
        }
        els.flagComment.focus();
    }

    function closeFlagDialog() {
        if (!els.flagDialog) return;
        if (els.flagDialog.open) els.flagDialog.close();
    }

    async function submitFlag(event) {
        event.preventDefault();
        const packageName = (els.flagPackageName.value || '').trim();
        const reason = els.flagReason.value;
        const comment = (els.flagComment.value || '').trim();
        if (!packageName || !comment) {
            els.flagStatus.textContent = 'Please add a short comment.';
            return;
        }
        els.flagSubmit.disabled = true;
        els.flagStatus.textContent = 'Submitting…';
        try {
            const response = await fetch('/api/flags', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    package_name: packageName,
                    reason,
                    comment,
                }),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(data.error || 'Unable to submit flag');
            }
            els.flagStatus.textContent = 'Thanks — an admin will review this.';
            setTimeout(closeFlagDialog, 700);
        } catch (error) {
            els.flagStatus.textContent = error.message || 'Unable to submit flag';
            els.flagSubmit.disabled = false;
        }
    }

    function pypiUrlFromName(name) {
        const trimmed = (name || '').trim();
        if (!trimmed) return '';
        return `https://pypi.org/project/${encodeURIComponent(trimmed)}/`;
    }

    function packageNameFromPypiUrl(url) {
        const match = String(url || '').trim().match(
            /(?:https?:\/\/)?(?:www\.)?pypi\.org\/project\/([^/#?]+)/i
        );
        return match ? decodeURIComponent(match[1]).replace(/\/+$/, '') : '';
    }

    function syncSubmitNameToUrl() {
        if (!els.submitPackageName || !els.submitPypiUrl) return;
        const name = (els.submitPackageName.value || '').trim();
        if (!name) return;
        const currentUrl = (els.submitPypiUrl.value || '').trim();
        const currentFromUrl = packageNameFromPypiUrl(currentUrl);
        // Only overwrite when empty or still pointing at the previous auto-filled name.
        if (!currentUrl || currentFromUrl.toLowerCase() === name.toLowerCase()
            || currentUrl === pypiUrlFromName(currentFromUrl)) {
            els.submitPypiUrl.value = pypiUrlFromName(name);
        }
    }

    function syncSubmitUrlToName() {
        if (!els.submitPackageName || !els.submitPypiUrl) return;
        const derived = packageNameFromPypiUrl(els.submitPypiUrl.value);
        if (derived && !(els.submitPackageName.value || '').trim()) {
            els.submitPackageName.value = derived;
        } else if (derived) {
            els.submitPackageName.value = derived;
        }
    }

    function openSubmitDialog() {
        if (!els.submitDialog) return;
        els.submitPackageName.value = '';
        if (els.submitPypiUrl) els.submitPypiUrl.value = '';
        els.submitComment.value = '';
        if (els.submitEmail) els.submitEmail.value = '';
        els.submitStatus.textContent = '';
        els.submitSubmit.disabled = false;
        if (typeof els.submitDialog.showModal === 'function') {
            els.submitDialog.showModal();
        }
        els.submitPackageName.focus();
    }

    function closeSubmitDialog() {
        if (!els.submitDialog) return;
        if (els.submitDialog.open) els.submitDialog.close();
    }

    async function submitMissingPackage(event) {
        event.preventDefault();
        let packageName = (els.submitPackageName.value || '').trim();
        let pypiUrl = els.submitPypiUrl ? (els.submitPypiUrl.value || '').trim() : '';
        const comment = (els.submitComment.value || '').trim();
        const email = els.submitEmail ? (els.submitEmail.value || '').trim() : '';

        if (!packageName && pypiUrl) {
            packageName = packageNameFromPypiUrl(pypiUrl);
            if (packageName) els.submitPackageName.value = packageName;
        }
        if (packageName && !pypiUrl) {
            pypiUrl = pypiUrlFromName(packageName);
            if (els.submitPypiUrl) els.submitPypiUrl.value = pypiUrl;
        }

        if (!packageName || !pypiUrl || !comment) {
            els.submitStatus.textContent = 'Package name, PyPI link, and a short comment are required.';
            return;
        }
        els.submitSubmit.disabled = true;
        els.submitStatus.textContent = 'Submitting…';
        try {
            const response = await fetch('/api/submissions', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    package_name: packageName,
                    pypi_url: pypiUrl,
                    comment,
                    submitter_email: email || undefined,
                }),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(data.error || 'Unable to submit package');
            }
            els.submitStatus.textContent = 'Thanks — an admin will review this submission.';
            setTimeout(closeSubmitDialog, 900);
        } catch (error) {
            els.submitStatus.textContent = error.message || 'Unable to submit package';
            els.submitSubmit.disabled = false;
        }
    }

    function openFeedbackDialog() {
        if (!els.feedbackDialog) return;
        if (els.feedbackType) els.feedbackType.value = 'suggestion';
        if (els.feedbackMessage) els.feedbackMessage.value = '';
        if (els.feedbackEmail) els.feedbackEmail.value = '';
        if (els.feedbackStatus) els.feedbackStatus.textContent = '';
        if (els.feedbackSubmit) els.feedbackSubmit.disabled = false;
        if (typeof els.feedbackDialog.showModal === 'function') {
            els.feedbackDialog.showModal();
        }
        if (els.feedbackMessage) els.feedbackMessage.focus();
    }

    function closeFeedbackDialog() {
        if (!els.feedbackDialog) return;
        if (els.feedbackDialog.open) els.feedbackDialog.close();
    }

    async function submitFeedback(event) {
        event.preventDefault();
        const type = (els.feedbackType && els.feedbackType.value) || 'suggestion';
        const message = (els.feedbackMessage.value || '').trim();
        const email = els.feedbackEmail ? (els.feedbackEmail.value || '').trim() : '';
        if (!message) {
            els.feedbackStatus.textContent = 'Please enter a short message.';
            return;
        }
        els.feedbackSubmit.disabled = true;
        els.feedbackStatus.textContent = 'Sending…';
        try {
            const response = await fetch('/api/feedback', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    type,
                    message,
                    email: email || undefined,
                    page_url: window.location.href,
                }),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(data.error || 'Unable to send feedback');
            }
            els.feedbackStatus.textContent = 'Thanks — an admin will review this.';
            setTimeout(closeFeedbackDialog, 800);
        } catch (error) {
            els.feedbackStatus.textContent = error.message || 'Unable to send feedback';
            els.feedbackSubmit.disabled = false;
        }
    }

    async function loadStatsAndRankings() {
        try {
            const [trendingRes, topRes, recentRes] = await Promise.all([
                fetch('/api/trending?limit=5'),
                fetch('/api/top?limit=5'),
                fetch('/api/recent?limit=5'),
            ]);
            const trending = await trendingRes.json();
            const top = await topRes.json();
            const recent = await recentRes.json();

            renderRankList(trending.libraries || [], els.statsTrendingList, 'month');
            renderRankList(top.libraries || [], els.statsTopList, 'total');
            renderRankList(recent.libraries || [], els.statsRecentList, 'recent');
        } catch (error) {
            console.error(error);
            const rankFail = '<li class="stats-rank-list__empty">Unable to load packages</li>';
            if (els.statsTrendingList) els.statsTrendingList.innerHTML = rankFail;
            if (els.statsTopList) els.statsTopList.innerHTML = rankFail;
            if (els.statsRecentList) els.statsRecentList.innerHTML = rankFail;
        }
    }

    function bindEvents() {
        let searchTimer = null;

        els.searchInput.addEventListener('input', () => {
            els.searchClear.classList.toggle('is-visible', Boolean(els.searchInput.value));
            clearTimeout(searchTimer);
            searchTimer = setTimeout(() => {
                readControlsIntoState();
                state.page = 1;
                loadLibraries({ pushUrl: true });
            }, SEARCH_DEBOUNCE_MS);
        });

        els.searchForm.addEventListener('submit', (event) => {
            event.preventDefault();
            clearTimeout(searchTimer);
            readControlsIntoState();
            state.page = 1;
            loadLibraries({ pushUrl: true, moveFocus: true });
        });

        els.searchClear.addEventListener('click', () => {
            els.searchInput.value = '';
            readControlsIntoState();
            state.page = 1;
            loadLibraries({ pushUrl: true });
            els.searchInput.focus();
        });

        [
            els.licenseFilter,
            els.pythonFilter,
            els.githubFilter,
            els.updatedFilter,
            els.categoryFilter,
        ].forEach((el) => {
            if (!el) return;
            el.addEventListener('change', () => {
                readControlsIntoState();
                state.page = 1;
                loadLibraries({ pushUrl: true, moveFocus: true });
            });
        });

        els.sortSelect.addEventListener('change', () => {
            readControlsIntoState();
            state.page = 1;
            loadLibraries({ pushUrl: true, moveFocus: true });
        });

        els.resetFilters.addEventListener('click', resetAll);

        els.prevPage.addEventListener('click', () => {
            if (state.page <= 1) return;
            state.page -= 1;
            loadLibraries({ pushUrl: true, moveFocus: true });
        });

        els.nextPage.addEventListener('click', () => {
            if (state.page >= state.totalPages) return;
            state.page += 1;
            loadLibraries({ pushUrl: true, moveFocus: true });
        });

        els.libraryList.addEventListener('click', (event) => {
            const button = event.target.closest('[data-flag-package]');
            if (!button) return;
            openFlagDialog(button.getAttribute('data-flag-package'));
        });

        if (els.flagClose) {
            els.flagClose.addEventListener('click', closeFlagDialog);
        }
        if (els.flagCancel) {
            els.flagCancel.addEventListener('click', closeFlagDialog);
        }
        if (els.flagForm) {
            els.flagForm.addEventListener('submit', submitFlag);
        }
        if (els.flagDialog) {
            els.flagDialog.addEventListener('cancel', (event) => {
                event.preventDefault();
                closeFlagDialog();
            });
        }

        if (els.submitPackageOpen) {
            els.submitPackageOpen.addEventListener('click', openSubmitDialog);
        }
        if (els.submitClose) {
            els.submitClose.addEventListener('click', closeSubmitDialog);
        }
        if (els.submitCancel) {
            els.submitCancel.addEventListener('click', closeSubmitDialog);
        }
        if (els.submitForm) {
            els.submitForm.addEventListener('submit', submitMissingPackage);
        }
        if (els.submitPackageName) {
            els.submitPackageName.addEventListener('input', syncSubmitNameToUrl);
            els.submitPackageName.addEventListener('change', syncSubmitNameToUrl);
        }
        if (els.submitPypiUrl) {
            els.submitPypiUrl.addEventListener('change', syncSubmitUrlToName);
            els.submitPypiUrl.addEventListener('blur', syncSubmitUrlToName);
        }
        if (els.submitDialog) {
            els.submitDialog.addEventListener('cancel', (event) => {
                event.preventDefault();
                closeSubmitDialog();
            });
        }

        if (els.feedbackOpen) {
            els.feedbackOpen.addEventListener('click', openFeedbackDialog);
        }
        if (els.feedbackClose) {
            els.feedbackClose.addEventListener('click', closeFeedbackDialog);
        }
        if (els.feedbackCancel) {
            els.feedbackCancel.addEventListener('click', closeFeedbackDialog);
        }
        if (els.feedbackForm) {
            els.feedbackForm.addEventListener('submit', submitFeedback);
        }
        if (els.feedbackDialog) {
            els.feedbackDialog.addEventListener('cancel', (event) => {
                event.preventDefault();
                closeFeedbackDialog();
            });
        }

        els.browseLink.addEventListener('click', (event) => {
            event.preventDefault();
            setStatsPanelOpen(false);
            resetAll();
            scrollResultsIntoView();
        });

        if (els.themeToggle) {
            els.themeToggle.addEventListener('click', toggleTheme);
        }

        if (els.statsToggle) {
            els.statsToggle.addEventListener('click', (event) => {
                event.stopPropagation();
                const open = els.statsToggle.getAttribute('aria-expanded') !== 'true';
                setStatsPanelOpen(open);
            });
        }

        document.addEventListener('click', (event) => {
            if (!els.statsMenu) return;
            if (!els.statsMenu.contains(event.target)) {
                setStatsPanelOpen(false);
            }
        });

        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') {
                setStatsPanelOpen(false);
            }
        });

        window.addEventListener('popstate', () => {
            loadStateFromUrl();
            loadLibraries({ preserveScroll: true, fromHistory: true, moveFocus: true });
        });

        window.addEventListener('resize', () => {
            updateFiltersDisclosure();
        });
    }

    function getPreferredTheme() {
        try {
            const stored = localStorage.getItem(THEME_KEY);
            if (stored === 'light' || stored === 'dark') return stored;
        } catch (e) { /* ignore */ }
        return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }

    function syncFavicon(theme) {
        const icons = window.__rfFavicons;
        if (!icons) return;
        const href = theme === 'dark' ? icons.dark : icons.light;
        if (!href) return;
        let link = document.getElementById('site-favicon');
        if (!link) {
            link = document.createElement('link');
            link.id = 'site-favicon';
            link.rel = 'icon';
            link.type = 'image/svg+xml';
            document.head.appendChild(link);
        }
        if (link.getAttribute('href') !== href) {
            link.setAttribute('href', href);
        }
    }

    function applyTheme(theme) {
        const next = theme === 'dark' ? 'dark' : 'light';
        document.documentElement.setAttribute('data-theme', next);
        try {
            localStorage.setItem(THEME_KEY, next);
        } catch (e) { /* ignore */ }
        syncFavicon(next);
        if (els.themeToggle) {
            const toDark = next === 'light';
            els.themeToggle.setAttribute(
                'aria-label',
                toDark ? 'Switch to dark theme' : 'Switch to light theme'
            );
            els.themeToggle.setAttribute(
                'title',
                toDark ? 'Switch to dark theme' : 'Switch to light theme'
            );
        }
    }

    function toggleTheme() {
        const current = document.documentElement.getAttribute('data-theme') || getPreferredTheme();
        applyTheme(current === 'dark' ? 'light' : 'dark');
    }

    function cacheElements() {
        els.searchForm = $('search-form');
        els.searchInput = $('search-input');
        els.searchClear = $('search-clear');
        els.licenseFilter = $('license-filter');
        els.pythonFilter = $('python-filter');
        els.githubFilter = $('github-filter');
        els.updatedFilter = $('updated-filter');
        els.categoryFilter = $('category-filter');
        els.sortSelect = $('sort-select');
        els.resetFilters = $('reset-filters');
        els.resultsCount = $('results-count');
        els.libraryList = $('library-list');
        els.pagination = $('pagination');
        els.paginationStatus = $('pagination-status');
        els.pageIndicator = $('page-indicator');
        els.prevPage = $('prev-page');
        els.nextPage = $('next-page');
        els.resultsSection = $('results');
        els.srStatus = $('sr-status');
        els.browseLink = $('browse-link');
        els.themeToggle = $('theme-toggle');
        els.filtersDisclosure = $('filters-disclosure');
        els.filtersSummaryHint = $('filters-summary-hint');
        els.resultsHeading = $('results-heading');
        els.statsMenu = document.querySelector('.stats-menu');
        els.statsToggle = $('stats-toggle');
        els.statsPanel = $('stats-panel');
        els.statsTrendingList = $('stats-trending-list');
        els.statsTopList = $('stats-top-list');
        els.statsRecentList = $('stats-recent-list');
        els.flagDialog = $('flag-dialog');
        els.flagForm = $('flag-form');
        els.flagPackageName = $('flag-package-name');
        els.flagPackageLabel = $('flag-package-label');
        els.flagReason = $('flag-reason');
        els.flagComment = $('flag-comment');
        els.flagStatus = $('flag-status');
        els.flagSubmit = $('flag-submit');
        els.flagClose = $('flag-close');
        els.flagCancel = $('flag-cancel');
        els.submitPackageOpen = $('submit-package-open');
        els.submitDialog = $('submit-dialog');
        els.submitForm = $('submit-form');
        els.submitPackageName = $('submit-package-name');
        els.submitPypiUrl = $('submit-pypi-url');
        els.submitComment = $('submit-comment');
        els.submitEmail = $('submit-email');
        els.submitStatus = $('submit-status');
        els.submitSubmit = $('submit-submit');
        els.submitClose = $('submit-close');
        els.submitCancel = $('submit-cancel');
        els.feedbackOpen = $('feedback-open');
        els.feedbackDialog = $('feedback-dialog');
        els.feedbackForm = $('feedback-form');
        els.feedbackType = $('feedback-type');
        els.feedbackMessage = $('feedback-message');
        els.feedbackEmail = $('feedback-email');
        els.feedbackStatus = $('feedback-status');
        els.feedbackSubmit = $('feedback-submit');
        els.feedbackClose = $('feedback-close');
        els.feedbackCancel = $('feedback-cancel');
    }

    document.addEventListener('DOMContentLoaded', () => {
        prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        cacheElements();
        applyTheme(getPreferredTheme());
        loadStateFromUrl();
        state.lastUrl = window.location.pathname + window.location.search;
        updateFiltersDisclosure();
        // Keep filters collapsed by default on narrow screens to protect viewport.
        if (els.filtersDisclosure && window.matchMedia('(max-width: 768px)').matches) {
            els.filtersDisclosure.open = false;
        }
        bindEvents();
        loadStatsAndRankings();
        loadLibraries({
            preserveScroll: true,
            pushUrl: false,
            moveFocus: Boolean(window.location.search),
        });
    });
})();
