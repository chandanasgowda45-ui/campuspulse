window.CampusPulse = (() => {
  const root = document.documentElement;
  const meta = document.querySelector('meta[name="csrf-token"]');

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'
    })[char]);
  }

  function formatNumber(value, digits = 2) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
    return Number(value).toLocaleString(undefined, {
      maximumFractionDigits: digits,
      minimumFractionDigits: digits
    });
  }

  function toast(message, tone = 'success') {
    const region = document.getElementById('toastRegion');
    if (!region) return;
    const item = document.createElement('div');
    item.className = `toast toast-${tone}`;
    item.innerHTML = `<span class="toast-mark">${tone === 'error' ? '!' : '✓'}</span><span>${escapeHtml(message)}</span>`;
    region.appendChild(item);
    requestAnimationFrame(() => item.classList.add('show'));
    setTimeout(() => {
      item.classList.remove('show');
      setTimeout(() => item.remove(), 220);
    }, 4200);
  }

  async function fetchJson(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    const headers = Object.assign({}, options.headers || {});
    if (!['GET', 'HEAD'].includes(method)) {
      headers['X-CSRF-Token'] = meta ? meta.content : '';
      if (options.body && typeof options.body === 'string' && !headers['Content-Type']) {
        headers['Content-Type'] = 'application/json';
      }
    }
    options = { ...options, method, headers };
    const response = await fetch(url, options);
    let payload = null;
    try { payload = await response.json(); } catch (_) {}
    if (!response.ok) {
      const message = payload?.message || payload?.error || payload?.answer || `Request failed (${response.status})`;
      throw new Error(message);
    }
    return payload;
  }

  function setConnection(connected) {
    const banner = document.getElementById('connectionBanner');
    if (banner) banner.hidden = connected;
  }

  function initShell() {
    if (document.body.classList.contains('login-page')) {
      root.dataset.theme = 'dark';
      return;
    }
    try {
      const savedTheme = localStorage.getItem('campuspulse-theme');
      if (savedTheme === 'light' || savedTheme === 'dark') root.dataset.theme = savedTheme;
    } catch (e) {}

    document.getElementById('themeToggle')?.addEventListener('click', () => {
      const isLight = root.dataset.theme === 'light';
      const next = isLight ? 'dark' : 'light';
      root.dataset.theme = next;
      try { localStorage.setItem('campuspulse-theme', next); } catch (e) {}
      window.dispatchEvent(new CustomEvent('themechange', { detail: { theme: next } }));
    });

    const sidebar = document.getElementById('appSidebar');
    const menuButton = document.getElementById('menuButton');
    menuButton?.addEventListener('click', () => {
      const open = sidebar.classList.toggle('open');
      menuButton.setAttribute('aria-expanded', String(open));
    });
    document.querySelectorAll('.primary-nav a').forEach(link => {
      link.addEventListener('click', () => {
        sidebar?.classList.remove('open');
        menuButton?.setAttribute('aria-expanded', 'false');
      });
    });

    const links = [
      ['Dashboard', '/'], ['Rooms', '/rooms'], ['Analytics', '/analytics'],
      ['AI Insights', '/ai-insights'], ['Alerts', '/alerts'], ['ESG Reports', '/esg'],
      ['Audit', '/audit'], ['Settings', '/settings']
    ];
    const backdrop = document.getElementById('commandBackdrop');
    const search = document.getElementById('commandSearch');
    const results = document.getElementById('commandResults');
    function renderCommands(query = '') {
      const needle = query.toLowerCase();
      results.innerHTML = links
        .filter(([name]) => name.toLowerCase().includes(needle))
        .map(([name, href]) => `<button type="button" data-href="${href}"><span>${escapeHtml(name)}</span><b>→</b></button>`)
        .join('');
      results.querySelectorAll('button').forEach(button => button.addEventListener('click', () => {
        window.location.href = button.dataset.href;
      }));
    }
    function openCommands() {
      if (!backdrop) return;
      backdrop.hidden = false;
      renderCommands();
      requestAnimationFrame(() => search?.focus());
    }
    function closeCommands() {
      if (backdrop) backdrop.hidden = true;
    }
    document.getElementById('commandButton')?.addEventListener('click', openCommands);
    backdrop?.addEventListener('click', event => {
      if (event.target === backdrop) closeCommands();
    });
    search?.addEventListener('input', () => renderCommands(search.value));
    document.addEventListener('keydown', event => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        backdrop?.hidden ? openCommands() : closeCommands();
      }
      if (event.key === 'Escape') closeCommands();
    });
  }

  function initLogin() {
    const toggle = document.getElementById('passwordToggle');
    const password = document.getElementById('password');
    toggle?.addEventListener('click', () => {
      const visible = password.type === 'text';
      password.type = visible ? 'password' : 'text';
      toggle.textContent = visible ? 'Show' : 'Hide';
      toggle.setAttribute('aria-label', visible ? 'Show password' : 'Hide password');
    });
    const form = document.getElementById('loginForm');
    form?.addEventListener('submit', () => {
      const submit = form.querySelector('.login-submit');
      submit?.classList.add('loading');
      submit?.setAttribute('aria-busy', 'true');
    });
    const scene = document.getElementById('loginScene');
    if (scene && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      document.addEventListener('pointermove', event => {
        const x = (event.clientX / window.innerWidth - 0.5) * 12;
        const y = (event.clientY / window.innerHeight - 0.5) * 12;
        scene.style.transform = `rotateX(${-y}deg) rotateY(${x}deg)`;
      });
      const card = document.getElementById('loginCard');
      card?.addEventListener('pointermove', event => {
        const rect = card.getBoundingClientRect();
        const x = (event.clientX - rect.left) / rect.width - 0.5;
        const y = (event.clientY - rect.top) / rect.height - 0.5;
        card.style.transform = `perspective(900px) rotateY(${x * 3}deg) rotateX(${-y * 3}deg)`;
      });
      card?.addEventListener('pointerleave', () => { card.style.transform = ''; });
    }
  }

  function drawLineChart(canvas, labels, series, options = {}) {
    if (!canvas) return;
    const parent = canvas.parentElement;
    const rect = parent.getBoundingClientRect();
    canvas.width = Math.max(320, Math.floor(rect.width || 700));
    canvas.height = options.height || 260;
    const ctx = canvas.getContext('2d');
    const styles = getComputedStyle(document.documentElement);
    const ink = styles.getPropertyValue('--chart-ink').trim() || '#7f91a8';
    const grid = styles.getPropertyValue('--chart-grid').trim() || 'rgba(130,145,170,.18)';
    const pad = { left: 48, right: 18, top: 18, bottom: 38 };
    const w = canvas.width - pad.left - pad.right;
    const h = canvas.height - pad.top - pad.bottom;
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const all = series.flatMap(s => s.data.map(Number)).filter(Number.isFinite);
    let min = options.min ?? (all.length ? Math.min(0, ...all) : 0);
    let max = options.max ?? (all.length ? Math.max(...all) : 1);
    if (max === min) max = min + 1;
    const y = value => pad.top + h - ((value - min) / (max - min)) * h;
    const x = index => pad.left + (labels.length <= 1 ? w / 2 : (index / (labels.length - 1)) * w);

    ctx.font = '12px "Segoe UI Variable", "Segoe UI", sans-serif';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    ctx.strokeStyle = grid;
    ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const yy = pad.top + (h / 4) * i;
      ctx.beginPath(); ctx.moveTo(pad.left, yy); ctx.lineTo(pad.left + w, yy); ctx.stroke();
      const value = max - ((max - min) / 4) * i;
      ctx.fillStyle = ink;
      ctx.fillText(Number(value).toFixed(options.digits ?? 1), pad.left - 10, yy);
    }
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const step = Math.max(1, Math.ceil(labels.length / 6));
    labels.forEach((label, i) => {
      if (i % step !== 0 && i !== labels.length - 1) return;
      ctx.fillStyle = ink;
      ctx.fillText(String(label).length > 10 ? String(label).slice(5, 10) : label, x(i), pad.top + h + 10);
    });

    canvas._chart = { labels, series, x, y, pad, w, h, min, max };
    series.forEach((item, seriesIndex) => {
      if (!item.data.length) return;
      ctx.beginPath();
      item.data.forEach((value, i) => {
        const xx = x(i);
        const yy = y(Number(value) || 0);
        if (i === 0) ctx.moveTo(xx, yy); else ctx.lineTo(xx, yy);
      });
      ctx.strokeStyle = item.color || ['#36d7bd', '#a89cff', '#ffbe55'][seriesIndex % 3];
      ctx.lineWidth = item.width || 2.5;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.stroke();
      if (item.fill) {
        ctx.lineTo(x(item.data.length - 1), pad.top + h);
        ctx.lineTo(x(0), pad.top + h);
        ctx.closePath();
        ctx.fillStyle = item.fill;
        ctx.fill();
      }
    });
  }

  function bindChartTooltip(canvas) {
    let tooltip = canvas.parentElement.querySelector('.chart-tooltip');
    if (!tooltip) {
      tooltip = document.createElement('div');
      tooltip.className = 'chart-tooltip';
      canvas.parentElement.appendChild(tooltip);
    }
    canvas.addEventListener('mousemove', event => {
      const chart = canvas._chart;
      if (!chart || !chart.labels.length) return;
      const rect = canvas.getBoundingClientRect();
      const px = (event.clientX - rect.left) * (canvas.width / rect.width);
      let index = Math.round(((px - chart.pad.left) / chart.w) * (chart.labels.length - 1));
      index = Math.max(0, Math.min(chart.labels.length - 1, index));
      const parts = chart.series.map(series => `${escapeHtml(series.label)}: ${escapeHtml(formatNumber(series.data[index], 3))}`);
      tooltip.innerHTML = `<strong>${escapeHtml(chart.labels[index])}</strong>${parts.join('<br>')}`;
      tooltip.style.left = `${event.clientX - rect.left + 12}px`;
      tooltip.style.top = `${event.clientY - rect.top - 12}px`;
      tooltip.classList.add('show');
    });
    canvas.addEventListener('mouseleave', () => tooltip.classList.remove('show'));
  }

  function initGlobalPolling() {
    const liveKey = document.body.dataset.liveRefresh;
    if (!liveKey) return;
    if (window.io) {
      const socket = window.io();
      socket.on('connect', () => setConnection(true));
      socket.on('disconnect', () => setConnection(false));
      ['room_status', 'alert_update', 'health_update'].forEach(event => {
        socket.on(event, () => window.dispatchEvent(new CustomEvent('campuspulse-live', { detail: { event } })));
      });
    } else {
      setInterval(() => window.dispatchEvent(new CustomEvent('campuspulse-live', { detail: { event:'poll' } })), 5000);
    }
  }

  initShell();
  initLogin();
  initGlobalPolling();

  return { escapeHtml, formatNumber, fetchJson, toast, setConnection, drawLineChart, bindChartTooltip };
})();

// Cold-start banner (>4s fetch) & guest read-only UI guard
(() => {
  const origFetch = window.fetch;
  if (origFetch) {
    window.fetch = async (...args) => {
      const banner = document.getElementById('coldStartBanner');
      const url = String(args[0] || '');
      const essential = url.includes('/api/state') || url.includes('/api/rooms');
      const timer = essential ? setTimeout(() => { if (banner) banner.hidden = false; }, 4000) : null;
      try {
        const res = await origFetch(...args);
        if (timer) clearTimeout(timer);
        if (res.status >= 500) {
          if (banner) banner.hidden = false;
        } else if (res.ok && banner) {
          banner.hidden = true;
        }
        return res;
      } catch (err) {
        if (timer) clearTimeout(timer);
        if (banner) banner.hidden = false;
        throw err;
      }
    };
  }
  document.addEventListener('DOMContentLoaded', () => {
    if (document.body.dataset.role === 'guest') {
      document.querySelectorAll('button[data-mutating], .btn-off, .btn-on').forEach(btn => {
        btn.disabled = true;
        btn.title = 'Demo is read-only';
      });
    }
  });
})();
