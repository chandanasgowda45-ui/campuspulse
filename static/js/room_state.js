(() => {
  const roomsMap = new Map();
  let bc = null;
  try { bc = new BroadcastChannel('campuspulse_room_state'); } catch (e) {}

  function emit(rooms) {
    rooms.forEach(r => roomsMap.set(r.room_code, r));
    window.dispatchEvent(new CustomEvent('roomstate', { detail: { rooms } }));
  }

  async function poll() {
    if (document.hidden) return;
    try {
      const res = await fetch('/api/control/rooms');
      if (!res.ok) return;
      const data = await res.json();
      emit(data.rooms || []);
    } catch (e) {}
  }

  window.RoomState = {
    poll,
    get(code) { return roomsMap.get(code); },
    getAll() { return Array.from(roomsMap.values()); },
    notifyChange(roomCode, devices) {
      const r = roomsMap.get(roomCode);
      if (r && devices) r.devices = { ...r.devices, ...devices };
      emit(Array.from(roomsMap.values()));
      try { if (bc) bc.postMessage({ roomCode, devices }); } catch (e) {}
      try { localStorage.setItem('cp_room_sync', JSON.stringify({ t: Date.now(), roomCode, devices })); } catch (e) {}
    }
  };

  if (bc) bc.onmessage = () => poll();
  window.addEventListener('storage', (e) => { if (e.key === 'cp_room_sync') poll(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  poll();
  setInterval(poll, 2000);
})();
