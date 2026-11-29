(async () => {
  const CP = window.CampusPulse;
  try {
    const data = await CP.fetchJson('/api/summary?period=monthly');
    const rooms = data.rooms || [];
    const energy = rooms.reduce((sum, room) => sum + (Number(room.total_kwh) || 0), 0);
    const saved = rooms.reduce((sum, room) => sum + (Number(room.estimated_savings) || 0), 0);
    const carbon = rooms.reduce((sum, room) => sum + (Number(room.co2_avoided) || 0), 0);
    document.getElementById('esgEnergy').textContent = `${CP.formatNumber(energy,3)} kWh`;
    document.getElementById('esgSaved').textContent = `${CP.formatNumber(saved,3)} kWh`;
    document.getElementById('esgCarbon').textContent = `${CP.formatNumber(carbon,3)} kg`;

    // Check pilot data availability to adjust label
    try {
      const pilotRes = await CP.fetchJson('/api/pilot/summary');
      const badge = document.getElementById('esgSourceBadge');
      if (badge && pilotRes.data_label) {
        const isMeasured = pilotRes.data_label === 'Measured (pilot)';
        badge.textContent = pilotRes.data_label;
        badge.style.color = isMeasured ? '#10b981' : '#64748b';
        badge.style.fontWeight = 'bold';
        const em = document.getElementById('esgEnergyMeta');
        if (em) em.textContent = isMeasured
          ? 'Calculated with measured pilot device profiles.'
          : 'Calculated with sample demo device profiles.';
      }
    } catch (_) {}
  } catch (error) {
    CP.toast(error.message, 'error');
  }
})();

