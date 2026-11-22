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
  } catch (error) {
    CP.toast(error.message, 'error');
  }
})();
