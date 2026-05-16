/* ══════════════════════════════════════════════════════════
   NEXUS Dashboard — Application Logic
   Real API calls, real-time updates, zero mock data.
   ══════════════════════════════════════════════════════════ */

// ── State ──────────────────────────────────────────────────
let authToken = TOKEN || localStorage.getItem('nexus_token') || '';
let currentRepoId = null;
let refreshInterval = null;

// ── Init ───────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
    // Store token from OAuth redirect
    const urlParams = new URLSearchParams(window.location.search);
    const urlToken = urlParams.get('token');
    if (urlToken) {
        authToken = urlToken;
        localStorage.setItem('nexus_token', urlToken);
        // Clean URL
        window.history.replaceState({}, '', '/dashboard');
    }

    if (!authToken) {
        window.location.href = '/';
        return;
    }

    // Navigation
    document.querySelectorAll('.nav-item').forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const section = item.dataset.section;
            switchSection(section);
        });
    });

    // Initial load
    loadDashboard();
    loadRepos();
    loadJobs();
    loadCloneReports();

    // Auto-refresh every 5 seconds
    refreshInterval = setInterval(() => {
        loadDashboard();
        loadJobs();
        loadCloneReports();
    }, 5000);
});

// ── API Helper ─────────────────────────────────────────────
async function api(path, options = {}) {
    const resp = await fetch(path, {
        ...options,
        headers: {
            'Authorization': `Bearer ${authToken}`,
            'Content-Type': 'application/json',
            ...options.headers,
        },
    });

    if (resp.status === 401) {
        localStorage.removeItem('nexus_token');
        window.location.href = '/';
        return null;
    }

    if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `API error: ${resp.status}`);
    }

    return resp.json();
}

// ── Navigation ─────────────────────────────────────────────
function switchSection(name) {
    document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
    document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));

    document.getElementById(`section-${name}`)?.classList.add('active');
    document.querySelector(`[data-section="${name}"]`)?.classList.add('active');

    if (name === 'repos') loadRepos();
    if (name === 'jobs') loadJobs();
    if (name === 'clone-reports') loadCloneReports();
}

