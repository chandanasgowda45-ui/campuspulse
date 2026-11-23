(async () => {
  const CP = window.CampusPulse;
  const stream = document.getElementById('chatStream');
  const form = document.getElementById('assistantChatForm');
  const input = document.getElementById('assistantQuestion');
  const sendBtn = document.getElementById('assistantSendBtn');
  const newChatBtn = document.getElementById('newChatBtn');
  const aiStatusDot = document.getElementById('aiStatusDot');
  const aiStatusLabel = document.getElementById('aiStatusLabel');

  // Simple safe markdown formatter that escapes HTML first
  function renderSafeMarkdown(rawText) {
    if (!rawText) return '';
    // 1. Escape HTML
    let text = CP.escapeHtml(rawText);
    
    // 2. Bold: **text**
    text = text.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
    
    // 3. Inline code: `text`
    text = text.replace(/`([^`]+)`/g, '<code style="background:rgba(255,255,255,0.08);padding:1px 4px;border-radius:4px;font-size:12px;">$1</code>');
    
    // 4. Line breaks
    text = text.replace(/\n/g, '<br>');
    return text;
  }

  function addMessage(role, text, toolsUsed = [], isTyping = false) {
    const message = document.createElement('div');
    message.className = `chat-message ${role}`;
    if (isTyping) message.id = 'typingIndicator';

    let html = `<strong>${role === 'user' ? 'Operator' : 'CampusPulse Assistant'}</strong>`;
    
    if (isTyping) {
      html += `<p style="display:flex;align-items:center;gap:4px;color:var(--muted);"><span class="typing-dot">●</span><span class="typing-dot">●</span><span class="typing-dot">●</span> Thinking…</p>`;
    } else {
      html += `<p>${renderSafeMarkdown(text)}</p>`;
      
      // Render tool chips if used
      if (Array.isArray(toolsUsed) && toolsUsed.length > 0) {
        html += `<div style="display:flex;flex-wrap:wrap;gap:4px;margin-top:8px;">`;
        toolsUsed.forEach(tool => {
          html += `<span style="font-size:10px;background:rgba(54,215,189,0.12);color:var(--accent,#36d7bd);padding:2px 7px;border-radius:999px;border:1px solid rgba(54,215,189,0.25);">used: ${CP.escapeHtml(tool)}</span>`;
        });
        html += `</div>`;
      }
    }
    
    message.innerHTML = html;
    stream.appendChild(message);
    stream.scrollTop = stream.scrollHeight;
    return message;
  }

  function removeTypingIndicator() {
    const indicator = document.getElementById('typingIndicator');
    if (indicator) indicator.remove();
  }

  function updateStatusLine(isConfigured, modelName) {
    if (isConfigured) {
      aiStatusDot.style.background = '#36d7bd';
      aiStatusLabel.textContent = `AI connected (${modelName || 'Provider'})`;
    } else {
      aiStatusDot.style.background = '#ffbe55';
      aiStatusLabel.textContent = 'Basic mode: no API key';
    }
  }

  async function loadData() {
    try {
      const ai = await CP.fetchJson('/api/ai');
      const forecast = ai.forecast || {};
      document.getElementById('forecastValue').textContent =
        forecast.next_kwh !== undefined && forecast.next_kwh !== null
          ? `${CP.formatNumber(forecast.next_kwh, 3)} kWh`
          : 'Insufficient';
      document.getElementById('forecastMeta').textContent =
        forecast.model_mae != null
          ? `Model MAE ${CP.formatNumber(forecast.model_mae, 4)} · baseline ${CP.formatNumber(forecast.baseline_mae, 4)}`
          : 'Not enough stored readings for model metrics.';

      const anomalies = ai.anomalies;
      const anomalyCount = Array.isArray(anomalies) ? anomalies.length : (anomalies?.count ?? 0);
      document.getElementById('anomalyValue').textContent = String(anomalyCount);
      document.getElementById('anomalyMeta').textContent = ai.anomaly_model?.status
        ? `Model status: ${ai.anomaly_model.status}`
        : 'Anomaly detection uses stored simulated readings.';

      const insights = await CP.fetchJson('/api/assistant/insights');
      const isFallback = Boolean(insights.fallback);
      document.getElementById('insightsProvider').textContent =
        isFallback ? 'Basic Mode' : CP.escapeHtml(insights.provider || 'Advisory');
      document.getElementById('insightsFallback').textContent =
        insights.summary || 'No advisory summary available.';

      // Check health endpoint for status line
      const health = await CP.fetchJson('/api/health');
      const assistantStat = health.services?.assistant || {};
      const configured = assistantStat.status === 'ok';
      updateStatusLine(configured, configured ? (insights.provider || 'AI Model') : null);

    } catch (error) {
      CP.toast(error.message, 'error');
      document.getElementById('insightsFallback').textContent = 'Advisory data unavailable.';
      updateStatusLine(false);
    }
  }

  // Quick prompt chips
  document.querySelectorAll('.quick-chip').forEach(button => {
    button.addEventListener('click', () => {
      input.value = button.textContent;
      input.focus();
    });
  });

  // Enter to send, Shift+Enter for new line
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      form.requestSubmit();
    }
  });

  // New Chat button
  newChatBtn.addEventListener('click', async () => {
    try {
      await CP.fetchJson('/api/assistant/clear', { method: 'POST' });
      stream.innerHTML = `
        <div class="chat-message assistant">
          <strong>CampusPulse Assistant</strong>
          <p>Conversation cleared. How can I help you today?</p>
        </div>
      `;
      CP.toast('Started a new conversation');
    } catch (err) {
      CP.toast('Failed to clear conversation: ' + err.message, 'error');
    }
  });

  // Form submit handler
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question) return;

    addMessage('user', question);
    input.value = '';
    sendBtn.disabled = true;
    addMessage('assistant', '', [], true); // typing indicator

    try {
      const data = await CP.fetchJson('/api/assistant/chat', {
        method: 'POST',
        body: JSON.stringify({ question })
      });
      removeTypingIndicator();

      const answer = data.answer || data.message || 'No answer available.';
      const tools = data.tools_used || [];
      addMessage('assistant', answer, tools);

      if (data.model) {
        updateStatusLine(!data.fallback, data.model);
      }
    } catch (error) {
      removeTypingIndicator();
      addMessage('assistant', 'Error: ' + error.message);
      CP.toast(error.message, 'error');
    } finally {
      sendBtn.disabled = false;
      input.focus();
    }
  });

  await loadData();
})();
