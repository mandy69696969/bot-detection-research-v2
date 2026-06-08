(function () {
    const state = {
        sessions: [],
        logs: [],
        stats: {},
    };

    function apiUrl(path) {
        const origin = window.location.origin;
        return origin.replace(/\/$/, "") + path;
    }

    function escapeHtml(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function shortSession(value) {
        return value ? value.slice(0, 12) + "..." : "--";
    }

    function formatTime(value) {
        if (!value) return "--";
        return new Date(value).toLocaleString();
    }

    function classificationClass(value) {
        if (value === "BOT") return "risk-bot";
        if (value === "SUSPICIOUS") return "risk-suspicious";
        return "risk-human";
    }

    function renderSummary() {
        document.getElementById("summarySessions").textContent = state.sessions.length;
        document.getElementById("summarySuspicious").textContent = state.stats.suspicious ?? 0;
        document.getElementById("summaryBots").textContent = state.stats.bots ?? 0;
        document.getElementById("summaryLogs").textContent = state.logs.length;
    }

    function renderSessions() {
        const grid = document.getElementById("sessionGrid");
        const meta = document.getElementById("sessionMeta");
        if (!grid) return;

        meta.textContent = `${state.sessions.length} session${state.sessions.length === 1 ? "" : "s"}`;
        if (!state.sessions.length) {
            grid.innerHTML = '<article class="log-card empty-card"><h3>No sessions yet</h3><p>Start browsing to populate the dashboard.</p></article>';
            return;
        }

        grid.innerHTML = state.sessions.map((session) => {
            const profile = session.actor_summary || {};
            const risk = session.risk_profile || {};
            const classification = session.classification || "HUMAN";
            const badgeClass = classificationClass(classification);
            return `
                <article class="log-card ${badgeClass}">
                    <div class="log-card-head">
                        <div>
                            <p class="card-index">Session</p>
                            <h3>${shortSession(session.session_id)}</h3>
                        </div>
                        <span class="pill ${badgeClass}">${escapeHtml(classification)}</span>
                    </div>
                    <div class="log-metrics">
                        <div><span>Score</span><strong>${session.score ?? 0}</strong></div>
                        <div><span>Action</span><strong>${escapeHtml((session.actions_taken && session.actions_taken[session.actions_taken.length - 1]) || "ALLOW")}</strong></div>
                        <div><span>Events</span><strong>${session.event_count ?? 0}</strong></div>
                        <div><span>Pages</span><strong>${session.pages_visited ?? 0}</strong></div>
                    </div>
                    <div class="log-details">
                        <p><span>Last activity:</span> ${formatTime(session.last_activity)}</p>
                        <p><span>Actor sessions:</span> ${profile.session_count ?? 0}</p>
                        <p><span>Suspicious sessions:</span> ${profile.suspicious_sessions ?? 0}</p>
                        <p><span>Bot sessions:</span> ${profile.bot_sessions ?? 0}</p>
                        <p><span>Risk:</span> event ${risk.event_risk ?? 0}, session ${risk.session_risk ?? 0}, actor ${risk.actor_reputation ?? 0}</p>
                    </div>
                    <div class="log-footer">
                        <a class="text-link" href="/api/dashboard/session/${encodeURIComponent(session.session_id)}" target="_blank" rel="noreferrer">Open JSON</a>
                    </div>
                </article>
            `;
        }).join("");
    }

    function renderLogs() {
        const list = document.getElementById("logList");
        const meta = document.getElementById("logMeta");
        if (!list) return;

        meta.textContent = `${state.logs.length} record${state.logs.length === 1 ? "" : "s"}`;
        if (!state.logs.length) {
            list.innerHTML = '<article class="log-card empty-card"><h3>No logs yet</h3><p>Telemetry and decisions will appear here.</p></article>';
            return;
        }

        list.innerHTML = state.logs.map((item) => {
            const badgeClass = classificationClass(item.classification);
            return `
                <article class="log-row ${badgeClass}">
                    <div class="log-row-main">
                        <strong>${escapeHtml(item.kind || "record")} · ${escapeHtml(item.action || "ALLOW")}</strong>
                        <span>${formatTime(item.timestamp)}</span>
                    </div>
                    <div class="log-row-sub">
                        <span>${escapeHtml(item.classification || "HUMAN")}</span>
                        <span>Score ${item.score ?? 0}</span>
                        <span>Session ${shortSession(item.session_id)}</span>
                    </div>
                    <p>${escapeHtml(item.summary || "--")}</p>
                </article>
            `;
        }).join("");
    }

    async function loadData() {
        try {
            const [sessionsResponse, logsResponse, statsResponse] = await Promise.all([
                fetch(apiUrl("/api/dashboard/sessions")),
                fetch(apiUrl("/api/dashboard/logs?limit=20")),
                fetch(apiUrl("/api/dashboard/stats")),
            ]);

            state.sessions = sessionsResponse.ok ? await sessionsResponse.json() : [];
            state.logs = logsResponse.ok ? (await logsResponse.json()).logs || [] : [];
            state.stats = statsResponse.ok ? await statsResponse.json() : {};
        } catch (_) {
            state.sessions = [];
            state.logs = [];
            state.stats = {};
        }

        renderSummary();
        renderSessions();
        renderLogs();
    }

    async function refresh() {
        const btn = document.getElementById("refreshLogs");
        if (btn) btn.disabled = true;
        try {
            await loadData();
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    document.getElementById("refreshLogs").addEventListener("click", refresh);
    loadData();
    window.setInterval(loadData, 10000);
})();