// ── Dashboard Metrics ──────────────────────────────────────
async function loadDashboard() {
    try {
        const data = await api('/api/dashboard');
        if (!data) return;

        document.getElementById('metric-active-repos').textContent = data.active_repos;
        document.getElementById('metric-total-repos').textContent = `of ${data.total_repos} total`;
        document.getElementById('metric-active-jobs').textContent = data.active_jobs;
        document.getElementById('metric-total-jobs').textContent = `of ${data.total_jobs} total`;
        document.getElementById('metric-prs-opened').textContent = data.prs_opened;
        document.getElementById('metric-prs-merged').textContent = `${data.prs_merged} merged`;
        document.getElementById('metric-pass-rate').textContent = `${data.sandbox_pass_rate}%`;

        // Recent PRs table
        const tbody = document.getElementById('recent-prs-table');
        if (data.recent_prs.length === 0) {
            tbody.innerHTML = '<tr><td colspan="6" class="empty-state">No PRs yet. Trigger a job to get started.</td></tr>';
        } else {
            tbody.innerHTML = data.recent_prs.map(pr => `
                <tr>
                    <td style="color:var(--text-primary);font-weight:500">${pr.repo_name}</td>
                    <td>${formatJobType(pr.job_type)}</td>
                    <td><span class="badge badge-${pr.status}">${pr.status}</span></td>
                    <td>${pr.confidence ? Math.round(pr.confidence * 100) + '%' : '—'}</td>
                    <td>${pr.pr_url ? `<a href="${pr.pr_url}" target="_blank" class="pr-link">#${pr.pr_number}</a>` : '—'}</td>
                    <td>${formatTime(pr.created_at)}</td>
                </tr>
            `).join('');
        }
    } catch (e) {
        console.error('Dashboard load failed:', e);
    }
}

// ── Repositories ───────────────────────────────────────────
async function loadRepos() {
    try {
        const repos = await api('/api/repos');
        if (!repos) return;

        const grid = document.getElementById('repos-grid');
        if (repos.length === 0) {
            grid.innerHTML = '<div class="empty-state">No repositories found. Sign in with GitHub to import your repos.</div>';
            return;
        }

        grid.innerHTML = repos.map(repo => `
            <div class="repo-card" id="repo-${repo.id}">
                <div class="repo-card-header">
                    <div>
                        <div class="repo-name">${repo.full_name}</div>
                    </div>
                    <span class="badge ${repo.is_active ? 'badge-pr_opened' : 'badge-failed'}">
                        ${repo.is_active ? 'Active' : 'Inactive'}
                    </span>
                </div>
                <div class="repo-meta">
                    <span>🌿 ${repo.default_branch}</span>
                    <span>📊 ${repo.scan_frequency}</span>
                    ${repo.languages?.length ? `<span>💻 ${repo.languages.join(', ')}</span>` : ''}
                </div>
                <div class="repo-actions">
                    <button class="btn btn-sm btn-secondary" onclick="openConfigModal('${repo.id}', '${repo.full_name}', ${repo.is_active}, '${repo.scan_frequency}', '${repo.slack_webhook_url || ''}', ${repo.auto_merge})">
                        ⚙️ Configure
                    </button>
                    ${repo.is_active ? `
                        <button class="btn btn-sm btn-primary" onclick="openTriggerModal('${repo.id}', '${repo.full_name}')">
                            🚀 Trigger
                        </button>
                    ` : ''}
                </div>
            </div>
        `).join('');
    } catch (e) {
        console.error('Repos load failed:', e);
    }
}

function refreshRepos() { loadRepos(); }

// ── Jobs ───────────────────────────────────────────────────
async function loadJobs() {
    try {
        const filter = document.getElementById('job-status-filter')?.value || '';
        const url = filter ? `/api/jobs?status=${filter}` : '/api/jobs';
        const jobs = await api(url);
        if (!jobs) return;

        const container = document.getElementById('jobs-list');
        if (jobs.length === 0) {
            container.innerHTML = '<div class="empty-state">No jobs found. Trigger a job from the Repositories tab.</div>';
            return;
        }

        container.innerHTML = jobs.map(job => `
            <div class="job-card">
                <div class="job-header">
                    <div class="job-title">
                        ${formatJobType(job.job_type)} — ${job.repo_name || 'Unknown'}
                    </div>
                    <span class="badge badge-${job.status}">${job.status}</span>
                </div>
                ${renderClonePhaseBar(job)}
                <div class="job-meta">
                    <span>Trigger: ${job.trigger}</span>
                    <span>Confidence: ${job.confidence ? Math.round(job.confidence * 100) + '%' : '—'}</span>
                    ${job.pr_url ? `<span><a href="${job.pr_url}" target="_blank" class="pr-link">PR #${job.pr_number}</a></span>` : ''}
                    <span>${formatTime(job.created_at)}</span>
                </div>
                ${renderJobReport(job)}
                ${job.error_message ? `<div style="margin-top:8px;font-size:12px;color:var(--coral)">Error: ${job.error_message}</div>` : ''}
                ${job.hypothesis ? `<div style="margin-top:8px;font-size:12px;color:var(--text-muted)">Hypothesis: ${job.hypothesis.substring(0, 200)}...</div>` : ''}
            </div>
        `).join('');

        // Also update activity log
        const activityLog = document.getElementById('activity-log');
        activityLog.innerHTML = jobs.slice(0, 20).map(job => `
            <div class="job-card">
                <div style="display:flex;justify-content:space-between;align-items:center">
                    <span style="font-size:13px;font-weight:500">${formatJobType(job.job_type)} on ${job.repo_name}</span>
                    <span class="badge badge-${job.status}">${job.status}</span>
                </div>
                <div style="font-size:12px;color:var(--text-muted);margin-top:6px">
                    ${formatTime(job.created_at)} — ${job.trigger}
                </div>
            </div>
        `).join('') || '<div class="empty-state">No activity yet.</div>';

    } catch (e) {
        console.error('Jobs load failed:', e);
    }
}

function refreshJobs() { loadJobs(); }

// ── Configure Modal ────────────────────────────────────────
function openConfigModal(repoId, repoName, isActive, frequency, slackUrl, autoMerge) {
    currentRepoId = repoId;
    document.getElementById('config-modal-title').textContent = `Configure: ${repoName}`;
    document.getElementById('config-active').checked = isActive;
    document.getElementById('config-frequency').value = frequency;
    document.getElementById('config-slack').value = slackUrl;
    document.getElementById('config-automerge').checked = autoMerge;
    document.getElementById('config-modal').style.display = 'flex';
}

function closeModal() {
    document.getElementById('config-modal').style.display = 'none';
    currentRepoId = null;
}

async function saveConfig() {
    if (!currentRepoId) return;

    const saveBtn = document.querySelector('#config-modal .btn-primary');
    const originalText = saveBtn ? saveBtn.innerHTML : '';
    if (saveBtn) {
        saveBtn.innerHTML = 'Saving...';
        saveBtn.disabled = true;
    }

    try {
        await api(`/api/repos/${currentRepoId}/configure`, {
            method: 'POST',
            body: JSON.stringify({
                is_active: document.getElementById('config-active').checked,
                scan_frequency: document.getElementById('config-frequency').value,
                slack_webhook_url: document.getElementById('config-slack').value || null,
                auto_merge: document.getElementById('config-automerge').checked,
            }),
        });
        closeModal();
        loadRepos();
        loadDashboard();
    } catch (e) {
        alert('Failed to save: ' + e.message);
    } finally {
        if (saveBtn) {
            saveBtn.innerHTML = originalText;
            saveBtn.disabled = false;
        }
    }
}

// ── Trigger Modal ──────────────────────────────────────────
function openTriggerModal(repoId, repoName) {
    currentRepoId = repoId;
    document.getElementById('trigger-repo-name').textContent = repoName;
    document.getElementById('trigger-modal').style.display = 'flex';
}

function closeTriggerModal() {
    document.getElementById('trigger-modal').style.display = 'none';
    currentRepoId = null;
}

async function executeTrigger() {
    if (!currentRepoId) return;
    
    // Prevent duplicated jobs
    const triggerBtn = document.querySelector('#trigger-modal .btn-primary');
    const originalText = triggerBtn.innerHTML;
    if (triggerBtn) {
        triggerBtn.innerHTML = '🚀 Launching...';
        triggerBtn.disabled = true;
    }

    const jobType = document.getElementById('trigger-job-type').value;
    try {
        const result = await api(`/api/repos/${currentRepoId}/trigger?job_type=${jobType}`, {
            method: 'POST',
        });
        closeTriggerModal();
        if (result) {
            // Switch to jobs view and start polling clone reports
            switchSection('jobs');
            loadJobs();
            loadCloneReports();
            startCloneReportPolling();
        }
    } catch (e) {
        alert('Failed to trigger: ' + e.message);
    } finally {
        if (triggerBtn) {
            triggerBtn.innerHTML = originalText;
            triggerBtn.disabled = false;
        }
    }
}

// ── Clone Phase Progress Bar (shown in each job card) ──────

function renderClonePhaseBar(job) {
    const cr = job.clone_report_status;

    // Phase step definitions
    const PHASE_CLONE = (() => {
        if (!cr) return { label: '📥 Clone', cls: 'phase-waiting', sub: 'waiting' };
        const map = {
            pending:   { label: '📥 Clone', cls: 'phase-active', sub: 'queued...' },
            cloning:   { label: '📥 Clone', cls: 'phase-active phase-pulse', sub: 'cloning...' },
            analyzing: { label: '🔍 Analyze', cls: 'phase-active phase-pulse', sub: 'analyzing...' },
            done:      { label: '✅ Clone', cls: 'phase-done', sub: 'done' },
            failed:    { label: '⚠️ Clone', cls: 'phase-error', sub: 'failed' },
        };
        return map[cr] || { label: '📥 Clone', cls: 'phase-waiting', sub: cr };
    })();

    const jobStatus = job.status;
    const PHASE_WORK = (() => {
        if (!cr || cr === 'pending' || cr === 'cloning' || cr === 'analyzing') {
            return { label: '⚡ Investigate', cls: 'phase-waiting', sub: 'waiting' };
        }
        const activeStatuses = ['investigating', 'sandboxing'];
        if (activeStatuses.includes(jobStatus)) {
            return { label: '⚡ Investigate', cls: 'phase-active phase-pulse', sub: jobStatus + '...' };
        }
        if (['pr_opened', 'merged', 'failed', 'escalated'].includes(jobStatus)) {
            return {
                label: '⚡ Investigate',
                cls: jobStatus === 'failed' || jobStatus === 'escalated' ? 'phase-error' : 'phase-done',
                sub: jobStatus,
            };
        }
        return { label: '⚡ Investigate', cls: 'phase-waiting', sub: 'pending' };
    })();

    const PHASE_RESULT = (() => {
        if (['pr_opened', 'merged'].includes(jobStatus)) {
            return {
                label: jobStatus === 'merged' ? '🔀 Merged' : '🔗 PR Open',
                cls: 'phase-done',
                sub: job.pr_url ? `#${job.pr_number}` : jobStatus,
            };
        }
        if (jobStatus === 'failed') return { label: '❌ Failed', cls: 'phase-error', sub: '' };
        if (jobStatus === 'escalated') return { label: '🚨 Escalated', cls: 'phase-error', sub: '' };
        return { label: '🔗 Result', cls: 'phase-waiting', sub: 'pending' };
    })();

    const viewBtn = (cr === 'done' && job.clone_report_id)
        ? `<button class="btn btn-xs btn-secondary" style="margin-left:8px;padding:2px 8px;font-size:10px" onclick="viewReport('${job.clone_report_id}','${(job.repo_name||'').replace(/'/g,"\\'")}')">📄 Report</button>`
        : '';

    return `
        <div class="clone-phase-bar">
            <div class="phase-step ${PHASE_CLONE.cls}">
                <span class="phase-label">${PHASE_CLONE.label}</span>
                <span class="phase-sub">${PHASE_CLONE.sub}</span>
            </div>
            <div class="phase-arrow">›</div>
            <div class="phase-step ${PHASE_WORK.cls}">
                <span class="phase-label">${PHASE_WORK.label}</span>
                <span class="phase-sub">${PHASE_WORK.sub}</span>
            </div>
            <div class="phase-arrow">›</div>
            <div class="phase-step ${PHASE_RESULT.cls}">
                <span class="phase-label">${PHASE_RESULT.label}</span>
                ${job.pr_url ? `<a href="${job.pr_url}" target="_blank" class="phase-sub pr-link">${PHASE_RESULT.sub}</a>` : `<span class="phase-sub">${PHASE_RESULT.sub}</span>`}
            </div>
            ${viewBtn}
        </div>
    `;
}

