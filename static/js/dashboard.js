(async () => {
  const CP = window.CampusPulse;
  let rooms = [];
  let selectedRoom = null;

  function stateFor(room) {
    if (room.state === 'CAMERA_UNAVAILABLE') return 'PENDING';
    if (room.state === 'WARNING' || room.state === 'VACANCY_PENDING') return 'PENDING';
    if (room.state === 'AUTO_CUT') return 'CUT';
    if (room.relay_state === 'OFF' || room.mode === 'MANUAL_OVERRIDE') return 'KEPT';
    if (room.occupied) return 'OCCUPIED';
    return 'STANDBY';
  }

  function stateClass(room) {
    const state = stateFor(room);
    return { OCCUPIED:'status-occupied', PENDING:'status-pending', CUT:'status-cut', KEPT:'status-kept' }[state] || 'status-neutral';
  }

  function renderHealth(health) {
    const labels = { database:'Database', simulator:'Simulator', webcam_yolo:'Webcam/YOLO', telegram:'Telegram' };
    const strip = document.getElementById('serviceStatus');
    strip.innerHTML = Object.entries(labels).map(([key, label]) => {
      const service = health.services?.[key] || { status:'down', message:'Status unavailable' };
      const tone = ['ok','disabled','degraded','down'].includes(service.status) ? service.status : 'down';
      return `<div class="health-pill" title="${CP.escapeHtml(service.message)}"><span class="status-dot ${tone === 'down' || tone === 'degraded' ? 'error' : tone === 'disabled' ? 'warning' : ''}"></span><strong>${label}</strong>${CP.escapeHtml(service.status)}</div>`;
    }).join('');
  }

  function renderSummary(summary) {
    const breakdown = summary.estimated_appliance_breakdown || {};
    const container = document.getElementById('dashboardSummary');
    container.innerHTML = `
      <article class="kpi-card panel teal"><div class="kpi-label"><span>Rooms occupied</span><span>●</span></div><span class="kpi-value">${CP.formatNumber(summary.occupied_rooms,0)}</span><span class="kpi-meta">${CP.formatNumber(summary.total_rooms,0)} rooms monitored</span></article>
      <article class="kpi-card panel amber"><div class="kpi-label"><span>Estimated energy</span><span>kWh</span></div><span class="kpi-value">${CP.formatNumber(summary.estimated_kwh,2)}</span><span class="kpi-meta">Stored simulation total</span></article>
      <article class="kpi-card panel red"><div class="kpi-label"><span>Open alerts</span><span>△</span></div><span class="kpi-value">${CP.formatNumber(summary.active_alerts,0)}</span><span class="kpi-meta">${CP.formatNumber(summary.camera_unavailable_rooms || 0,0)} camera unavailable</span></article>
      <article class="kpi-card panel violet"><div class="kpi-label"><span>Estimated saved</span><span>kWh</span></div><span class="kpi-value">${CP.formatNumber(summary.estimated_saved_kwh,2)}</span><span class="kpi-meta">${CP.escapeHtml(Object.keys(breakdown).join(' · ') || 'No appliance breakdown yet')}</span></article>`;
  }

  function renderRooms() {
    const grid = document.getElementById('dashboardRooms');
    rooms.forEach(room => {
      const block = grid.querySelector(`[data-room="${room.room_code}"]`);
      if (!block) return;
      const state = stateFor(room);
      block.dataset.state = state === 'OCCUPIED' ? 'OCCUPIED' : room.state || state;
      block.setAttribute('aria-label', `${room.room_code}, ${state}`);
      block.querySelector('.room-floor').textContent = state;
      block.querySelector('.room-block-power').innerHTML = `<strong>${CP.formatNumber(room.estimated_power_kw,3)} kW</strong><span>${CP.escapeHtml(room.data_source || 'Source unavailable')}</span>`;
      if (selectedRoom === room.room_code) renderRoomDetail(room);
    });
  }

  function renderRoomDetail(room) {
    const detail = document.getElementById('roomDetail');
    const isAdmin = window.CampusPulseRole === 'admin';
    const state = stateFor(room);
    detail.classList.add('mobile-open');
    detail.innerHTML = `
      <div class="detail-header"><div><span class="eyebrow-label">${CP.escapeHtml(room.data_source || 'Source unavailable')}</span><h2>${CP.escapeHtml(room.room_code)}</h2><p>${CP.escapeHtml(room.name || 'Room')}</p></div><span class="status-chip ${stateClass(room)}">${CP.escapeHtml(state)}</span></div>
      <div class="detail-metrics">
        <div class="detail-metric"><span>Estimated power</span><strong>${CP.formatNumber(room.estimated_power_kw,3)} kW</strong></div>
        <div class="detail-metric"><span>Occupancy</span><strong>${room.occupied ? 'Occupied' : 'Vacant'}</strong></div>
        <div class="detail-metric"><span>People</span><strong>${CP.formatNumber(room.occupant_count,0)}</strong></div>
        <div class="detail-metric"><span>Relay</span><strong>${CP.escapeHtml(room.relay_state || room.operating_status || 'UNKNOWN')}</strong></div>
        <div class="detail-metric"><span>Capacity</span><strong>${CP.formatNumber(room.capacity,0)}</strong></div>
        <div class="detail-metric"><span>Schedule</span><strong>${room.scheduled_now ? 'Running' : room.next_class_within_10 ? 'Starts soon' : 'No class now'}</strong></div>
      </div>
      ${isAdmin ? `<div class="detail-actions">
        <button class="secondary-button" type="button" data-relay="ON" data-room="${CP.escapeHtml(room.room_code)}">Relay override: ON</button>
        <button class="danger-button" type="button" data-relay="OFF" data-room="${CP.escapeHtml(room.room_code)}">Relay override: OFF</button>
        <button class="ghost-button" type="button" data-automatic="${CP.escapeHtml(room.room_code)}">Restore automatic</button>
      </div>` : '<div class="source-label">Read-only role</div>'}`;
  }

  async function refresh() {
    try {
      const [health, roomRows, summary] = await Promise.all([
        CP.fetchJson('/api/health'), CP.fetchJson('/api/rooms'), CP.fetchJson('/api/summary')
      ]);
      renderHealth(health);
      rooms = roomRows;
      renderSummary(summary);
      renderRooms();
      CP.setConnection(true);
    } catch (error) {
      CP.setConnection(false);
    }
  }

  async function loadHistory() {
    const room = document.getElementById('historyRoom').value;
    const range = document.getElementById('historyRange').value;
    try {
      const data = await CP.fetchJson(`/api/history?room=${encodeURIComponent(room)}&range=${encodeURIComponent(range)}&bucket=hour`);
      const labels = data.items.map(item => item.timestamp);
      const canvas = document.getElementById('historyChart');
      CP.drawLineChart(canvas, labels, [
        { label:'Estimated kWh', data:data.items.map(item => item.energy_kwh), color:'#36d7bd', fill:'rgba(54,215,189,.08)' },
        { label:'Occupancy', data:data.items.map(item => item.occupancy), color:'#a89cff' }
      ], { digits:2 });
      CP.bindChartTooltip(canvas);
    } catch (error) {
      CP.toast(error.message, 'error');
    }
  }

  document.getElementById('dashboardRooms').addEventListener('click', event => {
    const block = event.target.closest('.room-block');
    if (!block) return;
    selectedRoom = block.dataset.room;
    document.querySelectorAll('.room-block').forEach(item => item.classList.toggle('selected', item === block));
    const room = rooms.find(item => item.room_code === selectedRoom);
    if (room) {
      renderRoomDetail(room);
      document.getElementById('historyRoom').value = selectedRoom;
      loadHistory();
    }
  });

  let dragged = null;
  document.querySelectorAll('.room-block').forEach(block => {
    block.addEventListener('dragstart', () => { dragged = block; block.classList.add('dragging'); });
    block.addEventListener('dragend', () => { dragged = null; block.classList.remove('dragging'); });
    block.addEventListener('dragover', event => event.preventDefault());
  });
  document.getElementById('dashboardRooms').addEventListener('dragover', event => {
    event.preventDefault();
    const grid = event.currentTarget;
    const target = event.target.closest('.room-block');
    if (!target || target === dragged) return;
    const rect = target.getBoundingClientRect();
    const after = event.clientX > rect.left + rect.width / 2;
    grid.insertBefore(dragged, after ? target.nextSibling : target);
  });

  document.getElementById('roomDetail').addEventListener('click', async event => {
    const relay = event.target.closest('[data-relay]');
    const automatic = event.target.closest('[data-automatic]');
    try {
      if (relay) {
        await CP.fetchJson(`/api/rooms/${relay.dataset.room}/relay`, { method:'POST', body:JSON.stringify({ state:relay.dataset.relay, reason:'Faculty manual override' }) });
        CP.toast(`${relay.dataset.room} relay set to ${relay.dataset.relay}`);
      }
      if (automatic) {
        await CP.fetchJson(`/api/rooms/${automatic.dataset.automatic}/automatic`, { method:'POST', body:JSON.stringify({}) });
        CP.toast(`${automatic.dataset.automatic} restored to automatic`);
      }
      await refresh();
    } catch (error) { CP.toast(error.message, 'error'); }
  });

  document.getElementById('resetDemoBtn')?.addEventListener('click', async () => {
    if (!confirm('Are you sure you want to reset the demo data? This restores default settings, clears active overrides, resets simulator readings, and pauses the simulator.')) {
      return;
    }
    try {
      await CP.fetchJson('/api/simulation/demo-reset', { method: 'POST', body: JSON.stringify({}) });
      CP.toast('Demo reset completed: settings and data restored to defaults.');
      await refresh();
      await loadHistory();
    } catch (error) {
      CP.toast(error.message, 'error');
    }
  });

  document.getElementById('startSimulation')?.addEventListener('click', async () => {
    try { await CP.fetchJson('/api/simulation/start', { method:'POST', body:JSON.stringify({ speed:1 }) }); CP.toast('Simulation started'); await refresh(); } catch (error) { CP.toast(error.message, 'error'); }
  });
  document.getElementById('pauseSimulation')?.addEventListener('click', async () => {
    try { await CP.fetchJson('/api/simulation/stop', { method:'POST', body:JSON.stringify({}) }); CP.toast('Simulation paused'); await refresh(); } catch (error) { CP.toast(error.message, 'error'); }
  });
  document.getElementById('historyRoom').addEventListener('change', loadHistory);
  document.getElementById('historyRange').addEventListener('change', loadHistory);

  window.addEventListener('campuspulse-live', refresh);
  await refresh();
  await loadHistory();
  setInterval(refresh, 5000);
})();
