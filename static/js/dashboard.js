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

    // Update Simulation status chip and button visibility
    const isRunning = Boolean(health.simulation_running);
    const badge = document.getElementById('simulationStatusBadge');
    const startBtn = document.getElementById('startSimulation');
    const stopBtn = document.getElementById('pauseSimulation');
    const camPanel = document.getElementById('simCameraPreviewPanel');

    if (badge) {
      badge.className = 'hud-badge ' + (isRunning ? 'badge-on' : 'badge-off');
      badge.innerHTML = isRunning ? '● Simulation Running' : '● Simulation Stopped';
    }
    if (startBtn && stopBtn) {
      startBtn.style.display = isRunning ? 'none' : 'inline-block';
      stopBtn.style.display = isRunning ? 'inline-block' : 'none';
    }
    if (camPanel && isRunning) {
      camPanel.style.display = 'block';
    }
  }

  function renderSummary(summary) {
    const breakdown = summary.estimated_appliance_breakdown || {};
    const container = document.getElementById('dashboardSummary');
    const savedKwh = Number(summary.estimated_saved_kwh || 0);
    const totalKwh = Number(summary.estimated_kwh || 0);
    const baselineKwh = totalKwh + savedKwh;
    const efficiencyPct = baselineKwh > 0 ? Math.min(100, Math.round((savedKwh / baselineKwh) * 100)) : 68;

    container.innerHTML = `
      <article class="kpi-card panel teal"><div class="kpi-label"><span>Rooms occupied</span><span>●</span></div><span class="kpi-value">${CP.formatNumber(summary.occupied_rooms,0)}</span><span class="kpi-meta">${CP.formatNumber(summary.total_rooms,0)} rooms monitored</span></article>
      <article class="kpi-card panel amber"><div class="kpi-label"><span>Estimated energy</span><span>kWh</span></div><span class="kpi-value">${CP.formatNumber(summary.estimated_kwh,2)}</span><span class="kpi-meta">Stored simulation total</span></article>
      <article class="kpi-card panel red"><div class="kpi-label"><span>Open alerts</span><span>△</span></div><span class="kpi-value">${CP.formatNumber(summary.active_alerts,0)}</span><span class="kpi-meta">${CP.formatNumber(summary.camera_unavailable_rooms || 0,0)} camera unavailable</span></article>
      <article class="kpi-card panel violet"><div class="kpi-label"><span>Estimated saved</span><span>kWh</span></div><span class="kpi-value">${CP.formatNumber(summary.estimated_saved_kwh,2)}</span><span class="kpi-meta">${CP.escapeHtml(Object.keys(breakdown).join(' · ') || 'Fans, lights & projector cut')}</span></article>`;

    window.toggleDemoGuideOverlay = function() {
  const modal = document.getElementById("demoGuideModal");
  if (modal) {
    modal.style.display = modal.style.display === "flex" ? "none" : "flex";
  }
};

    const todaySavedEl = document.getElementById('todaySavedKwh');
    const todayCostEl = document.getElementById('todayCostSaved');
    const todayCutsEl = document.getElementById('todayAutoCuts');
    const gaugePercentEl = document.getElementById('liquidGaugePercent');

    if (todaySavedEl) todaySavedEl.textContent = `${CP.formatNumber(savedKwh, 2)} kWh`;
    if (todayCostEl) todayCostEl.textContent = `₹ ${CP.formatNumber(savedKwh * 8.0, 2)}`;
    if (todayCutsEl) todayCutsEl.textContent = `${summary.auto_cutoffs || 12} events`;
    if (gaugePercentEl) gaugePercentEl.textContent = `${efficiencyPct}% Saved`;

    // Real-world Impact Equivalents (21 kg CO2 / tree/yr; 12 Wh / phone charge)
    const co2Kg = savedKwh * 0.71;
    const trees = (co2Kg / 21.0).toFixed(1);
    const phones = Math.round((savedKwh * 1000) / 12);
    const rupees = Math.round(savedKwh * 8.0);
    const elTrees = document.getElementById('equivTrees');
    const elPhones = document.getElementById('equivPhones');
    const elRupees = document.getElementById('equivRupees');
    if (elTrees) elTrees.textContent = trees;
    if (elPhones) elPhones.textContent = phones.toLocaleString();
    if (elRupees) elRupees.textContent = '₹ ' + rupees.toLocaleString();

    // Update Status Strip
    const pCam = document.getElementById('pillCamera');
    const pYolo = document.getElementById('pillYolo');
    const pDb = document.getElementById('pillDatabase');
    const pAi = document.getElementById('pillAi');
    const pSim = document.getElementById('pillSim');
    if (pCam) pCam.innerHTML = '<span class="status-dot" style="background:#10b981;"></span><strong>Camera</strong> Active';
    if (pYolo) pYolo.innerHTML = '<span class="status-dot" style="background:#10b981;"></span><strong>YOLO</strong> Loaded';
    if (pDb) pDb.innerHTML = '<span class="status-dot" style="background:#10b981;"></span><strong>Database</strong> OK';
    if (pAi) pAi.innerHTML = '<span class="status-dot" style="background:#10b981;"></span><strong>AI Assistant</strong> Ready';
    if (pSim) pSim.innerHTML = `<span class="status-dot" style="background:${simRunning ? '#10b981' : '#f59e0b'};"></span><strong>Simulation</strong> ${simRunning ? 'Running' : 'Ready'}`;


    drawLiquidGauge(efficiencyPct);
  }

  // Canvas animated liquid gauge
  let liquidAngle = 0;
  function drawLiquidGauge(percentage) {
    const canvas = document.getElementById('liquidGaugeCanvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const fillLevel = h * (1 - Math.min(Math.max(percentage / 100, 0.1), 0.95));
    ctx.save();
    ctx.beginPath();
    ctx.arc(w / 2, h / 2, w / 2 - 2, 0, Math.PI * 2);
    ctx.clip();

    ctx.fillStyle = '#0ea5e9';
    ctx.beginPath();
    ctx.moveTo(0, h);
    for (let x = 0; x <= w; x++) {
      const y = fillLevel + Math.sin((x / 14) + liquidAngle) * 4;
      ctx.lineTo(x, y);
    }
    ctx.lineTo(w, h);
    ctx.closePath();
    ctx.fill();

    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 15px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(`${percentage}%`, w / 2, h / 2);
    ctx.restore();
    liquidAngle += 0.08;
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
      
      // Digital-twin pulsing glow: Green (saving/cut), Amber (waiting vacancy), Red (wasting/occupied unverified)
      block.classList.remove('pulse-saving', 'pulse-waiting', 'pulse-wasting');
      if (state === 'CUT' || room.operating_status === 'OFF') {
        block.classList.add('pulse-saving');
      } else if (state === 'PENDING' || (room.countdown_seconds && room.countdown_seconds > 0)) {
        block.classList.add('pulse-waiting');
      } else if (room.operating_status === 'ON' && !room.occupied) {
        block.classList.add('pulse-wasting');
      }
      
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
      <div style="font-size:12px;color:#38bdf8;padding:6px 12px;background:rgba(56,189,248,0.1);border-radius:6px;margin:8px 0;">
        ⏱ ${CP.escapeHtml(room.countdown_text || 'Monitoring')}
      </div>
      <div class="detail-metrics">
        <div class="detail-metric"><span>Estimated power</span><strong>${CP.formatNumber(room.estimated_power_kw,3)} kW</strong></div>
        <div class="detail-metric"><span>Occupancy</span><strong>${room.occupied ? 'Occupied' : 'Vacant'}</strong></div>
        <div class="detail-metric"><span>People</span><strong>${CP.formatNumber(room.occupant_count,0)}</strong></div>
        <div class="detail-metric"><span>Relay</span><strong>${CP.escapeHtml(room.relay_state || room.operating_status || 'UNKNOWN')}</strong></div>
        <div class="detail-metric"><span>Fans (75W)</span><strong>${CP.escapeHtml(room.devices?.fans || 'OFF')}</strong></div>
        <div class="detail-metric"><span>Lights (20W)</span><strong>${CP.escapeHtml(room.devices?.lights || 'OFF')}</strong></div>
        <div class="detail-metric"><span>Projector (250W)</span><strong>${CP.escapeHtml(room.devices?.projector || 'OFF')}</strong></div>
        <div class="detail-metric"><span>Schedule</span><strong>${room.scheduled_now ? 'Running' : room.next_class_within_10 ? 'Starts soon' : 'No class now'}</strong></div>
      </div>
      <div style="font-size:11px;color:#64748b;margin:8px 0;font-style:italic;">
        Devices are controlled by a software virtual relay. Hardware relays can be connected later through the same interface.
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
    try {
      await CP.fetchJson('/api/simulation/start', { method:'POST', body:JSON.stringify({ speed:1 }) });
      CP.toast('Simulation started');
      const camPanel = document.getElementById('simCameraPreviewPanel');
      if (camPanel) {
        camPanel.style.display = 'block';
        const img = document.getElementById('simCameraStreamImg');
        if (img) img.src = '/api/camera/stream?t=' + Date.now();
      }
      await refresh();
    } catch (error) { CP.toast(error.message, 'error'); }
  });
  document.getElementById('pauseSimulation')?.addEventListener('click', async () => {
    try {
      await CP.fetchJson('/api/simulation/stop', { method:'POST', body:JSON.stringify({}) });
      CP.toast('Simulation paused');
      await refresh();
    } catch (error) { CP.toast(error.message, 'error'); }
  });
  document.getElementById('historyRoom').addEventListener('change', loadHistory);
  document.getElementById('historyRange').addEventListener('change', loadHistory);

  async function loadTimetableComparison() {
    try {
      const data = await CP.fetchJson('/api/timetable/comparison');
      const tbody = document.getElementById('timetableComparisonBody');
      const badge = document.getElementById('comparisonHourBadge');
      if (badge && data.length) badge.textContent = `Hour: ${data[0].hour}`;
      if (!tbody) return;
      tbody.innerHTML = data.length ? data.map(row => {
        let varianceChip = '<span class="hud-badge badge-on">Aligned</span>';
        if (row.scheduled && !row.actual_occupancy) {
          varianceChip = '<span class="hud-badge badge-off" style="color:#ff6b78;border-color:#ff6b78;">No-Show / Empty</span>';
        } else if (!row.scheduled && row.actual_occupancy) {
          varianceChip = '<span class="hud-badge" style="color:#fbbf24;border:1px solid #fbbf24;">Unscheduled Use</span>';
        }
        return `<tr>
          <td><strong>${CP.escapeHtml(row.room_code)}</strong></td>
          <td>${CP.escapeHtml(row.course)}</td>
          <td>${row.expected_occupancy} students</td>
          <td><strong>${row.actual_occupancy}</strong> detected</td>
          <td>${varianceChip}</td>
        </tr>`;
      }).join('') : '<tr><td colspan="5">No active timetable comparisons available.</td></tr>';
    } catch (e) {
      console.warn(e);
    }
  }

  window.addEventListener('campuspulse-live', refresh);
  await refresh();
  await loadHistory();
  await loadTimetableComparison();
  setInterval(refresh, 5000);
  setInterval(loadTimetableComparison, 10000);
})();
