(async () => {
  const CP = window.CampusPulse;
  let historyRange = '7d';

  async function loadHistory() {
    const room = document.getElementById('analyticsRoom').value;
    try {
      const data = await CP.fetchJson(`/api/history?room=${room}&range=${historyRange}&bucket=hour`);
      const canvas = document.getElementById('energyChart');
      CP.drawLineChart(canvas, data.items.map(item => item.timestamp), [
        { label:'Estimated kWh', data:data.items.map(item => item.energy_kwh), color:'#36d7bd', fill:'rgba(54,215,189,.08)' },
        { label:'Occupancy', data:data.items.map(item => item.occupancy), color:'#a89cff' }
      ], { digits:2 });
      CP.bindChartTooltip(canvas);
    } catch (error) {
      document.querySelector('#energyChart').parentElement.innerHTML = `<div class="error-state">${CP.escapeHtml(error.message)}</div>`;
    }
  }

  async function loadPeriod(period) {
    const container = document.getElementById('periodBreakdown');
    container.innerHTML = '<div class="loading-skeleton">Loading summary…</div>';
    try {
      const data = await CP.fetchJson(`/api/summary?period=${period}`);
      const rooms = data.rooms || [];
      const max = Math.max(1, ...rooms.map(room => Math.max(Number(room.total_kwh) || 0, Number(room.estimated_savings) || 0)));
      container.innerHTML = rooms.length ? rooms.map(room => {
        const width = Math.round((Number(room.total_kwh) || 0) / max * 100);
        return `<div class="breakdown-item"><strong>${CP.escapeHtml(room.room_code)}</strong><div class="breakdown-track"><i style="width:${width}%"></i></div><span>${CP.formatNumber(room.total_kwh,3)} kWh</span></div>`;
      }).join('') : '<div class="empty-state">No period readings are available yet.</div>';
    } catch (error) {
      container.innerHTML = `<div class="error-state">${CP.escapeHtml(error.message)}</div>`;
    }
  }

  async function loadAppliances() {
    try {
      const summary = await CP.fetchJson('/api/summary');
      const breakdown = summary.estimated_appliance_breakdown || {};
      const canvas = document.getElementById('applianceChart');
      const names = Object.keys(breakdown);
      if (!names.length) {
        canvas.parentElement.innerHTML = '<div class="empty-state">No appliance estimates are available until readings are generated.</div>';
        return;
      }
      CP.drawLineChart(canvas, names.map(name => name[0].toUpperCase() + name.slice(1)), [
        { label:'Wasted kWh', data:names.map(name => breakdown[name].wasted_kwh || 0), color:'#ff6b78', fill:'rgba(255,107,120,.08)' },
        { label:'Saved kWh', data:names.map(name => breakdown[name].saved_kwh || 0), color:'#36d7bd', fill:'rgba(54,215,189,.08)' }
      ], { digits:3 });
      CP.bindChartTooltip(canvas);
    } catch (error) {
      CP.toast(error.message, 'error');
    }
  }

  document.querySelectorAll('[data-range]').forEach(button => button.addEventListener('click', () => {
    document.querySelectorAll('[data-range]').forEach(item => item.classList.remove('active'));
    button.classList.add('active');
    historyRange = button.dataset.range;
    loadHistory();
  }));
  document.querySelectorAll('[data-period]').forEach(button => button.addEventListener('click', () => {
    document.querySelectorAll('[data-period]').forEach(item => item.classList.remove('active'));
    button.classList.add('active');
    loadPeriod(button.dataset.period);
  }));
  document.getElementById('analyticsRoom').addEventListener('change', loadHistory);
  await Promise.all([loadHistory(), loadPeriod('daily'), loadAppliances()]);
  setInterval(() => Promise.all([loadHistory(), loadPeriod(document.querySelector('[data-period].active')?.dataset.period || 'daily'), loadAppliances()]), 10000);
})();
