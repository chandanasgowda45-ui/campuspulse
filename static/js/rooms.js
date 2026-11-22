(async () => {
  const CP = window.CampusPulse;
  let rooms = [];
  let sortKey = 'room_code';
  let sortAsc = true;

  function stateClass(room) {
    if (room.state === 'CAMERA_UNAVAILABLE') return 'status-neutral';
    if (room.state === 'WARNING' || room.state === 'VACANCY_PENDING') return 'status-pending';
    if (room.state === 'AUTO_CUT') return 'status-cut';
    if (room.relay_state === 'OFF') return 'status-kept';
    if (room.occupied) return 'status-occupied';
    return 'status-neutral';
  }

  function stateLabel(room) {
    return room.state || room.operating_status || 'UNKNOWN';
  }

  function filtered() {
    const needle = document.getElementById('roomSearch').value.trim().toLowerCase();
    const status = document.getElementById('roomStatusFilter').value;
    return rooms.filter(room => {
      const haystack = `${room.room_code} ${room.name} ${room.data_source}`.toLowerCase();
      const matchesText = !needle || haystack.includes(needle);
      const matchesStatus = !status ||
        (status === 'OCCUPIED' ? room.occupied : stateLabel(room).toUpperCase() === status);
      return matchesText && matchesStatus;
    }).sort((a,b) => {
      const av = a[sortKey] ?? ''; const bv = b[sortKey] ?? '';
      const result = typeof av === 'number' && typeof bv === 'number' ? av-bv : String(av).localeCompare(String(bv));
      return sortAsc ? result : -result;
    });
  }

  function render() {
    const rows = filtered();
    const isAdmin = window.CampusPulseRole === 'admin';
    const body = document.getElementById('roomsTableBody');
    if (!rows.length) {
      body.innerHTML = `<tr><td colspan="${isAdmin ? 8 : 7}" class="empty-state">No rooms match the active filters.</td></tr>`;
    } else {
      body.innerHTML = rows.map(room => `<tr>
        <td><strong>${CP.escapeHtml(room.room_code)}</strong></td>
        <td>${CP.escapeHtml(room.name)}</td><td>${CP.formatNumber(room.capacity,0)}</td>
        <td><span class="source-label">${CP.escapeHtml(room.data_source)}</span></td>
        <td><span class="status-chip ${stateClass(room)}">${CP.escapeHtml(stateLabel(room))}</span></td>
        <td>${CP.escapeHtml(room.relay_state || room.operating_status || 'UNKNOWN')}</td>
        <td>${CP.formatNumber(room.estimated_power_kw,3)} kW</td>
        ${isAdmin ? `<td><div class="button-row"><button class="secondary-button relay-on" type="button" data-room="${room.room_code}">ON</button><button class="danger-button relay-off" type="button" data-room="${room.room_code}">OFF</button><button class="ghost-button relay-auto" type="button" data-room="${room.room_code}">Auto</button></div></td>` : ''}
      </tr>`).join('');
    }
    const cards = document.getElementById('roomsMobileCards');
    cards.innerHTML = rows.length ? rows.map(room => `<article class="room-mobile-card">
      <div class="room-mobile-card-head"><h3>${CP.escapeHtml(room.room_code)}</h3><span class="status-chip ${stateClass(room)}">${CP.escapeHtml(stateLabel(room))}</span></div>
      <div class="room-mobile-grid"><div><span>Name</span><strong>${CP.escapeHtml(room.name)}</strong></div><div><span>Source</span><strong>${CP.escapeHtml(room.data_source)}</strong></div><div><span>Power</span><strong>${CP.formatNumber(room.estimated_power_kw,3)} kW</strong></div><div><span>Relay</span><strong>${CP.escapeHtml(room.relay_state || room.operating_status || 'UNKNOWN')}</strong></div></div>
      ${isAdmin ? `<div class="button-row"><button class="secondary-button relay-on" type="button" data-room="${room.room_code}">Relay ON</button><button class="danger-button relay-off" type="button" data-room="${room.room_code}">Relay OFF</button><button class="ghost-button relay-auto" type="button" data-room="${room.room_code}">Automatic</button></div>` : ''}
    </article>`).join('') : '<div class="empty-state">No rooms match the active filters.</div>';
  }

  async function refresh() {
    try {
      rooms = await CP.fetchJson('/api/rooms');
      CP.setConnection(true);
      render();
    } catch (error) {
      CP.setConnection(false);
      document.getElementById('roomsTableBody').innerHTML = `<tr><td colspan="${window.CampusPulseRole === 'admin' ? 8 : 7}" class="error-state">${CP.escapeHtml(error.message)}</td></tr>`;
    }
  }

  document.getElementById('roomSearch').addEventListener('input', render);
  document.getElementById('roomStatusFilter').addEventListener('change', render);
  document.querySelectorAll('.sort-button').forEach(button => button.addEventListener('click', () => {
    if (sortKey === button.dataset.sort) sortAsc = !sortAsc; else { sortKey = button.dataset.sort; sortAsc = true; }
    render();
  }));

  document.querySelector('.table-panel').addEventListener('click', async event => {
    const button = event.target.closest('button[data-room]');
    if (!button) return;
    const room = button.dataset.room;
    try {
      if (button.classList.contains('relay-on') || button.classList.contains('relay-off')) {
        const state = button.classList.contains('relay-on') ? 'ON' : 'OFF';
        await CP.fetchJson(`/api/rooms/${room}/relay`, { method:'POST', body:JSON.stringify({ state, reason:'Faculty manual override' }) });
        CP.toast(`${room} relay set to ${state}`);
      } else {
        await CP.fetchJson(`/api/rooms/${room}/automatic`, { method:'POST', body:JSON.stringify({}) });
        CP.toast(`${room} restored to automatic`);
      }
      await refresh();
    } catch (error) { CP.toast(error.message, 'error'); }
  });

  window.addEventListener('campuspulse-live', refresh);
  await refresh();
  setInterval(refresh, 5000);
})();