// ── Helpers ─────────────────────────────────────────────────
function formatJobType(type) {
    const icons = {
        bug_fix: '🐛',
        security: '🔒',
        dependency: '📦',
        optimization: '🔧',
    };
    return `${icons[type] || '⚡'} ${(type || 'unknown').replace('_', ' ')}`;
}

function formatTime(isoStr) {
    if (!isoStr) return '—';
    const d = new Date(isoStr);
    const now = new Date();
    const diff = Math.floor((now - d) / 1000);

    if (diff < 60) return 'just now';
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    return d.toLocaleDateString();
}

function renderJobReport(job) {
    const sandbox = job.sandbox_result || {};
    const parts = [];

    if (job.status) parts.push(`Status: ${job.status}`);
    if (job.fix_branch) parts.push(`Branch: ${job.fix_branch}`);
    if (typeof sandbox.passed === 'boolean') parts.push(`Sandbox: ${sandbox.passed ? 'passed' : 'failed'}`);
    if (sandbox.exit_code !== undefined && sandbox.exit_code !== null) parts.push(`Exit: ${sandbox.exit_code}`);
    if (sandbox.duration_ms) parts.push(`Duration: ${Math.round(Number(sandbox.duration_ms) / 1000)}s`);

    if (parts.length === 0) return '';

    return `
        <div style="margin-top:8px;font-size:12px;color:var(--text-muted)">
            Report: ${parts.join(' • ')}
        </div>
    `;
}


