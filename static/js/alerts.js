(async () => {
  const CP = window.CampusPulse;
  let alerts = [];
  const PAGE_SIZE = 25;
  let currentPage = 1;

  function severityClass(severity) {
    return severity === 'CRITICAL' ? 'status-down' : severity === 'WARNING' ? 'status-pending' : 'status-neutral';
  }

  function statusClass(status) {
    return status === 'RESOLVED' ? 'status-cut' : status === 'ACKNOWLEDGED' ? 'status-pending' : 'status-down';
  }

  function updateSummary() {
    const strip = document.getElementById('alertsSummaryStrip');
    if (!strip) return;

    const severityCounts = { CRITICAL: 0, WARNING: 0, INFO: 0 };
    const statusCounts = { OPEN: 0, ACKNOWLEDGED: 0, RESOLVED: 0 };

    alerts.forEach(alert => {
      const sev = (alert.severity || '').toUpperCase();
      const st = (alert.status || '').toUpperCase();
      if (severityCounts[sev] !== undefined) severityCounts[sev]++;
      else severityCounts[sev] = 1;
      if (statusCounts[st] !== undefined) statusCounts[st]++;
      else statusCounts[st] = 1;
    });

    strip.innerHTML = `
      <div class="summary-group">
        <span class="summary-group-label">Severity</span>
        <span class="summary-pill"><span class="status-dot error"></span>Critical: <strong>${severityCounts.CRITICAL || 0}</strong></span>
        <span class="summary-pill"><span class="status-dot warning"></span>Warning: <strong>${severityCounts.WARNING || 0}</strong></span>
        <span class="summary-pill"><span class="status-dot"></span>Info: <strong>${severityCounts.INFO || 0}</strong></span>
      </div>
      <div class="summary-group">
        <span class="summary-group-label">Status</span>
        <span class="summary-pill"><span class="status-chip status-down">Open</span><strong>${statusCounts.OPEN || 0}</strong></span>
        <span class="summary-pill"><span class="status-chip status-pending">Acknowledged</span><strong>${statusCounts.ACKNOWLEDGED || 0}</strong></span>
        <span class="summary-pill"><span class="status-chip status-cut">Resolved</span><strong>${statusCounts.RESOLVED || 0}</strong></span>
      </div>
    `;
  }

  function render() {
    const status = document.getElementById('alertStatusFilter').value;
    const rows = alerts.filter(alert => !status || alert.status === status);
    const canRespond = ['admin','faculty'].includes(window.CampusPulseRole);

    // Desktop pagination
    const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
    if (currentPage > totalPages) currentPage = totalPages;
    if (currentPage < 1) currentPage = 1;

    const startIndex = (currentPage - 1) * PAGE_SIZE;
    const endIndex = Math.min(startIndex + PAGE_SIZE, rows.length);
    const pageRows = rows.slice(startIndex, endIndex);

    const body = document.getElementById('alertsTableBody');
    body.innerHTML = pageRows.length ? pageRows.map(alert => `<tr>
      <td>${CP.escapeHtml(alert.timestamp || '')}</td><td>${CP.escapeHtml(alert.room_code || '')}</td>
      <td><span class="status-chip ${severityClass(alert.severity)}">${CP.escapeHtml(alert.severity)}</span></td>
      <td>${CP.escapeHtml(alert.category)}</td><td>${CP.escapeHtml(alert.message)}</td>
      <td><span class="status-chip ${statusClass(alert.status)}">${CP.escapeHtml(alert.status)}</span></td>
      ${canRespond ? `<td><div class="button-row"><button class="ghost-button alert-response" type="button" data-id="${alert.id}" data-response="ACKNOWLEDGED">Acknowledge</button><button class="secondary-button alert-response" type="button" data-id="${alert.id}" data-response="KEEP_ON">Keep on</button><button class="danger-button alert-response" type="button" data-id="${alert.id}" data-response="RESOLVED">Resolve</button></div></td>` : ''}
    </tr>`).join('') : `<tr><td colspan="${canRespond ? 7 : 6}" class="empty-state">No alerts match the active filter.</td></tr>`;

    // Pagination controls update
    const paginationInfo = document.getElementById('paginationInfo');
    const pageIndicator = document.getElementById('pageIndicator');
    const prevBtn = document.getElementById('prevPageBtn');
    const nextBtn = document.getElementById('nextPageBtn');

    if (paginationInfo) {
      paginationInfo.textContent = rows.length
        ? `Showing ${startIndex + 1}–${endIndex} of ${rows.length} alerts`
        : '0 alerts';
    }
    if (pageIndicator) {
      pageIndicator.textContent = `Page ${currentPage} of ${totalPages}`;
    }
    if (prevBtn) prevBtn.disabled = (currentPage <= 1);
    if (nextBtn) nextBtn.disabled = (currentPage >= totalPages);

    // Mobile card layout (kept as it is, displaying all matching rows)
    document.getElementById('alertsMobileCards').innerHTML = rows.length ? rows.map(alert => `<article class="room-mobile-card">
      <div class="room-mobile-card-head"><h3>${CP.escapeHtml(alert.room_code || 'Campus')}</h3><span class="status-chip ${statusClass(alert.status)}">${CP.escapeHtml(alert.status)}</span></div>
      <div class="room-mobile-grid"><div><span>Severity</span><strong>${CP.escapeHtml(alert.severity)}</strong></div><div><span>Category</span><strong>${CP.escapeHtml(alert.category)}</strong></div><div><span>Time</span><strong>${CP.escapeHtml(alert.timestamp || '')}</strong></div></div>
      <p style="color:var(--muted);font-size:12px">${CP.escapeHtml(alert.message)}</p>
      ${canRespond ? `<div class="button-row"><button class="ghost-button alert-response" type="button" data-id="${alert.id}" data-response="ACKNOWLEDGED">Acknowledge</button><button class="secondary-button alert-response" type="button" data-id="${alert.id}" data-response="KEEP_ON">Keep on</button><button class="danger-button alert-response" type="button" data-id="${alert.id}" data-response="RESOLVED">Resolve</button></div>` : ''}
    </article>`).join('') : '<div class="empty-state">No alerts match the active filter.</div>';
  }

  async function refresh() {
    try {
      alerts = await CP.fetchJson('/api/alerts');
      CP.setConnection(true);
      updateSummary();
      render();
    } catch (error) {
      CP.setConnection(false);
      CP.toast(error.message, 'error');
    }
  }

  document.getElementById('prevPageBtn')?.addEventListener('click', () => {
    if (currentPage > 1) {
      currentPage--;
      render();
    }
  });

  document.getElementById('nextPageBtn')?.addEventListener('click', () => {
    const status = document.getElementById('alertStatusFilter').value;
    const rows = alerts.filter(alert => !status || alert.status === status);
    const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
    if (currentPage < totalPages) {
      currentPage++;
      render();
    }
  });

  document.getElementById('alertStatusFilter').addEventListener('change', () => {
    currentPage = 1;
    render();
  });

  document.querySelector('.table-panel').addEventListener('click', async event => {
    const button = event.target.closest('.alert-response');
    if (!button) return;
    try {
      await CP.fetchJson(`/api/alerts/${button.dataset.id}/respond`, { method:'POST', body:JSON.stringify({ response:button.dataset.response }) });
      CP.toast(`Alert ${button.dataset.response.toLowerCase()}`);
      await refresh();
    } catch (error) { CP.toast(error.message, 'error'); }
  });

  window.addEventListener('campuspulse-live', refresh);
  await refresh();
  setInterval(refresh, 5000);
})();