(async () => {
  const CP = window.CampusPulse;
  const form = document.getElementById('settingsForm');
  const ranges = {
    tariff_per_kwh:[0,1000],
    co2_kg_per_kwh:[0,10],
    vacancy_timeout_minutes:[0,1440],
    warning_minutes_before_cutoff:[0,1440],
    occupancy_threshold:[0,1]
  };

  function updateSummary(values) {
    const dl = document.querySelector('.settings-summary dl');
    if (!dl) return;
    dl.innerHTML = Object.entries(values).map(([key,value]) => `<div><dt>${CP.escapeHtml(key.replace(/_/g,' ').replace(/\b\w/g, char => char.toUpperCase()))}</dt><dd>${CP.escapeHtml(value)}</dd></div>`).join('');
  }

  try {
    const values = await CP.fetchJson('/api/settings');
    Object.entries(values).forEach(([key,value]) => {
      if (form.elements[key]) form.elements[key].value = value;
    });
    updateSummary(values);
  } catch (error) {
    CP.toast(error.message, 'error');
  }

  if (window.CampusPulseRole === 'admin') {
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const payload = {};
      let valid = true;
      for (const [key,[min,max]] of Object.entries(ranges)) {
        const input = form.elements[key];
        const error = document.querySelector(`[data-error-for="${key}"]`);
        const value = Number(input.value);
        error.textContent = '';
        if (input.value.trim() === '' || !Number.isFinite(value) || value < min || value > max) {
          error.textContent = `Enter a value from ${min} to ${max}.`;
          valid = false;
        } else payload[key] = value;
      }
      if (!valid) return;
      const message = document.getElementById('settingsMessage');
      try {
        const saved = await CP.fetchJson('/api/settings', { method:'PUT', body:JSON.stringify(payload) });
        message.textContent = 'Settings saved';
        CP.toast('Settings saved');
        updateSummary(saved);
      } catch (error) {
        message.textContent = error.message;
        CP.toast(error.message, 'error');
      }
    });

    document.getElementById('loadDemoDataBtn')?.addEventListener('click', async () => {
      try {
        await CP.fetchJson('/api/simulation/demo-seed', { method: 'POST', body: JSON.stringify({}) });
        CP.toast('Demo data loaded successfully into tables.');
      } catch (e) {
        CP.toast(e.message, 'error');
      }
    });

    document.getElementById('clearDemoDataBtn')?.addEventListener('click', async () => {
      if (!confirm('Clear all demo data rows? (Real data will be preserved)')) return;
      try {
        await CP.fetchJson('/api/simulation/demo-clear', { method: 'POST', body: JSON.stringify({}) });
        CP.toast('Demo data cleared.');
      } catch (e) {
        CP.toast(e.message, 'error');
      }
    });
  }
})();