// ── Clone Reports ──────────────────────────────────────────

let _cloneReportPollTimer = null;

async function loadCloneReports() {
    try {
        const reports = await api('/api/clone-reports?limit=50');
        if (!reports) return;

        const tbody = document.getElementById('clone-reports-tbody');
        if (!tbody) return;

        if (reports.length === 0) {
            tbody.innerHTML = '<tr><td colspan="8" class="empty-state">No clone reports yet. Trigger any job to generate one.</td></tr>';
            return;
        }

        tbody.innerHTML = reports.map(r => `
            <tr id="clone-row-${r.id}">
                <td style="color:var(--text-primary);font-weight:500">${r.repo_name || '—'}</td>
                <td>${r.job_type ? formatJobType(r.job_type) : '—'}</td>
                <td><span class="badge badge-${r.trigger === 'webhook' ? 'pr_opened' : 'pending'}">${r.trigger}</span></td>
                <td><code style="font-size:11px">${r.branch || '—'}</code></td>
                <td><code style="font-size:11px">${r.commit_sha ? r.commit_sha.substring(0,8) : '—'}</code></td>
                <td>${formatCloneStatus(r.status)}</td>
                <td>${formatTime(r.created_at)}</td>
                <td>
                    ${r.status === 'done'
                        ? `<button class="btn btn-sm btn-secondary" onclick="viewReport('${r.id}', '${(r.repo_name||'').replace(/'/g,"\\'")}')">📄 View</button>`
                        : r.status === 'failed'
                            ? `<span style="font-size:11px;color:var(--red)">Failed</span>`
                            : `<span class="clone-spinner"></span>`
                    }
                </td>
            </tr>
        `).join('');

        // Check if any reports are still in-progress
        const inProgress = reports.some(r => ['pending','cloning','analyzing'].includes(r.status));
        if (!inProgress) {
            stopCloneReportPolling();
        }

    } catch (e) {
        console.error('Clone reports load failed:', e);
    }
}

function startCloneReportPolling() {
    if (_cloneReportPollTimer) return; // already polling
    _cloneReportPollTimer = setInterval(() => {
        loadCloneReports();
    }, 5000);
}

function stopCloneReportPolling() {
    if (_cloneReportPollTimer) {
        clearInterval(_cloneReportPollTimer);
        _cloneReportPollTimer = null;
    }
}

async function viewReport(reportId, repoName) {
    const overlay = document.getElementById('report-modal');
    const titleEl = document.getElementById('report-modal-title');
    const loadingEl = document.getElementById('report-loading');
    const contentEl = document.getElementById('report-content');

    titleEl.textContent = `📦 Clone Analysis — ${repoName}`;
    contentEl.innerHTML = '';
    loadingEl.style.display = 'flex';
    overlay.style.display = 'flex';

    try {
        const resp = await fetch(`/api/clone-reports/${reportId}/markdown`, {
            headers: { 'Authorization': `Bearer ${authToken}` },
        });

        if (!resp.ok) {
            const err = await resp.json().catch(() => ({}));
            contentEl.innerHTML = `<p style="color:var(--red)">⚠️ ${err.detail || 'Failed to load report'}</p>`;
            return;
        }

        const md = await resp.text();
        if (typeof marked !== 'undefined') {
            contentEl.innerHTML = marked.parse(md);
        } else {
            // Fallback: pre-formatted text
            contentEl.innerHTML = `<pre style="white-space:pre-wrap;font-size:13px">${md.replace(/</g,'&lt;')}</pre>`;
        }
    } catch (e) {
        contentEl.innerHTML = `<p style="color:var(--red)">Error: ${e.message}</p>`;
    } finally {
        loadingEl.style.display = 'none';
    }
}

function closeReportModal() {
    document.getElementById('report-modal').style.display = 'none';
    document.getElementById('report-content').innerHTML = '';
}

function formatCloneStatus(status) {
    const map = {
        pending:   '<span class="clone-badge clone-badge-pending">⏳ pending</span>',
        cloning:   '<span class="clone-badge clone-badge-cloning">📥 cloning</span>',
        analyzing: '<span class="clone-badge clone-badge-analyzing">🔍 analyzing</span>',
        done:      '<span class="clone-badge clone-badge-done">✅ done</span>',
        failed:    '<span class="clone-badge clone-badge-failed">❌ failed</span>',
    };
    return map[status] || `<span class="clone-badge">${status}</span>`;
}

// Close report modal on overlay click
document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('report-modal')?.addEventListener('click', (e) => {
        if (e.target === e.currentTarget) closeReportModal();
    });
});
