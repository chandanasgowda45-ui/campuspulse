/**
 * CampusPulse 3D Classroom View & Digital Twin
 * Three.js procedural classrooms, OrbitControls, live telemetry, Heatmap, 2D Blueprint, and PiP stream
 */

(function () {
  'use strict';

  // Check if Three.js is loaded
  if (typeof THREE === 'undefined') {
    console.error('Three.js is not loaded.');
    return;
  }

  // --- STATE ---
  let scene, camera, renderer, controls;
  let container = document.getElementById('threeCanvasContainer');
  let animationFrameId = null;

  let currentViewMode = '3D'; // '3D' or 'BLUEPRINT'
  let isHeatmapActive = false;
  let isShowcaseActive = false;
  let isLowEffects = (localStorage.getItem('cp_low_effects') === '1');
  let selectedRoomCode = 'OVERVIEW'; // 'OVERVIEW' or room_code e.g. 'R01', 'R11'
  let roomsData = {}; // keyed by room_code

  // Particle energy flow lines
  const wireParticleStreams = []; // list of { points, mesh, progress }

  // Three.js groups
  const overviewGroup = new THREE.Group();
  const singleRoomGroup = new THREE.Group();
  const heatmapGroup = new THREE.Group();
  const blueprintGroup = new THREE.Group();

  // Animated elements (fans, pulses)
  const fanRotators = []; // list of { mesh, getSpeed: () => number }
  const heatPulses = [];
  let clock = new THREE.Clock();

  // Classroom procedural layout constants (in meters)
  const ROOM_W = 10;
  const ROOM_D = 8;
  const ROOM_H = 3.2;

  // Overview grid layout: 11 rooms (3 rows x 4 columns with 1 open slot)
  const GRID_COLS = 4;
  const SPACING_X = 14;
  const SPACING_Z = 12;

  // Materials Cache
  const materials = {
    floor: new THREE.MeshStandardMaterial({ color: 0xb45309, roughness: 0.8 }),
    wall: new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.9, transparent: true, opacity: 0.85 }),
    frontWall: new THREE.MeshStandardMaterial({ color: 0x334155, transparent: true, opacity: 0.25 }),
    board: new THREE.MeshStandardMaterial({ color: 0x166534, roughness: 0.5 }),
    desk: new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.6 }),
    chair: new THREE.MeshStandardMaterial({ color: 0x92400e, roughness: 0.7 }),
    fan: new THREE.MeshStandardMaterial({ color: 0x94a3b8, metalness: 0.3 }),
    lightOff: new THREE.MeshStandardMaterial({ color: 0x334155 }),
    lightOn: new THREE.MeshBasicMaterial({ color: 0xffffff }),
    projector: new THREE.MeshStandardMaterial({ color: 0x0f172a }),
    beam: new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.18,
      side: THREE.DoubleSide
    }),
    person: new THREE.MeshStandardMaterial({ color: 0x0ea5e9, roughness: 0.5 }),
    blueprintBg: 0xe0f2fe,
    blueprintLine: new THREE.LineBasicMaterial({ color: 0x64748b, linewidth: 1 }),
    blueprintHighlight: new THREE.LineBasicMaterial({ color: 0x38bdf8, linewidth: 2 })
  };

  // --- INIT THREE.JS ---
  function initThree() {
    if (!container) return;
    const width = container.clientWidth || 800;
    const height = container.clientHeight || 600;

    // 1. Scene
    scene = new THREE.Scene();
    scene.background = new THREE.Color(0xe0f2fe);

    // 2. Camera (Perspective default)
    camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 500);
    setCameraOverview();

    // 3. Renderer (with WebGL fallback)
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'high-performance' });
      renderer.setSize(width, height);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
      container.innerHTML = '';
      container.appendChild(renderer.domElement);
    } catch (e) {
      console.warn("WebGL not supported or disabled:", e);
      container.innerHTML = `
        <div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;color:#94a3b8;padding:24px;text-align:center;">
          <div style="font-size:32px;margin-bottom:12px;">📊</div>
          <h3 style="color:#f1f5f9;margin:0 0 8px;">3D WebGL Acceleration Unavailable</h3>
          <p style="max-width:440px;font-size:12px;margin:0 0 16px;">Your browser or cloud environment is running without hardware 3D WebGL acceleration. Use the 2D Blueprint schematic below or view 2D Room details.</p>
          <a href="/rooms" class="primary-button" style="text-decoration:none;font-size:12px;padding:8px 16px;">View 2D Classroom Grid</a>
        </div>`;
      return;
    }

    // 4. OrbitControls
    if (typeof THREE.OrbitControls !== 'undefined') {
      controls = new THREE.OrbitControls(camera, renderer.domElement);
      controls.enableDamping = true;
      controls.dampingFactor = 0.05;
      controls.maxPolarAngle = Math.PI / 2 - 0.05; // prevent going below floor
      controls.minDistance = 2;
      controls.maxDistance = 150;
    }

    // 5. Lighting
    const ambientLight = new THREE.AmbientLight(0xffffff, 0.7);
    scene.add(ambientLight);

    const dirLight = new THREE.DirectionalLight(0xffffff, 0.6);
    dirLight.position.set(20, 40, 20);
    scene.add(dirLight);

    // Groups
    scene.add(overviewGroup);
    scene.add(singleRoomGroup);
    scene.add(heatmapGroup);
    scene.add(blueprintGroup);

    // Resize handler
    window.addEventListener('resize', onWindowResize);

    // Build Overview representation
    buildOverviewFloorplan();

    // Start animation loop
    animate();
  }

  function setCameraOverview() {
    camera.position.set(20, 38, 48);
    if (controls) {
      controls.target.set(20, 0, 10);
      controls.update();
    }
  }

  // Smooth camera fly-in
  let targetCamPos = null;
  let targetControlsTarget = null;
  function flyCameraTo(pos, lookTarget) {
    targetCamPos = pos.clone();
    targetControlsTarget = lookTarget.clone();
  }

  function setCameraSingleRoom() {
    camera.position.set(0, 7, 11);
    if (controls) {
      controls.target.set(0, 1.2, 0);
      controls.update();
    }
  }

  function setCameraBlueprint(isOverview) {
    if (isOverview) {
      camera.position.set(20, 60, 10);
      if (controls) {
        controls.target.set(20, 0, 10);
        controls.update();
      }
    } else {
      camera.position.set(0, 20, 0);
      if (controls) {
        controls.target.set(0, 0, 0);
        controls.update();
      }
    }
  }

  // --- PROCEDURAL CLASSROOM BUILDER ---
  function createClassroomMesh(roomCode, isDetailed = false) {
    const group = new THREE.Group();
    group.userData = { roomCode: roomCode, isDetailed: isDetailed };

    // 1. Floor
    const floorGeo = new THREE.PlaneGeometry(ROOM_W, ROOM_D);
    const floor = new THREE.Mesh(floorGeo, materials.floor);
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = false;
    group.add(floor);

    // Floor outline
    const floorEdges = new THREE.EdgesGeometry(floorGeo);
    const floorLine = new THREE.LineSegments(floorEdges, new THREE.LineBasicMaterial({ color: 0x38bdf8, opacity: 0.4, transparent: true }));
    floorLine.rotation.x = -Math.PI / 2;
    floorLine.position.y = 0.01;
    group.add(floorLine);

    // 2. Walls (Back wall at z = -ROOM_D/2, Left at x = -ROOM_W/2, Right at x = ROOM_W/2, Front transparent)
    const backWallGeo = new THREE.BoxGeometry(ROOM_W, ROOM_H, 0.15);
    const backWall = new THREE.Mesh(backWallGeo, materials.wall);
    backWall.position.set(0, ROOM_H / 2, -ROOM_D / 2);
    group.add(backWall);

    const leftWallGeo = new THREE.BoxGeometry(0.15, ROOM_H, ROOM_D);
    const leftWall = new THREE.Mesh(leftWallGeo, materials.wall);
    leftWall.position.set(-ROOM_W / 2, ROOM_H / 2, 0);
    group.add(leftWall);

    const rightWallGeo = new THREE.BoxGeometry(0.15, ROOM_H, ROOM_D);
    const rightWall = new THREE.Mesh(rightWallGeo, materials.wall);
    rightWall.position.set(ROOM_W / 2, ROOM_H / 2, 0);
    group.add(rightWall);

    // Front low/glass wall so camera can peek inside
    const frontWallGeo = new THREE.BoxGeometry(ROOM_W, ROOM_H, 0.15);
    const frontWall = new THREE.Mesh(frontWallGeo, materials.frontWall);
    frontWall.position.set(0, ROOM_H / 2, ROOM_D / 2);
    group.add(frontWall);

    // 3. Whiteboard on back wall
    const boardGeo = new THREE.BoxGeometry(ROOM_W * 0.5, 1.4, 0.05);
    const board = new THREE.Mesh(boardGeo, materials.board);
    board.position.set(0, 1.8, -ROOM_D / 2 + 0.1);
    group.add(board);

    // 4. Teacher's Desk & Chair
    const teacherDeskGeo = new THREE.BoxGeometry(1.6, 0.75, 0.8);
    const teacherDesk = new THREE.Mesh(teacherDeskGeo, materials.desk);
    teacherDesk.position.set(0, 0.75 / 2, -ROOM_D / 2 + 1.4);
    group.add(teacherDesk);

    // 5. Student Desks & Benches (Instanced or grouped)
    // 4 rows x 3 columns
    const deskGeo = new THREE.BoxGeometry(1.8, 0.7, 0.5);
    const benchGeo = new THREE.BoxGeometry(1.8, 0.45, 0.3);

    const startZ = -0.8;
    const spacingZ = 1.4;
    const startX = -2.8;
    const spacingX = 2.8;

    for (let row = 0; row < 4; row++) {
      for (let col = 0; col < 3; col++) {
        const dz = startZ + row * spacingZ;
        const dx = startX + col * spacingX;

        const dMesh = new THREE.Mesh(deskGeo, materials.desk);
        dMesh.position.set(dx, 0.35, dz);
        group.add(dMesh);

        const bMesh = new THREE.Mesh(benchGeo, materials.chair);
        bMesh.position.set(dx, 0.225, dz + 0.45);
        group.add(bMesh);
      }
    }

    // 6. Ceiling Tube Lights (4 tube fixtures)
    const lightsGroup = new THREE.Group();
    const lightPositions = [
      [-2.5, ROOM_H - 0.1, -1.5],
      [2.5, ROOM_H - 0.1, -1.5],
      [-2.5, ROOM_H - 0.1, 1.8],
      [2.5, ROOM_H - 0.1, 1.8]
    ];
    const tubeGeo = new THREE.CylinderGeometry(0.04, 0.04, 1.8, 8);
    tubeGeo.rotateZ(Math.PI / 2);

    group.userData.tubes = [];
    lightPositions.forEach(pos => {
      const fixture = new THREE.Mesh(tubeGeo, materials.lightOff);
      fixture.position.set(pos[0], pos[1], pos[2]);
      lightsGroup.add(fixture);
      group.userData.tubes.push(fixture);
    });
    group.add(lightsGroup);

    // 7. Ceiling Fans (2 spinning fans)
    const fanPositions = [
      [0, ROOM_H - 0.25, -1.5],
      [0, ROOM_H - 0.25, 1.8]
    ];
    group.userData.fanBlades = [];

    fanPositions.forEach(pos => {
      const fanBase = new THREE.Group();
      fanBase.position.set(pos[0], pos[1], pos[2]);

      // Downrod
      const rodGeo = new THREE.CylinderGeometry(0.02, 0.02, 0.3, 8);
      const rod = new THREE.Mesh(rodGeo, materials.fan);
      fanBase.add(rod);

      // Blades Group
      const bladesGroup = new THREE.Group();
      bladesGroup.position.y = -0.15;

      const centerCapGeo = new THREE.CylinderGeometry(0.12, 0.12, 0.05, 12);
      const cap = new THREE.Mesh(centerCapGeo, materials.fan);
      bladesGroup.add(cap);

      for (let i = 0; i < 3; i++) {
        const bladeGeo = new THREE.BoxGeometry(0.8, 0.01, 0.15);
        const blade = new THREE.Mesh(bladeGeo, materials.fan);
        blade.position.x = 0.4;
        const bladePivot = new THREE.Group();
        bladePivot.rotation.y = (i * Math.PI * 2) / 3;
        bladePivot.add(blade);
        bladesGroup.add(bladePivot);
      }

      fanBase.add(bladesGroup);
      group.add(fanBase);
      group.userData.fanBlades.push(bladesGroup);

      fanRotators.push({
        mesh: bladesGroup,
        roomCode: roomCode
      });
    });

    // 8. Projector + Beam
    const projGeo = new THREE.BoxGeometry(0.5, 0.25, 0.4);
    const projector = new THREE.Mesh(projGeo, materials.projector);
    projector.position.set(0, ROOM_H - 0.3, 0.5);
    group.add(projector);

    // Translucent light cone/pyramid to whiteboard
    const beamGeo = new THREE.ConeGeometry(2.4, 3.8, 4, 1, true);
    beamGeo.rotateX(-Math.PI / 2.3);
    const beamMesh = new THREE.Mesh(beamGeo, materials.beam);
    beamMesh.position.set(0, ROOM_H - 0.5, -0.9);
    beamMesh.visible = false;
    group.add(beamMesh);
    group.userData.projectorBeam = beamMesh;

    // 9. Occupants Group (dynamic figures)
    const occupantsGroup = new THREE.Group();
    group.add(occupantsGroup);
    group.userData.occupantsGroup = occupantsGroup;

    // 10. Room Label Canvas Billboard above room
    const labelSprite = createTextSprite(roomCode);
    labelSprite.position.set(0, ROOM_H + 0.8, 0);
    group.add(labelSprite);
    group.userData.labelSprite = labelSprite;

    return group;
  }

  // --- TEXT SPRITE BILLBOARD ---
  function createTextSprite(text) {
    const canvas = document.createElement('canvas');
    canvas.width = 256;
    canvas.height = 96;
    const ctx = canvas.getContext('2d');

    ctx.fillStyle = 'rgba(15, 23, 42, 0.85)';
    ctx.roundRect ? ctx.roundRect(4, 4, 248, 88, 12) : ctx.rect(4, 4, 248, 88);
    ctx.fill();

    ctx.strokeStyle = '#0ea5e9';
    ctx.lineWidth = 4;
    ctx.stroke();

    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 36px "Segoe UI", Roboto, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 128, 48);

    const texture = new THREE.CanvasTexture(canvas);
    const spriteMaterial = new THREE.SpriteMaterial({ map: texture, transparent: true });
    const sprite = new THREE.Sprite(spriteMaterial);
    sprite.scale.set(4, 1.5, 1);
    return sprite;
  }

  // --- OCCUPANT FIGURES GENERATOR ---
  function updateRoomOccupants(roomMesh, count) {
    const group = roomMesh.userData.occupantsGroup;
    if (!group) return;

    // Clear existing
    while (group.children.length > 0) {
      group.remove(group.children[0]);
    }

    if (count <= 0) return;

    // Possible desk chair locations (up to 12)
    const seatPositions = [];
    const startZ = -0.8;
    const spacingZ = 1.4;
    const startX = -2.8;
    const spacingX = 2.8;
    for (let r = 0; r < 4; r++) {
      for (let c = 0; c < 3; c++) {
        seatPositions.push({ x: startX + c * spacingX, z: startZ + r * spacingZ + 0.45 });
      }
    }

    const n = Math.min(count, seatPositions.length);
    const headGeo = new THREE.SphereGeometry(0.18, 12, 12);
    const bodyGeo = new THREE.CylinderGeometry(0.16, 0.22, 0.6, 12);

    for (let i = 0; i < n; i++) {
      const seat = seatPositions[i];
      const person = new THREE.Group();

      const body = new THREE.Mesh(bodyGeo, materials.person);
      body.position.y = 0.55;
      person.add(body);

      const head = new THREE.Mesh(headGeo, materials.person);
      head.position.y = 0.95;
      person.add(head);

      person.position.set(seat.x, 0, seat.z);
      group.add(person);
    }
  }

  // --- BUILD OVERVIEW FLOORPLAN ---
  const roomMeshes = {}; // roomCode -> Mesh

  function buildOverviewFloorplan() {
    overviewGroup.clear();

    const roomCodes = [
      'R01', 'R02', 'R03', 'R04',
      'R05', 'R06', 'R07', 'R08',
      'R09', 'R10', 'R11'
    ];

    roomCodes.forEach((code, idx) => {
      const col = idx % GRID_COLS;
      const row = Math.floor(idx / GRID_COLS);

      const roomMesh = createClassroomMesh(code, false);
      const posX = (col - (GRID_COLS - 1) / 2) * SPACING_X + 20;
      const posZ = row * SPACING_Z;
      roomMesh.position.set(posX, 0, posZ);

      overviewGroup.add(roomMesh);
      roomMeshes[code] = roomMesh;
    });
  }

  // --- BUILD DETAILED SINGLE ROOM ---
  let detailedMesh = null;

  function loadSingleRoom(code) {
    singleRoomGroup.clear();
    detailedMesh = createClassroomMesh(code, true);
    singleRoomGroup.add(detailedMesh);
    applyRoomState(detailedMesh, roomsData[code] || {});
  }

  // --- APPLY TELEMETRY STATE TO 3D MESH ---
  function applyRoomState(mesh, data) {
    if (!mesh || !data) return;

    const count = data.occupant_count !== undefined ? data.occupant_count : (data.occupied ? 1 : 0);
    const devices = data.devices || {};
    const fansOn = devices.fans ? devices.fans === 'ON' : (data.operating_status === 'ACTIVE' || data.operating_status === 'OCCUPIED' || (data.occupied && data.relay_state !== 'OFF'));
    const lightsOn = devices.lights ? devices.lights === 'ON' : (data.operating_status === 'ACTIVE' || data.operating_status === 'OCCUPIED' || (data.occupied && data.relay_state !== 'OFF'));
    const projOn = devices.projector ? devices.projector === 'ON' : (lightsOn && count > 0);

    // 1. Tubes / Lights glow with power-off flash and fade
    if (mesh.userData.tubes) {
      mesh.userData.tubes.forEach(tube => {
        const wasOn = tube.userData.isOn;
        if (wasOn && !lightsOn) {
          // Flash-and-fade animation
          tube.material = new THREE.MeshBasicMaterial({ color: 0x38bdf8 });
          setTimeout(() => { tube.material = materials.lightOff; }, 220);
        } else {
          tube.material = lightsOn ? materials.lightOn : materials.lightOff;
        }
        tube.userData.isOn = lightsOn;
      });
    }

    // 2. Projector beam
    if (mesh.userData.projectorBeam) {
      mesh.userData.projectorBeam.visible = projOn;
    }

    // 3. Occupants
    updateRoomOccupants(mesh, count);
  }

  // --- HEATMAP GENERATOR ---
  function updateHeatmap() {
    heatmapGroup.clear();
    heatPulses.length = 0;

    if (!isHeatmapActive) return;

    // Helper: color for power
    function getHeatColor(kw) {
      // 0 -> Blue (0x0044ff), 0.5 -> Green (0x00ff66), 1.0 -> Yellow (0xffff00), 1.5+ -> Red (0xff0000)
      if (kw <= 0.1) return new THREE.Color(0x0044ff);
      if (kw <= 0.6) return new THREE.Color(0x00ff88);
      if (kw <= 1.2) return new THREE.Color(0xffcc00);
      return new THREE.Color(0xff2200);
    }

    if (selectedRoomCode === 'OVERVIEW') {
      // Create heat planes for all 11 rooms
      Object.keys(roomMeshes).forEach(code => {
        const mesh = roomMeshes[code];
        const data = roomsData[code] || {};
        const kw = data.power_kw !== undefined ? data.power_kw : (data.estimated_power_kw || 0.1);

        const heatColor = getHeatColor(kw);
        const heatMat = new THREE.MeshBasicMaterial({
          color: heatColor,
          transparent: true,
          opacity: 0.35,
          side: THREE.DoubleSide
        });

        const plane = new THREE.Mesh(new THREE.PlaneGeometry(ROOM_W, ROOM_D), heatMat);
        plane.rotation.x = -Math.PI / 2;
        plane.position.copy(mesh.position);
        plane.position.y = 0.05;
        heatmapGroup.add(plane);

        // Heat pulse sphere
        const pulseGeo = new THREE.SphereGeometry(1.5, 16, 16);
        const pulseMat = new THREE.MeshBasicMaterial({
          color: heatColor,
          transparent: true,
          opacity: 0.4,
          wireframe: true
        });
        const pulse = new THREE.Mesh(pulseGeo, pulseMat);
        pulse.position.copy(mesh.position);
        pulse.position.y = 1.6;
        heatmapGroup.add(pulse);
        heatPulses.push(pulse);
      });
    } else {
      // Single room detailed heatmap
      const data = roomsData[selectedRoomCode] || {};
      const kw = data.power_kw !== undefined ? data.power_kw : (data.estimated_power_kw || 0.1);
      const heatColor = getHeatColor(kw);

      const heatMat = new THREE.MeshBasicMaterial({
        color: heatColor,
        transparent: true,
        opacity: 0.38,
        side: THREE.DoubleSide
      });
      const plane = new THREE.Mesh(new THREE.PlaneGeometry(ROOM_W, ROOM_D), heatMat);
      plane.rotation.x = -Math.PI / 2;
      plane.position.y = 0.05;
      heatmapGroup.add(plane);

      // Pulsing domes over appliances and occupants
      const pulseGeo = new THREE.SphereGeometry(1.2, 16, 16);
      const pulseMat = new THREE.MeshBasicMaterial({
        color: heatColor,
        transparent: true,
        opacity: 0.35,
        wireframe: true
      });
      const pulse = new THREE.Mesh(pulseGeo, pulseMat);
      pulse.position.set(0, 1.2, 0);
      heatmapGroup.add(pulse);
      heatPulses.push(pulse);
    }
  }

  // --- 2D BLUEPRINT VIEW ---
  function updateBlueprintView() {
    blueprintGroup.clear();

    if (currentViewMode !== 'BLUEPRINT') {
      blueprintGroup.visible = false;
      scene.background = new THREE.Color(0xe0f2fe);
      return;
    }

    blueprintGroup.visible = true;
    scene.background = new THREE.Color(materials.blueprintBg);

    // Add white grid
    const grid = new THREE.GridHelper(120, 60, 0x38bdf8, 0x1e3a5f);
    grid.position.y = 0.02;
    blueprintGroup.add(grid);

    // Schematic outlines
    function createRoomSchematic(centerPos, code) {
      const g = new THREE.Group();
      g.position.copy(centerPos);

      // Wall outline
      const wallPts = [
        new THREE.Vector3(-ROOM_W / 2, 0.1, -ROOM_D / 2),
        new THREE.Vector3(ROOM_W / 2, 0.1, -ROOM_D / 2),
        new THREE.Vector3(ROOM_W / 2, 0.1, ROOM_D / 2),
        new THREE.Vector3(-ROOM_W / 2, 0.1, ROOM_D / 2),
        new THREE.Vector3(-ROOM_W / 2, 0.1, -ROOM_D / 2)
      ];
      const wallLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(wallPts),
        materials.blueprintHighlight
      );
      g.add(wallLine);

      // Door gap indicator
      const doorPts = [
        new THREE.Vector3(ROOM_W / 2 - 1.2, 0.12, ROOM_D / 2),
        new THREE.Vector3(ROOM_W / 2, 0.12, ROOM_D / 2 - 1.2)
      ];
      const doorLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(doorPts),
        materials.blueprintHighlight
      );
      g.add(doorLine);

      // Desks outlines
      const startZ = -0.8;
      const spacingZ = 1.4;
      const startX = -2.8;
      const spacingX = 2.8;

      for (let r = 0; r < 4; r++) {
        for (let c = 0; c < 3; c++) {
          const dx = startX + c * spacingX;
          const dz = startZ + r * spacingZ;
          const deskBox = new THREE.BoxGeometry(1.8, 0.05, 0.5);
          const deskEdges = new THREE.EdgesGeometry(deskBox);
          const deskLine = new THREE.LineSegments(deskEdges, materials.blueprintLine);
          deskLine.position.set(dx, 0.1, dz);
          g.add(deskLine);
        }
      }

      // Fan markers
      const fanMarkers = [
        new THREE.Vector3(0, 0.1, -1.5),
        new THREE.Vector3(0, 0.1, 1.8)
      ];
      fanMarkers.forEach(pos => {
        const circleGeo = new THREE.BufferGeometry();
        const points = [];
        const segs = 24;
        for (let i = 0; i <= segs; i++) {
          const theta = (i / segs) * Math.PI * 2;
          points.push(new THREE.Vector3(pos.x + 0.4 * Math.cos(theta), 0.1, pos.z + 0.4 * Math.sin(theta)));
        }
        circleGeo.setFromPoints(points);
        const circle = new THREE.Line(circleGeo, materials.blueprintHighlight);
        g.add(circle);
      });

      return g;
    }

    if (selectedRoomCode === 'OVERVIEW') {
      Object.keys(roomMeshes).forEach(code => {
        const mesh = roomMeshes[code];
        blueprintGroup.add(createRoomSchematic(mesh.position, code));
      });
    } else {
      blueprintGroup.add(createRoomSchematic(new THREE.Vector3(0, 0, 0), selectedRoomCode));
    }
  }

  // --- ANIMATION LOOP ---
  function animate() {
    animationFrameId = requestAnimationFrame(animate);

    const delta = clock.getDelta();
    const elapsed = clock.getElapsedTime();

    // 1. Spin fans
    fanRotators.forEach(item => {
      const data = roomsData[item.roomCode] || {};
      const devices = data.devices || {};
      const fansOn = devices.fans ? devices.fans === 'ON' : (data.operating_status === 'ACTIVE' || data.operating_status === 'OCCUPIED' || (data.occupied && data.relay_state !== 'OFF'));
      if (fansOn) {
        item.mesh.rotation.y += delta * 6.5; // smooth rotation
      }
    });

    // 2. Pulse Heatmap spheres
    if (isHeatmapActive) {
      const pulseScale = 1.0 + 0.15 * Math.sin(elapsed * 4);
      heatPulses.forEach(p => {
        p.scale.set(pulseScale, pulseScale, pulseScale);
      });
    }

    // 3. Showcase camera rotation
    if (isShowcaseActive && controls && !controls.state) {
      controls.autoRotate = true;
      controls.autoRotateSpeed = 1.8;
    } else if (controls) {
      controls.autoRotate = false;
    }

    // 4. Smooth camera fly-in interpolation
    if (targetCamPos && camera) {
      camera.position.lerp(targetCamPos, 0.08);
      if (controls && targetControlsTarget) {
        controls.target.lerp(targetControlsTarget, 0.08);
      }
      if (camera.position.distanceTo(targetCamPos) < 0.1) {
        targetCamPos = null;
        targetControlsTarget = null;
      }
    }

    if (controls) controls.update();
    renderer.render(scene, camera);
  }

  function onWindowResize() {
    if (!container || !renderer || !camera) return;
    const width = container.clientWidth;
    const height = container.clientHeight;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height);
  }

  // --- DATA POLLING ---
  async function fetchTelemetry() {
    try {
      const res = await fetch('/api/control/rooms');
      if (!res.ok) return;
      const data = await res.json();
      const list = Array.isArray(data) ? data : (data.rooms || []);

      list.forEach(r => {
        roomsData[r.room_code] = r;
      });

      // Update 3D overview meshes
      Object.keys(roomMeshes).forEach(code => {
        applyRoomState(roomMeshes[code], roomsData[code]);
      });

      // Update single room mesh if visible
      if (selectedRoomCode !== 'OVERVIEW' && detailedMesh) {
        applyRoomState(detailedMesh, roomsData[selectedRoomCode]);
      }

      // Update HUD
      updateHud();

      // Update Heatmap if active
      if (isHeatmapActive) {
        updateHeatmap();
      }
    } catch (e) {
      console.warn('Telemetry fetch error:', e);
    }
  }

  // --- HUD UPDATE ---
  function updateHud() {
    const hudRoomCode = document.getElementById('hudRoomCode');
    const hudBadge = document.getElementById('hudOccupancyBadge');
    const hudPeople = document.getElementById('hudPeopleCount');
    const hudPower = document.getElementById('hudPowerKw');
    const hudRelay = document.getElementById('hudRelayBadge');

    if (!hudRoomCode) return;

    if (selectedRoomCode === 'OVERVIEW') {
      hudRoomCode.innerText = 'Campus Floorplan (11 Rooms)';
      let totalOccupants = 0;
      let totalPower = 0;
      let activeCount = 0;

      Object.values(roomsData).forEach(r => {
        totalOccupants += r.occupant_count !== undefined ? r.occupant_count : (r.occupied ? 1 : 0);
        totalPower += r.power_kw !== undefined ? r.power_kw : (r.estimated_power_kw || 0);
        if (r.operating_status === 'ACTIVE' || r.occupied) activeCount++;
      });

      hudBadge.className = 'hud-badge ' + (activeCount > 0 ? 'badge-occupied' : 'badge-empty');
      hudBadge.innerText = activeCount + ' Rooms Active';
      hudPeople.innerText = totalOccupants + ' total people';
      hudPower.innerText = totalPower.toFixed(2) + ' kW';
      hudRelay.className = 'hud-badge badge-on';
      hudRelay.innerText = 'MONITORING';
    } else {
      const r = roomsData[selectedRoomCode] || {};
      const count = r.occupant_count !== undefined ? r.occupant_count : (r.occupied ? 1 : 0);
      const kw = r.power_kw !== undefined ? r.power_kw : (r.estimated_power_kw || 0);
      const isRelayOn = r.operating_status === 'ACTIVE' || (r.occupied && r.relay_state !== 'OFF');

      hudRoomCode.innerText = selectedRoomCode + (r.room_name ? ' (' + r.room_name + ')' : '');
      hudBadge.className = 'hud-badge ' + (count > 0 ? 'badge-occupied' : 'badge-empty');
      hudBadge.innerText = count > 0 ? 'Occupied' : 'Vacant';
      hudPeople.innerText = count + ' person' + (count === 1 ? '' : 's');
      hudPower.innerText = Number(kw).toFixed(2) + ' kW';
      hudRelay.className = 'hud-badge ' + (isRelayOn ? 'badge-on' : 'badge-off');
      hudRelay.innerText = isRelayOn ? 'RELAY ON' : 'RELAY OFF';
    }
  }

  // --- CAMERA PIP & STATUS CHECK ---
  async function checkCameraStatus() {
    try {
      const res = await fetch('/api/camera/status');
      if (!res.ok) return;
      const data = await res.json();
      const stateEl = document.getElementById('pipCameraState');
      const yoloEl = document.getElementById('pipYoloCount');

      if (stateEl) {
        if (data.mode === 'LIVE' || data.connected) {
          stateEl.innerHTML = '<span style="color:#34d399">● Live CCTV</span>';
        } else {
          stateEl.innerHTML = '<span style="color:#f87171">● Simulated</span>';
        }
      }
      if (yoloEl && data.people_count !== undefined) {
        yoloEl.innerText = 'YOLO: ' + data.people_count + ' person' + (data.people_count === 1 ? '' : 's');
      }
    } catch (e) {
      console.warn('Camera status query error:', e);
    }
  }

  // --- UI INTERACTION SETUP ---
  function setupUI() {
    const roomSelect = document.getElementById('roomSelect');
    const btnBack = document.getElementById('btnBackOverview');
    const btnHeatmap = document.getElementById('btnToggleHeatmap');
    const btnBlueprint = document.getElementById('btnToggleBlueprint');
    const btnPip = document.getElementById('btnTogglePip');
    const pipCamera = document.getElementById('pipCamera');
    const pipCloseBtn = document.getElementById('pipCloseBtn');
    const heatLegend = document.getElementById('heatmapLegend');

    // Low Effects Toggle
    const btnLowFx = document.getElementById('btnToggleLowEffects');
    if (btnLowFx) {
      if (isLowEffects) btnLowFx.classList.add('active');
      btnLowFx.addEventListener('click', function() {
        isLowEffects = !isLowEffects;
        localStorage.setItem('cp_low_effects', isLowEffects ? '1' : '0');
        this.classList.toggle('active', isLowEffects);
        if (renderer) renderer.setPixelRatio(isLowEffects ? 1.0 : Math.min(window.devicePixelRatio || 1, 1.5));
      });
    }

    // Room Selection Dropdown with smooth camera fly-in transition
    if (roomSelect) {
      roomSelect.addEventListener('change', function () {
        selectedRoomCode = this.value;
        if (selectedRoomCode === 'OVERVIEW') {
          overviewGroup.visible = true;
          singleRoomGroup.visible = false;
          if (btnBack) btnBack.style.display = 'none';
          flyCameraTo(new THREE.Vector3(20, 38, 48), new THREE.Vector3(20, 0, 10));
        } else {
          overviewGroup.visible = false;
          singleRoomGroup.visible = true;
          loadSingleRoom(selectedRoomCode);
          if (btnBack) btnBack.style.display = 'inline-block';
          flyCameraTo(new THREE.Vector3(0, 7, 11), new THREE.Vector3(0, 1.2, 0));
        }
        updateHud();
        if (isHeatmapActive) updateHeatmap();
        if (currentViewMode === 'BLUEPRINT') updateBlueprintView();
      });
    }

    // Back to Overview Button
    if (btnBack) {
      btnBack.addEventListener('click', function () {
        if (roomSelect) roomSelect.value = 'OVERVIEW';
        selectedRoomCode = 'OVERVIEW';
        overviewGroup.visible = true;
        singleRoomGroup.visible = false;
        btnBack.style.display = 'none';
        if (currentViewMode === '3D') setCameraOverview();
        else setCameraBlueprint(true);
        updateHud();
        if (isHeatmapActive) updateHeatmap();
        if (currentViewMode === 'BLUEPRINT') updateBlueprintView();
      });
    }

    // Heat Map Toggle
    if (btnHeatmap) {
      btnHeatmap.addEventListener('click', function () {
        isHeatmapActive = !isHeatmapActive;
        this.classList.toggle('active', isHeatmapActive);
        if (heatLegend) heatLegend.style.display = isHeatmapActive ? 'block' : 'none';
        updateHeatmap();
      });
    }

    // Showcase Mode Toggle
    const btnShowcase = document.getElementById('btnToggleShowcase');
    if (btnShowcase) {
      btnShowcase.addEventListener('click', function () {
        isShowcaseActive = !isShowcaseActive;
        this.classList.toggle('active', isShowcaseActive);
      });
    }

    // 3D Toolbar Simulation Start/Stop Buttons
    const btnStart = document.getElementById('btn3dStartSim');
    const btnStop = document.getElementById('btn3dStopSim');
    if (btnStart && btnStop) {
      btnStart.addEventListener('click', async () => {
        try {
          await fetch('/api/simulation/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ speed: 1 })
          });
          btnStart.style.display = 'none';
          btnStop.style.display = 'inline-block';
        } catch (e) { console.warn(e); }
      });
      btnStop.addEventListener('click', async () => {
        try {
          await fetch('/api/simulation/stop', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({})
          });
          btnStop.style.display = 'none';
          btnStart.style.display = 'inline-block';
        } catch (e) { console.warn(e); }
      });
    }

    // Blueprint View Toggle
    if (btnBlueprint) {
      btnBlueprint.addEventListener('click', function () {
        currentViewMode = currentViewMode === '3D' ? 'BLUEPRINT' : '3D';
        this.classList.toggle('active', currentViewMode === 'BLUEPRINT');

        if (currentViewMode === 'BLUEPRINT') {
          overviewGroup.visible = false;
          singleRoomGroup.visible = false;
          setCameraBlueprint(selectedRoomCode === 'OVERVIEW');
          updateBlueprintView();
        } else {
          blueprintGroup.visible = false;
          scene.background = new THREE.Color(0xe0f2fe);
          if (selectedRoomCode === 'OVERVIEW') {
            overviewGroup.visible = true;
            singleRoomGroup.visible = false;
            setCameraOverview();
          } else {
            overviewGroup.visible = false;
            singleRoomGroup.visible = true;
            setCameraSingleRoom();
          }
        }
      });
    }

    // PiP Feed Toggle
    if (btnPip && pipCamera) {
      btnPip.addEventListener('click', function () {
        const isVisible = pipCamera.style.display !== 'none';
        pipCamera.style.display = isVisible ? 'none' : 'block';
        this.classList.toggle('active', !isVisible);
      });
    }

    if (pipCloseBtn && pipCamera) {
      pipCloseBtn.addEventListener('click', function () {
        pipCamera.style.display = 'none';
        if (btnPip) btnPip.classList.remove('active');
      });
    }
  }

  // --- BOOTSTRAP ---
  document.addEventListener('DOMContentLoaded', () => {
    initThree();
    setupUI();
    fetchTelemetry();
    checkCameraStatus();

    // CCTV status polling (every 3.0 seconds when tab is active)
    setInterval(() => {
      if (document.hidden) return;
      checkCameraStatus();
    }, 3000);
    window.addEventListener('roomstate', () => fetchTelemetry());
  });
})();

// Shared RoomState & RoomEffects integration
window.addEventListener('roomstate', (e) => {
  if (window.RoomState && window.RoomEffects && e.detail && e.detail.rooms) {
    window._sharedRooms = e.detail.rooms;
  }
});
