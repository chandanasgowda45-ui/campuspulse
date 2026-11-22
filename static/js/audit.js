(async () => {
  const CP = window.CampusPulse;

  async function refresh() {
    const params = new URLSearchParams();
    const room = document.getElementById('auditRoom').value.trim();
    const action = document.getElementById('auditAction').value.trim();
    const since = document.getElementById('auditSince').value;
    params.set('limit', document.getElementById('auditLimit').value);
    if (room) params.set('room', room);
    if (action) params.set('action', action);
    if (since) params.set('since', new Date(since).toISOString());
    try {
      const entries = await CP.fetchJson(`/api/audit?${params.toString()}`);
      const body = document.getElementById('auditTableBody');
      body.innerHTML = entries.length ? entries.map(entry => `<tr>
        <td>${CP.escapeHtml(entry.timestamp || '')}</td><td>${CP.escapeHtml(entry.username || 'System')}</td>
        <td><strong>${CP.escapeHtml(entry.action)}</strong></td><td>${CP.escapeHtml(entry.room_code || '—')}</td>
        <td>${CP.escapeHtml(entry.old_value || '—')}</td><td>${CP.escapeHtml(entry.new_value || '—')}</td>
        <td><span class="source-label">${CP.escapeHtml(entry.source || 'unknown')}</span></td>
      </tr>`).join('') : `<tr><td colspan="7" class="empty-state">No audit entries match the active filters.</td></tr>`;
      document.getElementById('auditMobileCards').innerHTML = entries.length ? entries.map(entry => `<article class="room-mobile-card">
        <div class="room-mobile-card-head"><h3>${CP.escapeHtml(entry.action)}</h3><span class="source-label">${CP.escapeHtml(entry.source || 'unknown')}</span></div>
        <div class="room-mobile-grid"><div><span>Time</span><strong>${CP.escapeHtml(entry.timestamp || '')}</strong></div><div><span>User</span><strong>${CP.escapeHtml(entry.username || 'System')}</strong></div><div><span>Room</span><strong>${CP.escapeHtml(entry.room_code || '—')}</strong></div><div><span>Change</span><strong>${CP.escapeHtml(entry.old_value || '—')} → ${CP.escapeHtml(entry.new_value || '—')}</strong></div></div>
      </article>`).join('') : '<div class="empty-state">No audit entries match the active filters.</div>';
      CP.setConnection(true);
    } catch (error) {
      CP.setConnection(false);
      CP.toast(error.message, 'error');
    }
  }

  let timer = null;
  ['auditRoom','auditAction','auditSince','auditLimit'].forEach(id => {
    document.getElementById(id).addEventListener(id === 'auditLimit' ? 'change' : 'input', () => {
      clearTimeout(timer);
      timer = setTimeout(refresh, 180);
    });
  });
  await refresh();
  setInterval(refresh, 10000);
})();
