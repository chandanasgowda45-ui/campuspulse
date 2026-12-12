(() => {
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
  const wallEl = document.getElementById('twinWall');
  const detailEl = document.getElementById('twinDetail');
  const wrapEl = document.getElementById('twinCanvasWrap');
  const lowToggle = document.getElementById('lowEffectsToggle');
  if (window.innerWidth < 900 || (window.devicePixelRatio || 1) > 1.5) lowToggle.checked = true;

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;'
    })[char]);
  }

  function jsonAttribute(value) {
    return escapeHtml(JSON.stringify(value));
  }

  let rooms = [];
  let activeIdx = -1;
  let renderer = null, scene = null, camera = null, controls = null, animId = null;
  let fans = [], clockHands = {};

  function glowClass(r) {
    const map = { saving:'glow-green', active:'glow-teal', waiting:'glow-amber', attention:'glow-orange', wasting:'glow-red', ai_offline:'glow-blue', privacy:'glow-purple' };
    if (r.status && map[r.status]) return map[r.status];
    if (r.privacy_zone || r.control_mode === 'PRIVACY_MANUAL') return 'glow-purple';
    if (r.ai_status === 'AI_OFFLINE') return 'glow-blue';
    if (r.operating_status === 'ON' && !r.occupied) return 'glow-red';
    if (r.control_mode === 'MANUAL_HOLD') return 'glow-amber';
    return 'glow-green';
  }

  function svgThumb(r) {
    const wall = r.privacy_zone ? '#7c3aed' : (r.operating_status === 'ON' ? '#0284c7' : '#94a3b8');
    const floor = r.operating_status === 'ON' ? '#d97706' : '#cbd5e1';
    const people = r.privacy_zone ? '&#x1F6AB;&#x1F4F7;' : `&#x1F465; ${escapeHtml(r.occupant_count)}`;
    return `<svg viewBox="0 0 200 100" width="100%" height="100%">
      <rect width="200" height="100" fill="#e0f2fe"/>
      <polygon points="20,75 100,95 180,75 100,55" fill="${floor}"/>
      <polygon points="20,75 20,25 100,5 100,55" fill="${wall}"/>
      <polygon points="100,55 100,5 180,25 180,75" fill="${wall}" opacity="0.85"/>
      <rect x="45" y="25" width="35" height="18" fill="#166534" rx="2"/>
      <text x="100" y="92" text-anchor="middle" fill="#0f172a" font-size="10" font-weight="bold">${people}</text>
    </svg>`;
  }

  function renderWall() {
    wallEl.innerHTML = rooms.map((r, idx) => {
      const devs = r.devices || {};
      const isPowerOn = (r.power_state || r.operating_status) === 'ON';
      const dots = ['fans','lights','projector','ac'].map(d => {
        const on = devs[d] === 'ON';
        return `<span title="${d.toUpperCase()}: ${on?'ON':'OFF'}" style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${on?'#10b981':'#94a3b8'};"></span>`;
      }).join('');
      const pill = `<span style="font-size:0.68rem;font-weight:700;padding:2px 6px;border-radius:999px;background:${isPowerOn?'#10b981':'#64748b'};color:#fff;">${isPowerOn?'ON':'OFF'}</span>`;
      const tip = isPowerOn ? 'Click to turn everything OFF' : 'Click to turn everything ON';
      return `
      <div class="twin-tile ${glowClass(r)}" data-csp-click="openTwinRoom" data-csp-args='${jsonAttribute([idx])}'>
        <div class="twin-thumb" style="${isPowerOn?'':'filter:saturate(0.35) opacity(0.82);'}">${svgThumb(r)}</div>
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong style="font-size:0.9rem;">${escapeHtml(r.room_code)}</strong>
          <span style="display:flex;gap:4px;align-items:center;">${dots}</span>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;">
          <span style="font-size:0.74rem;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(r.status_label || r.name)}</span>
          <span style="display:flex;gap:4px;align-items:center;">
            ${pill}
            <button class="btn-sm" title="${tip}" style="padding:2px 6px;font-size:0.7rem;" data-csp-click="quickTileToggle" data-csp-args='${jsonAttribute([r.room_code,isPowerOn?'off':'on',r.privacy_zone])}'>&#x23FB;</button>
          </span>
        </div>
      </div>`;
    }).join('');
  }

  function disposeScene() {
    if (animId) { cancelAnimationFrame(animId); animId = null; }
    if (scene) {
      scene.traverse(obj => {
        if (obj.geometry) obj.geometry.dispose();
        if (obj.material) {
          if (Array.isArray(obj.material)) obj.material.forEach(m => m.dispose());
          else obj.material.dispose();
        }
      });
    }
    fans = [];
  }

  function buildRoomScene(r) {
    disposeScene();
    if (!window.THREE) {
      wrapEl.innerHTML = `<div style="padding:24px;text-align:center;">${svgThumb(r)}<p>2D Twin Fallback (WebGL unavailable)</p></div>`;
      return;
    }
    if (!renderer) {
      try {
        renderer = new THREE.WebGLRenderer({ antialias: !lowToggle.checked });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, window.innerWidth < 900 ? 1.25 : 1.5));
        renderer.outputEncoding = THREE.sRGBEncoding;
        wrapEl.innerHTML = '';
        wrapEl.appendChild(renderer.domElement);
      } catch (e) {
        wrapEl.innerHTML = `<div style="padding:24px;text-align:center;">${svgThumb(r)}<p>2D Twin Fallback</p></div>`;
        return;
      }
    }
    const w = wrapEl.clientWidth || 640, h = wrapEl.clientHeight || 460;
    renderer.setSize(w, h);

    scene = new THREE.Scene();
    scene.background = new THREE.Color(0xe0f2fe);
    camera = new THREE.PerspectiveCamera(45, w / h, 0.1, 100);
    camera.position.set(12, 9.5, 13);
    controls = new THREE.OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.target.set(0, 1.2, 0);

    // Real-time wall clock
    const clockFace = new THREE.Mesh(
      new THREE.CylinderGeometry(0.42, 0.42, 0.06, 20),
      new THREE.MeshStandardMaterial({ color: 0xf8fafc })
    );
    clockFace.rotation.x = Math.PI / 2;
    clockFace.position.set(-3.2, 3.0, -3.86);
    scene.add(clockFace);

    // Window with sky gradient
    const win = new THREE.Mesh(
      new THREE.PlaneGeometry(2.2, 1.4),
      new THREE.MeshStandardMaterial({ color: 0x7dd3fc, emissive: 0x0284c7, emissiveIntensity: 0.35 })
    );
    win.position.set(-3.2, 2.0, -3.87);
    scene.add(win);

    // Teacher at the board (when not privacy zone and occupied)
    let teacherArm = null;
    if (!r.privacy_zone && (r.occupant_count || 0) > 0) {
      const tGroup = new THREE.Group();
      const tBody = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.24, 0.9, 10), new THREE.MeshStandardMaterial({ color: 0x6366f1 }));
      tBody.position.y = 0.65;
      const tHead = new THREE.Mesh(new THREE.SphereGeometry(0.18, 10, 10), new THREE.MeshStandardMaterial({ color: 0xfdba74 }));
      tHead.position.y = 1.28;
      teacherArm = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 0.55, 8), new THREE.MeshStandardMaterial({ color: 0x6366f1 }));
      teacherArm.position.set(0.32, 0.95, 0);
      tGroup.add(tBody, tHead, teacherArm);
      tGroup.position.set(1.6, 0, -3.0);
      scene.add(tGroup);
    }

    scene.add(new THREE.HemisphereLight(0xe0f2fe, 0x334155, 0.85));
    const dir = new THREE.DirectionalLight(0xfffbeb, 0.9);
    dir.position.set(6, 10, 6);
    scene.add(dir);
    scene.add(new THREE.AmbientLight(0xffffff, 0.35));

    const isOn = r.operating_status === 'ON';
    // Warm wooden floor
    const floor = new THREE.Mesh(
      new THREE.BoxGeometry(10, 0.2, 8),
      new THREE.MeshStandardMaterial({ color: 0xb45309, roughness: 0.7 })
    );
    scene.add(floor);

    // Pastel walls
    const wallMat = new THREE.MeshStandardMaterial({ color: r.privacy_zone ? 0x6d28d9 : 0x38bdf8, roughness: 0.8 });
    const backWall = new THREE.Mesh(new THREE.BoxGeometry(10, 4, 0.2), wallMat);
    backWall.position.set(0, 2, -4);
    scene.add(backWall);

    // Green chalkboard
    const board = new THREE.Mesh(
      new THREE.BoxGeometry(4.2, 1.6, 0.1),
      new THREE.MeshStandardMaterial({ color: 0x166534, roughness: 0.6 })
    );
    board.position.set(0, 2.1, -3.88);
    scene.add(board);

    // AC unit with status LED
    const ac = new THREE.Mesh(
      new THREE.BoxGeometry(1.6, 0.45, 0.35),
      new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.3 })
    );
    ac.position.set(3.2, 3.2, -3.75);
    scene.add(ac);
    const acLed = new THREE.Mesh(
      new THREE.SphereGeometry(0.06, 8, 8),
      new THREE.MeshStandardMaterial({ color: isOn ? 0x10b981 : 0x475569, emissive: isOn ? 0x10b981 : 0x000000 })
    );
    acLed.position.set(3.8, 3.15, -3.55);
    scene.add(acLed);

    // Ceiling fans
    for (let fx of [-2, 2]) {
      const fanGroup = new THREE.Group();
      fanGroup.position.set(fx, 3.6, 0);
      const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.15, 0.15, 0.1, 12), new THREE.MeshStandardMaterial({ color: 0xf1f5f9 }));
      fanGroup.add(hub);
      for (let a = 0; a < 3; a++) {
        const blade = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.03, 0.18), new THREE.MeshStandardMaterial({ color: 0xcbd5e1 }));
        blade.rotation.y = (a * Math.PI * 2) / 3;
        blade.position.x = Math.cos(blade.rotation.y) * 0.55;
        blade.position.z = -Math.sin(blade.rotation.y) * 0.55;
        fanGroup.add(blade);
      }
      scene.add(fanGroup);
      if (isOn) fans.push(fanGroup);
    }

    // Benches & low-poly students (when not privacy zone)
    const count = r.privacy_zone ? 0 : Math.min(r.occupant_count || 0, 12);
    const benchMat = new THREE.MeshStandardMaterial({ color: 0x92400e });
    const shirtColors = [0x38bdf8, 0xf59e0b, 0x34d399, 0xf472b6];
    let pIdx = 0;
    for (let row = 0; row < 3; row++) {
      for (let col = -1; col <= 1; col += 2) {
        const bench = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.5, 0.7), benchMat);
        bench.position.set(col * 2.0, 0.35, -1.2 + row * 1.6);
        scene.add(bench);
        if (pIdx < count) {
          const person = new THREE.Group();
          const body = new THREE.Mesh(
            new THREE.CylinderGeometry(0.18, 0.22, 0.65, 8),
            new THREE.MeshStandardMaterial({ color: shirtColors[pIdx % shirtColors.length] })
          );
          body.position.y = 0.85;
          const head = new THREE.Mesh(
            new THREE.SphereGeometry(0.16, 10, 10),
            new THREE.MeshStandardMaterial({ color: 0xfdba74 })
          );
          head.position.y = 1.32;
          person.add(body, head);
          person.position.set(col * 2.0, 0, -1.2 + row * 1.6);
          scene.add(person);
          pIdx++;
        }
      }
    }

    let flyT = 0;
    function animate() {
      if (document.hidden) { animId = requestAnimationFrame(animate); return; }
      if (flyT < 1) {
        flyT = Math.min(1, flyT + 0.04);
        const e = 1 - Math.pow(1 - flyT, 3);
        camera.position.set(12 - 4 * e, 9.5 - 3 * e, 13 - 4 * e);
      }
      if (teacherArm) teacherArm.rotation.z = Math.sin(Date.now() * 0.005) * 0.45;
      const curR = (activeIdx >= 0 && rooms[activeIdx]) ? rooms[activeIdx] : r;
      const fansOn = (curR.devices && curR.devices.fans) ? (curR.devices.fans === 'ON') : (curR.operating_status === 'ON');
      if (window.RoomEffects) window.RoomEffects.updateFans(fans, fansOn, lowToggle.checked);
      controls.update();
      renderer.render(scene, camera);
      animId = requestAnimationFrame(animate);
    }
    animate();
  }

  window.openTwinRoom = (idx) => {
    activeIdx = idx;
    const r = rooms[idx];
    wallEl.style.display = 'none';
    detailEl.classList.add('active');
    document.getElementById('dtTitle').textContent = `${r.room_code} · ${r.name}`;
    const holdTxt = r.control_mode === 'MANUAL_HOLD' ? ` (${r.hold_remaining_min}m)` : '';
    document.getElementById('dtMeta').textContent = `${r.block} · Mode: ${r.control_mode}${holdTxt} · ${r.operating_status}`;
    document.getElementById('dtPrivacyNote').style.display = r.privacy_zone ? 'block' : 'none';
    const devs = r.devices || {};
    const devWrap = document.getElementById('dtDeviceBtns');
    if (devWrap) {
      devWrap.innerHTML = ['fans','lights','projector','ac'].map(d => {
        const on = devs[d] === 'ON';
        return `<button class="btn-sm" data-csp-click="dtDevToggle" data-csp-args='${jsonAttribute([d,on?'OFF':'ON'])}'>
          <span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:${on?'#10b981':'#94a3b8'};margin-right:4px;"></span>${d.toUpperCase()}: ${on?'ON':'OFF'}
        </button>`;
      }).join('');
    }
    buildRoomScene(r);
  };

  window.quickTileToggle = async (code, action, isPriv) => {
    if (isPriv && !confirm(`Confirm ${action} on Privacy Zone ${code}?`)) return;
    await fetch(`/api/control/room/${encodeURIComponent(code)}`, {
      method: 'POST', headers: {'Content-Type':'application/json','X-CSRF-Token':csrf},
      body: JSON.stringify({action, confirm_privacy: !!isPriv})
    });
    await load();
  };

  window.dtDevToggle = async (device, state) => {
    if (activeIdx < 0) return;
    const r = rooms[activeIdx];
    let confirm_privacy = false;
    if (r.privacy_zone) {
      if (!confirm(`Confirm ${device} ${state} on Privacy Zone ${r.room_code}?`)) return;
      confirm_privacy = true;
    }
    r.devices[device] = state;
    openTwinRoom(activeIdx);
    const res = await fetch(`/api/control/room/${encodeURIComponent(r.room_code)}`, {
      method: 'POST', headers: {'Content-Type':'application/json','X-CSRF-Token':csrf},
      body: JSON.stringify({action:'device_toggle', device, state, confirm_privacy})
    });
    const j = await res.json().catch(() => ({}));
    if (window.RoomState) window.RoomState.notifyChange(r.room_code, j.devices || { [device]: state });
  };

  window.twinBackToWall = () => {
    disposeScene();
    detailEl.classList.remove('active');
    wallEl.style.display = 'grid';
  };

  window.twinStep = (delta) => {
    if (!rooms.length) return;
    openTwinRoom((activeIdx + delta + rooms.length) % rooms.length);
  };

  window.dtAction = async (action) => {
    if (activeIdx < 0) return;
    const r = rooms[activeIdx];
    let confirm_privacy = false;
    if (r.privacy_zone) {
      if (!confirm(`Confirm ${action} on Privacy Zone ${r.room_code}?`)) return;
      confirm_privacy = true;
    }
    const res = await fetch(`/api/control/room/${encodeURIComponent(r.room_code)}`, {
      method: 'POST', headers: {'Content-Type':'application/json','X-CSRF-Token':csrf},
      body: JSON.stringify({action, confirm_privacy})
    });
    const j = await res.json().catch(() => ({}));
    if (window.RoomState) window.RoomState.notifyChange(r.room_code, j.devices);
  };

  window.addEventListener('keydown', e => {
    if (!detailEl.classList.contains('active')) return;
    if (e.key === 'ArrowLeft') twinStep(-1);
    if (e.key === 'ArrowRight') twinStep(1);
    if (e.key === 'Escape') twinBackToWall();
  });

  window.addEventListener('roomstate', (e) => {
    rooms = (e.detail && e.detail.rooms) || [];
    if (activeIdx < 0) renderWall();
  });
  if (window.RoomState && window.RoomState.getAll().length) {
    rooms = window.RoomState.getAll();
    renderWall();
  }
})();
