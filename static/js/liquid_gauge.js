window.renderLiquidGauge = function (canvasId, savedKwh, baselineKwh) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext('2d');
  const w = canvas.width, h = canvas.height;
  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const ratio = Math.max(0.08, Math.min(1, (Number(savedKwh) || 0) / Math.max(1, Number(baselineKwh) || 20)));
  let progress = reduced ? ratio : 0;
  let phase = 0;

  function draw() {
    ctx.clearRect(0, 0, w, h);
    const gx = w * 0.25, gy = h * 0.2, gw = w * 0.5, gh = h * 0.68;
    // Glass outline
    ctx.strokeStyle = '#38bdf8';
    ctx.lineWidth = 3;
    ctx.strokeRect(gx, gy, gw, gh);

    // Pouring stream
    if (!reduced && progress < ratio) {
      ctx.fillStyle = '#36d7bd';
      ctx.fillRect(w * 0.48, 0, 5, gy + gh * (1 - progress));
    }

    // Liquid fill with wave
    const fillH = gh * progress;
    const topY = gy + gh - fillH;
    ctx.save();
    ctx.beginPath();
    ctx.rect(gx + 2, gy + 2, gw - 4, gh - 4);
    ctx.clip();
    const grad = ctx.createLinearGradient(0, topY, 0, gy + gh);
    grad.addColorStop(0, '#36d7bd');
    grad.addColorStop(1, '#0284c7');
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.moveTo(gx, gy + gh);
    for (let x = gx; x <= gx + gw; x += 6) {
      const wave = reduced ? 0 : Math.sin((x * 0.08) + phase) * 3;
      ctx.lineTo(x, topY + wave);
    }
    ctx.lineTo(gx + gw, gy + gh);
    ctx.closePath();
    ctx.fill();
    ctx.restore();

    // Label
    ctx.fillStyle = '#f8fafc';
    ctx.font = 'bold 14px sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(`${(Number(savedKwh) || 0).toFixed(1)} kWh saved`, w / 2, h - 6);

    if (!reduced) {
      if (progress < ratio) progress = Math.min(ratio, progress + 0.015);
      phase += 0.12;
      requestAnimationFrame(draw);
    }
  }
  draw();
};
