(async () => {
  const CP = window.CampusPulse;
  const stream = document.getElementById('chatStream');

  function addMessage(role, text) {
    const message = document.createElement('div');
    message.className = `chat-message ${role}`;
    message.innerHTML = `<strong>${role === 'user' ? 'Operator' : 'CampusPulse'}</strong><p>${CP.escapeHtml(text)}</p>`;
    stream.appendChild(message);
    stream.scrollTop = stream.scrollHeight;
  }

  async function loadData() {
    try {
      const ai = await CP.fetchJson('/api/ai');
      const forecast = ai.forecast || {};
      document.getElementById('forecastValue').textContent =
        forecast.next_kwh !== undefined && forecast.next_kwh !== null
          ? `${CP.formatNumber(forecast.next_kwh,3)} kWh`
          : 'Insufficient';
      document.getElementById('forecastMeta').textContent =
        forecast.model_mae != null
          ? `Model MAE ${CP.formatNumber(forecast.model_mae,4)} · baseline ${CP.formatNumber(forecast.baseline_mae,4)}`
          : 'Not enough stored readings for model metrics.';

      const anomalies = ai.anomalies;
      const anomalyCount = Array.isArray(anomalies) ? anomalies.length : (anomalies?.count ?? 0);
      document.getElementById('anomalyValue').textContent = String(anomalyCount);
      document.getElementById('anomalyMeta').textContent = ai.anomaly_model?.status
        ? `Model status: ${ai.anomaly_model.status}`
        : 'Anomaly detection uses stored simulated readings.';

      const insights = await CP.fetchJson('/api/assistant/insights');
      document.getElementById('insightsProvider').textContent =
        insights.fallback ? 'Fallback' : CP.escapeHtml(insights.provider || 'Advisory');
      document.getElementById('insightsFallback').textContent =
        insights.fallback ? `Fallback summary · ${insights.message || 'Provider unavailable'}` : (insights.summary || 'No advisory summary available.');
    } catch (error) {
      CP.toast(error.message, 'error');
      document.getElementById('insightsFallback').textContent = 'Advisory data unavailable.';
    }
  }

  document.querySelectorAll('.quick-chip').forEach(button => button.addEventListener('click', () => {
    document.getElementById('assistantQuestion').value = button.textContent;
  }));
  document.getElementById('assistantChatForm').addEventListener('submit', async event => {
    event.preventDefault();
    const input = document.getElementById('assistantQuestion');
    const question = input.value.trim();
    if (!question) return;
    addMessage('user', question);
    input.value = '';
    try {
      const data = await CP.fetchJson('/api/assistant/chat', {
        method:'POST', body:JSON.stringify({ question })
      });
      addMessage('assistant', data.answer || data.message || 'No answer available.');
      if (data.fallback) CP.toast('AI provider unavailable; fallback answer shown.', 'error');
    } catch (error) {
      addMessage('assistant', error.message);
      CP.toast(error.message, 'error');
    }
  });

  await loadData();
})();
