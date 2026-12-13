'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  let token = '';
  let history = [];
  let busy = false;
  let tools = [];
  let configLoaded = false;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  async function ensureToken() {
    if (token) return token;
    try {
      const response = await fetch('/api/state', { cache: 'no-store' });
      const state = await response.json();
      token = state.token || '';
    } catch (error) {
      token = '';
    }
    return token;
  }

  async function api(url, options = {}) {
    const method = options.method || 'GET';
    const headers = {};
    if (method !== 'GET') {
      headers['X-App-Token'] = await ensureToken();
      if (options.body !== undefined) headers['Content-Type'] = 'application/json';
    }
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), options.timeoutMs || 20000);
    try {
      const response = await fetch(url, {
        method,
        headers,
        body: options.body === undefined ? undefined : JSON.stringify(options.body),
        signal: controller.signal,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || `请求失败（${response.status}）`);
      return data;
    } catch (error) {
      if (error.name === 'AbortError') throw new Error('请求超时，请重试。');
      throw error;
    } finally {
      clearTimeout(timer);
    }
  }

  function setStatus(text, error) {
    const node = $('agentConfigStatus');
    if (!node) return;
    node.textContent = text || '';
    node.style.color = error ? '#a34b42' : '';
  }

  function updateBadges(data) {
    const cfg = data || {};
    const hasKey = !!cfg.has_key;
    if ($('agentConfigBadge')) {
      $('agentConfigBadge').textContent = hasKey ? '已配置' : '未配置';
      $('agentConfigBadge').classList.toggle('recording', !hasKey);
    }
    if ($('agentMcpBadge')) {
      const ready = !!cfg.mcp_ready;
      const count = tools.length;
      $('agentMcpBadge').textContent = ready
        ? `MCP 已连接${count ? ` · ${count} 个工具` : ''}`
        : 'MCP 未连接';
      $('agentMcpBadge').classList.toggle('recording', !ready);
    }
    if ($('agentMcpInfo')) {
      $('agentMcpInfo').textContent = cfg.mcp_url
        ? (cfg.mcp_ready ? `本机端点：${cfg.mcp_url}` : `端口未响应：${cfg.mcp_url}`)
        : '没有读到 MCP 端口，请重启软件。';
    }
  }

  function fillConfig(cfg) {
    if (!cfg) return;
    if ($('agentProvider')) $('agentProvider').value = cfg.provider || 'openai';
    if ($('agentBaseUrl')) $('agentBaseUrl').value = cfg.base_url || '';
    if ($('agentModel')) $('agentModel').value = cfg.model || '';
    if ($('agentTemperature')) $('agentTemperature').value = cfg.temperature ?? 0.2;
    if ($('agentMaxSteps')) $('agentMaxSteps').value = cfg.max_steps ?? 6;
    if ($('agentApiKey')) {
      $('agentApiKey').value = '';
      $('agentApiKey').placeholder = cfg.has_key ? '已保存，留空不修改' : 'sk-...';
    }
    updateBadges(cfg);
  }

  async function loadConfig() {
    try {
      const cfg = await api('/api/agent/config');
      fillConfig(cfg);
      configLoaded = true;
      return cfg;
    } catch (error) {
      setStatus('读取模型设置失败：' + error.message, true);
      return null;
    }
  }

  async function saveConfig() {
    const button = $('agentSaveConfig');
    if (!button) return;
    button.disabled = true;
    setStatus('正在保存…');
    try {
      const body = {
        provider: $('agentProvider').value,
        base_url: $('agentBaseUrl').value.trim(),
        model: $('agentModel').value.trim(),
        temperature: Number($('agentTemperature').value || 0.2),
        max_steps: Number($('agentMaxSteps').value || 6),
      };
      const key = $('agentApiKey').value.trim();
      if (key) body.api_key = key;
      const cfg = await api('/api/agent/config', { method: 'POST', body });
      fillConfig(cfg);
      configLoaded = true;
      setStatus('已保存。现在可以直接在左侧对话。');
    } catch (error) {
      setStatus('保存失败：' + error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function testModel() {
    const button = $('agentTestModel');
    if (!button) return;
    button.disabled = true;
    setStatus('正在请求模型…');
    try {
      const result = await api('/api/agent/test', { method: 'POST', body: {}, timeoutMs: 190000 });
      setStatus(`连接成功：${result.model || ''} 返回“${(result.reply || '').trim() || '空'}”`);
    } catch (error) {
      setStatus('连接失败：' + error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  function updateMcpBadge(data) {
    const ready = !!data.mcp_ready;
    if ($('agentMcpBadge')) {
      $('agentMcpBadge').textContent = ready
        ? `MCP 已连接${tools.length ? ` · ${tools.length} 个工具` : ''}`
        : 'MCP 未连接';
      $('agentMcpBadge').classList.toggle('recording', !ready);
    }
    if ($('agentMcpInfo')) {
      $('agentMcpInfo').textContent = data.mcp_url
        ? (ready ? `本机端点：${data.mcp_url}` : `端口未响应：${data.mcp_url}`)
        : '没有读到 MCP 端口，请重启软件。';
    }
  }

  function renderTools(data) {
    tools = Array.isArray(data && data.tools) ? data.tools : [];
    const list = $('agentToolList');
    if (!list) return;
    list.textContent = '';
    if (!tools.length) {
      list.appendChild(el('p', 'mini-note', 'MCP 没有返回工具。'));
      updateMcpBadge(data || {});
      return;
    }
    tools.forEach((tool) => {
      const item = el('div', 'agent-tool-item' + (tool.write ? ' write' : ''));
      const badge = el('span', 'badge', tool.write ? '写操作' : '只读');
      item.appendChild(badge);
      item.appendChild(el('code', '', tool.name || ''));
      if (tool.description) {
        const desc = String(tool.description).replace(/\s+/g, ' ').trim();
        item.appendChild(el('small', '', desc.length > 120 ? desc.slice(0, 120) + '…' : desc));
      }
      item.title = `${tool.name}\n${tool.description || ''}\n参数：${JSON.stringify(tool.input_schema || {})}`;
      list.appendChild(item);
    });
    updateMcpBadge(data || {});
  }

  async function loadTools() {
    try {
      const data = await api('/api/agent/tools');
      renderTools(data);
      if ($('agentMcpBadge')) {
        $('agentMcpBadge').textContent = data.mcp_ready ? `MCP 已连接 · ${tools.length} 个工具` : 'MCP 未连接';
        $('agentMcpBadge').classList.toggle('recording', !data.mcp_ready);
      }
    } catch (error) {
      tools = [];
      if ($('agentToolList')) {
        $('agentToolList').textContent = '';
        $('agentToolList').appendChild(el('p', 'mini-note', 'MCP 读取失败：' + error.message));
      }
      if ($('agentMcpBadge')) {
        $('agentMcpBadge').textContent = 'MCP 未连接';
        $('agentMcpBadge').classList.add('recording');
      }
      if ($('agentMcpInfo')) $('agentMcpInfo').textContent = 'MCP 读取失败：' + error.message;
    }
  }

  function clearEmpty() {
    const empty = $('agentMessages') && $('agentMessages').querySelector('.agent-empty');
    if (empty) empty.remove();
  }

  function addMessage(role, text, options = {}) {
    const box = $('agentMessages');
    if (!box) return null;
    clearEmpty();
    const message = el('div', 'agent-msg ' + role);
    message.appendChild(el('div', 'agent-msg-avatar', role === 'user' ? '你' : '✦'));
    const body = el('div', 'agent-msg-body');
    body.appendChild(el('div', 'agent-msg-role', role === 'user' ? 'YOU' : 'LUMADESK AGENT'));
    const bubble = el('div', 'agent-msg-bubble' + (options.error ? ' is-error' : '') + (options.pending ? ' is-pending' : ''), text);
    body.appendChild(bubble);
    message.appendChild(body);
    box.appendChild(message);
    box.scrollTop = box.scrollHeight;
    return message;
  }

  function renderTrace(steps) {
    const trace = $('agentTrace');
    if (!trace) return;
    trace.textContent = '';
    if (!Array.isArray(steps) || !steps.length) {
      trace.hidden = true;
      return;
    }
    const head = el('div', 'agent-trace-head');
    head.appendChild(el('span', '', `工具记录 · ${steps.length} 步`));
    head.appendChild(el('span', '', `${steps.filter((step) => step.ok).length} 成功`));
    trace.appendChild(head);
    steps.forEach((step) => {
      const item = el('div', 'agent-step ' + (step.ok ? 'ok' : 'bad'));
      const line = el('div', 'agent-step-line');
      line.appendChild(el('span', 'badge', step.ok ? '成功' : '失败'));
      line.appendChild(el('strong', '', step.tool || '工具'));
      if (step.duration_ms !== undefined) line.appendChild(el('span', 'mini-note', `${step.duration_ms} ms`));
      item.appendChild(line);
      const pre = el('pre', '', (step.arguments ? JSON.stringify(step.arguments, null, 2) + '\n\n' : '') + (step.preview || ''));
      item.appendChild(pre);
      trace.appendChild(item);
    });
    trace.hidden = false;
  }

  async function sendMessage(raw) {
    const text = String(raw || '').trim();
    if (!text || busy) return;
    busy = true;
    const button = $('agentSend');
    if (button) button.disabled = true;
    if ($('agentInput')) $('agentInput').value = '';
    renderTrace([]);
    addMessage('user', text);
    history.push({ role: 'user', content: text });
    if (history.length > 30) history = history.slice(-30);
    const pending = addMessage('assistant', '正在思考…', { pending: true });
    try {
      const data = await api('/api/agent/chat', {
        method: 'POST',
        timeoutMs: 200000,
        body: {
          messages: history.slice(-30),
          allow_actions: !!( $('agentAllowActions') && $('agentAllowActions').checked),
        },
      });
      if (pending) pending.remove();
      const reply = data.reply || '（没有返回内容）';
      addMessage('assistant', reply);
      history.push({ role: 'assistant', content: reply });
      renderTrace(data.steps || []);
    } catch (error) {
      if (pending) pending.remove();
      addMessage('assistant', '调用失败：' + error.message, { error: true });
      if (history.length && history[history.length - 1].role === 'user') history.pop();
      renderTrace([]);
    } finally {
      busy = false;
      if (button) button.disabled = false;
      if ($('agentInput')) $('agentInput').focus();
    }
  }

  function clearChat() {
    history = [];
    if ($('agentMessages')) {
      $('agentMessages').textContent = '';
      const empty = el('div', 'agent-empty');
      empty.appendChild(el('span', 'agent-empty-mark', '✦'));
      empty.appendChild(el('strong', '', '问点什么'));
      empty.appendChild(el('p', '', '例如“现在有什么任务在跑？”或贴一条视频链接让我加入下载队列。'));
      $('agentMessages').appendChild(empty);
    }
    renderTrace([]);
  }

  function bind() {
    if (!$('agentForm')) return;
    $('agentForm').addEventListener('submit', (event) => {
      event.preventDefault();
      sendMessage($('agentInput').value);
    });
    $('agentInput').addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        sendMessage($('agentInput').value);
      }
    });
    $('agentSaveConfig').addEventListener('click', saveConfig);
    $('agentTestModel').addEventListener('click', testModel);
    $('agentRefreshTools').addEventListener('click', loadTools);
    $('agentClear').addEventListener('click', clearChat);
    document.querySelectorAll('.agent-suggestion').forEach((button) => {
      button.addEventListener('click', () => {
        if (!$('agentInput')) return;
        $('agentInput').value = button.textContent.trim();
        $('agentInput').focus();
      });
    });
    const allow = $('agentAllowActions');
    if (allow) {
      try {
        allow.checked = localStorage.getItem('lumadesk-agent-actions') === '1';
      } catch (error) {}
      allow.addEventListener('change', () => {
        try {
          localStorage.setItem('lumadesk-agent-actions', allow.checked ? '1' : '0');
        } catch (error) {}
      });
    }
  }

  function init() {
    bind();
    loadConfig();
    loadTools();
  }

  window.agentOnShow = function () {
    if (!configLoaded) loadConfig();
    if (!tools.length) loadTools();
  };

  window.addEventListener('video-desk-state', (event) => {
    if (event && event.detail && event.detail.token) token = event.detail.token;
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
