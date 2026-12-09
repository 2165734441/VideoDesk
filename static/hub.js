/* 3.2.7 hub: local search, tags, watch lists, audio library and rules. */
(function () {
  'use strict';
  const $h = (id) => document.getElementById(id);
  const esc = (value) => String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
  let hubToken = '';
  let hubTag = '';
  let hubFeatureRows = [];
  let followUsers = [];
  let audioVoicesReady = false;
  let audioPolling = null;

  async function hubEnsureToken() {
    if (hubToken) return hubToken;
    if (typeof token !== 'undefined' && token) { hubToken = token; return hubToken; }
    const state = await fetch('/api/state').then((response) => response.json());
    hubToken = state.token || '';
    return hubToken;
  }

  function timeText(value) {
    if (!value) return '未运行';
    const date = new Date(Number(value) * 1000);
    return date.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
  }

  function showTab(name) {
    document.querySelectorAll('.hub-tab').forEach((button) => {
      button.classList.toggle('active', button.dataset.hubTab === name);
    });
    ['search', 'follow', 'audio', 'rules'].forEach((key) => {
      const panel = $h('hub-' + key);
      if (panel) panel.hidden = key !== name;
    });
    if (name === 'search') loadHubSearch();
    if (name === 'follow') { loadFollowPlans(); loadRules(true); loadFollowingCache(); }
    if (name === 'audio') loadAudio();
    if (name === 'rules') loadRules();
  }

  async function loadHubSearch() {
    try {
      const result = await api('/api/discovery/search');
      const overrides = {
        import: { title: '采集与发现', page: 'download', selector: '#page-collect', hint: '链接、平台、直播、网页录制、搜索和追更，都在这一页。' },
        followup: { title: '追更与关注', page: 'follow', selector: '#hub-follow', hint: '给关键词或主页设定周期，自动只处理新增视频；也能读取抖音关注。' },
        live: { title: '直播采集', page: 'live', selector: '#page-live', hint: '查看关注主播、电脑或手机录制直播，并切回放片段。' },
        tags: { page: 'search', selector: '#hub-tags' }
      };
      hubFeatureRows = (result.features || []).filter((item) => item.id !== 'translate').map((item) => ({ ...item, ...(overrides[item.id] || {}) }));
      if (!hubFeatureRows.some((item) => item.id === 'search')) {
        hubFeatureRows.unshift({ id: 'search', title: '搜索与标签', group: '采集', page: 'search', selector: '#hubQuery', hint: '搜功能、台词和画面文字，并给常用功能贴标签。' });
      }
      renderTagCloud(result.tags || []);
      renderFeatures();
      renderMaterials([]);
      $h('hubFeatureCount').textContent = hubFeatureRows.length + ' 个功能';
      $h('hubMaterialCount').textContent = '';
    } catch (error) {
      $h('hubFeatures').innerHTML = '<p class="hub-empty">功能区读取失败：' + esc(error.message) + '</p>';
    }
  }

  function renderTagCloud(tags) {
    const values = Array.from(new Set(tags || [])).sort((a, b) => a.localeCompare(b, 'zh-CN'));
    $h('hubTagCloud').innerHTML = values.length
      ? values.map((tag) => '<button class="hub-tag ' + (tag === hubTag ? 'is-active' : '') + '" data-hub-tag-value="' + esc(tag) + '">#' + esc(tag) + '</button>').join('')
      : '<span class="mini-note">还没有标签。在下面给功能贴一个。</span>';
    const audioCloud = $h('audioTagCloud');
    if (audioCloud) {
      // The audio tab has its own tag cloud; keep it untouched here.
    }
  }

  function renderFeatures(rows) {
    const values = rows || hubFeatureRows;
    const filtered = hubTag ? values.filter((item) => (item.tags || []).some((tag) => tag === hubTag)) : values;
    if (!filtered.length) {
      $h('hubFeatures').innerHTML = '<p class="hub-empty">没有匹配的功能' + (hubTag ? '；试试清空标签 #' + esc(hubTag) : '') + '。</p>';
      $h('hubFeatureCount').textContent = '0 个';
      return;
    }
    $h('hubFeatureCount').textContent = filtered.length + ' 个';
    $h('hubFeatures').innerHTML = filtered.map((item) => `
      <article class="hub-feature ${item.tags && item.tags.length ? 'is-tagged' : ''}" data-feature-id="${esc(item.id)}" tabindex="0">
        <div class="hub-feature-head"><strong>${esc(item.title)}</strong><small>${esc(item.group || '')}</small></div>
        <p>${esc(item.hint || '')}</p>
        ${(item.tags && item.tags.length) ? '<div class="hub-feature-tags">' + item.tags.map((tag) => '<span class="hub-mini-tag">#' + esc(tag) + '</span>').join('') + '</div>' : ''}
        <div class="hub-feature-tools"><button class="text-btn hub-go" data-feature-go="${esc(item.id)}">打开 →</button><button class="text-btn" data-feature-tag="${esc(item.id)}">贴标签</button></div>
      </article>`).join('');
  }

  async function runHubSearch() {
    const query = ($h('hubQuery').value || '').trim();
    if (!query) { loadHubSearch(); return; }
    $h('hubFeatures').innerHTML = '<p class="hub-empty">正在搜索功能和素材…</p>';
    $h('hubMaterials').innerHTML = '<p class="hub-empty">正在搜索台词与画面文字…</p>';
    try {
      const result = await api('/api/discovery/search?q=' + encodeURIComponent(query) + '&limit=60');
      hubFeatureRows = result.features || [];
      renderTagCloud(result.tags || []);
      renderFeatures();
      renderMaterials(result.materials || [], query);
      $h('hubMaterialCount').textContent = (result.materials || []).length + ' 条命中';
    } catch (error) {
      $h('hubFeatures').innerHTML = '<p class="hub-empty">搜索失败：' + esc(error.message) + '</p>';
      $h('hubMaterials').innerHTML = '';
      toast('搜索失败：' + error.message, true);
    }
  }

  function renderMaterials(rows, query) {
    if (!rows || !rows.length) {
      $h('hubMaterials').innerHTML = '<p class="hub-empty">' + (query ? '没有找到相关素材。可以换一个说法，或先到已有素材重建索引。' : '输入关键词后显示台词、画面文字和素材任务。') + '</p>';
      return;
    }
    $h('hubMaterials').innerHTML = rows.map((item, index) => {
      const title = item.type === 'job' ? (item.title || '未命名素材') : (item.title || item.job_id || '素材');
      const snippet = item.type === 'job' ? (item.snippet || '') : (item.text || '');
      const meta = [];
      if (item.type === 'segment') {
        meta.push('台词/画面文字');
        if (item.start != null) meta.push(fmtTime(item.start));
        if (item.kind) meta.push(item.kind === 'ocr' ? '画面文字' : '台词');
      } else {
        meta.push(item.kind || '任务');
        meta.push(item.status || '');
      }
      return `<article class="hub-material">
        <div class="hub-material-head"><strong>${esc(title)}</strong><span class="badge">${item.type === 'job' ? '任务' : '命中'}</span></div>
        <p>${esc(snippet || '(无文字)')}</p>
        <div class="hub-material-meta">${meta.filter(Boolean).map((value) => '<span>' + esc(value) + '</span>').join('')}<button data-material-open="${index}">回到已有素材 ↗</button></div>
      </article>`;
    }).join('');
    $h('hubMaterials').querySelectorAll('[data-material-open]').forEach((button) => {
      button.addEventListener('click', () => {
        const item = rows[Number(button.dataset.materialOpen)];
        openMaterial(item, query);
      });
    });
  }

  function fmtTime(value) {
    const seconds = Math.max(0, Number(value) || 0);
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    return (h ? h + ':' : '') + String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
  }

  function openMaterial(item, query) {
    if (!item) return;
    goto('library');
    if (item.type === 'segment') {
      setTimeout(() => {
        const input = $h('libraryQuery');
        if (input) {
          input.value = item.match_term || query || '';
          if (typeof searchLibrary === 'function') searchLibrary();
        }
      }, 80);
      return;
    }
    setTimeout(() => {
      const card = document.getElementById('job-' + item.job_id);
      if (card) {
        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        card.style.outline = '2px solid var(--accent)';
        setTimeout(() => { card.style.outline = ''; }, 2500);
      }
    }, 120);
  }

  function openFeatureById(featureId) {
    let item = hubFeatureRows.find((row) => row.id === featureId);
    if (!item) {
      item = {
        id: 'hub-search', title: '搜索与标签', page: 'hub', selector: '#hubQuery', href: ''
      };
    }
    if (item.href) { location.href = item.href; return; }
    goto(item.page || 'hub');
    setTimeout(() => {
      if ((item.page || '') === 'hub') {
        if (item.id === 'followup') showTab('follow');
        else if (item.id === 'audio') showTab('audio');
        else if (item.id === 'pipeline') showTab('rules');
        else if (item.id === 'tags') showTab('search');
      }
      const target = item.selector ? document.querySelector(item.selector) : null;
      if (target) {
        target.scrollIntoView({ behavior: 'smooth', block: 'center' });
        if (typeof target.focus === 'function') target.focus({ preventScroll: true });
      }
    }, 90);
  }

  async function promptFeatureTags(featureId) {
    const item = hubFeatureRows.find((row) => row.id === featureId) || {};
    const before = (item.tags || []).join(', ');
    const value = window.prompt('给「' + (item.title || featureId) + '」贴标签（逗号或空格分隔，留空清除）：', before);
    if (value === null) return;
    const tags = value.split(/[,，、\s]+/).map((tag) => tag.replace(/^#/, '').trim()).filter(Boolean);
    try {
      await api('/api/discovery/tags', { method: 'POST', body: { feature_id: featureId, tags } });
      toast('标签已保存');
      await loadHubSearch();
    } catch (error) { toast(error.message, true); }
  }

  async function saveAllTags() {
    const rows = Array.from(document.querySelectorAll('[data-tag-editor-id]'));
    try {
      for (const input of rows) {
        const tags = (input.value || '').split(/[,，、\s]+/).map((tag) => tag.replace(/^#/, '').trim()).filter(Boolean);
        await api('/api/discovery/tags', { method: 'POST', body: { feature_id: input.dataset.tagEditorId, tags } });
      }
      toast('全部功能标签已保存');
      await loadHubSearch();
    } catch (error) { toast(error.message, true); }
  }

  function renderTagEditor() {
    $h('hubTagEditor').innerHTML = hubFeatureRows.map((item) => `
      <label class="hub-tag-row"><span>${esc(item.title)}</span><input data-tag-editor-id="${esc(item.id)}" value="${esc((item.tags || []).join(' '))}" placeholder="例如：常用 口播"></label>
    `).join('');
  }

  async function loadFollowPlans() {
    try {
      const data = await api('/api/followup/plans');
      const enabled = !!data.enabled;
      $h('followRuleNotice').innerHTML = enabled
        ? '自动追更已启用。每个计划到点后会自己读取一次，只处理新增视频。'
        : '自动追更总开关目前关闭。计划不会自己跑；点每个计划上的“立即运行”仍可手动执行。到“流水线规则”里开启。';
      renderPlans(data.plans || []);
    } catch (error) {
      $h('followPlans').innerHTML = '<p class="hub-empty">追更计划读取失败：' + esc(error.message) + '</p>';
    }
  }

  function renderPlans(plans) {
    if (!plans.length) {
      $h('followPlans').innerHTML = '<p class="hub-empty">还没有追更计划。填写上方表单，第一次运行会记录当前清单。</p>';
      return;
    }
    const labels = { keyword: '关键词', creator: '博主主页', fav: '收藏夹' };
    $h('followPlans').innerHTML = plans.map((plan) => `
      <article class="hub-plan">
        <div class="hub-plan-head"><strong>${esc(plan.name || plan.target)}</strong><span class="badge">${plan.enabled ? '已启用' : '已暂停'}</span></div>
        <p>${esc(labels[plan.source] || plan.source)} · ${esc(plan.platform)} · 每 ${esc(plan.interval)} 分钟 · 最多 ${esc(plan.limit)} 条 · ${plan.mode === 'package' ? 'AI 资料包' : '只下载视频'}</p>
        <p>${plan.running ? '正在运行任务 ' + esc(plan.running) : '上次：' + esc(plan.last_result || '未运行')} · ${timeText(plan.last_run)}</p>
        <div class="hub-plan-actions">
          <button data-plan-run="${esc(plan.id)}" class="subtle">立即运行</button>
          <button data-plan-edit="${esc(plan.id)}" class="text-btn">编辑</button>
          <button data-plan-toggle="${esc(plan.id)}" class="text-btn">${plan.enabled ? '暂停' : '启用'}</button>
          <button data-plan-delete="${esc(plan.id)}" class="text-btn danger">删除</button>
        </div>
      </article>`).join('');
  }

  function fillFollowForm(plan) {
    $h('followId').value = plan.id || '';
    $h('followSource').value = plan.source || 'keyword';
    $h('followPlatform').value = plan.platform || 'dy';
    $h('followName').value = plan.name || '';
    $h('followInterval').value = plan.interval || 60;
    $h('followTarget').value = plan.target || '';
    $h('followLimit').value = plan.limit || 20;
    $h('followPages').value = plan.pages || 1;
    $h('followFolder').value = plan.folder || '';
    $h('followMode').value = plan.mode || 'package';
    $h('followOutput').value = plan.output || '';
    $h('followKeepVideo').checked = plan.keep_video !== false;
    $h('followEnabled').checked = plan.enabled !== false;
    $h('followTarget').focus();
    $h('followForm').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function resetFollowForm() {
    $h('followId').value = '';
    $h('followForm').reset();
    $h('followSource').value = 'keyword';
    $h('followPlatform').value = 'dy';
    $h('followInterval').value = 60;
    $h('followLimit').value = 20;
    $h('followPages').value = 1;
    $h('followMode').value = 'package';
    $h('followKeepVideo').checked = true;
    $h('followEnabled').checked = true;
    $h('followTarget').focus();
  }

  async function saveFollowPlan(event) {
    event.preventDefault();
    const body = {
      id: $h('followId').value || undefined,
      source: $h('followSource').value,
      platform: $h('followPlatform').value,
      name: $h('followName').value,
      interval: Number($h('followInterval').value || 60),
      target: $h('followTarget').value,
      limit: Number($h('followLimit').value || 20),
      pages: Number($h('followPages').value || 1),
      folder: $h('followFolder').value,
      mode: $h('followMode').value,
      output: $h('followOutput').value,
      keep_video: $h('followKeepVideo').checked,
      enabled: $h('followEnabled').checked,
    };
    try {
      await api('/api/followup/plans', { method: 'POST', body });
      toast('追更计划已保存');
      resetFollowForm();
      await loadFollowPlans();
    } catch (error) { toast(error.message, true); }
  }

  async function planAction(action, id) {
    try {
      if (action === 'run') {
        const data = await api('/api/followup/run', { method: 'POST', body: { id } });
        toast('已开始追更：' + (data.title || '任务已建立'));
        await refresh(); await loadFollowPlans();
      } else if (action === 'delete') {
        if (!window.confirm('删除这个追更计划？已建立的素材不会删除。')) return;
        await api('/api/followup/delete', { method: 'POST', body: { id } });
        toast('追更计划已删除');
        await loadFollowPlans();
      } else if (action === 'toggle') {
        const plan = (await api('/api/followup/plans')).plans.find((item) => item.id === id);
        if (plan) {
          await api('/api/followup/plans', { method: 'POST', body: { ...plan, enabled: !plan.enabled } });
          await loadFollowPlans();
        }
      }
    } catch (error) { toast(error.message, true); }
  }

  async function loadFollowingCache() {
    if (followUsers.length) return;
    try {
      const data = await api('/api/following/cache');
      if (!(data.users || []).length) return;
      followUsers = data.users;
      $h('followingStatus').textContent = '上次读取：' + timeText(data.updated) + ' · ' + followUsers.length + ' 位';
      $h('followingExport').disabled = false;
      renderFollowing();
    } catch (error) { /* cache is optional */ }
  }

  async function loadFollowing() {
    $h('followingStatus').textContent = '正在读取，平台可能需要登录或验证…';
    $h('followingLoad').disabled = true;
    try {
      const data = await api('/api/live/following', { method: 'POST', timeoutMs: 180000 });
      followUsers = data.users || [];
      $h('followingStatus').textContent = data.message || ('已读取 ' + followUsers.length + ' 位关注');
      $h('followingExport').disabled = !followUsers.length;
      renderFollowing();
    } catch (error) {
      $h('followingStatus').textContent = '读取失败';
      $h('followingList').innerHTML = '<p class="following-empty">' + esc(error.message) + '<br>请先在专用浏览器登录抖音，打开自己的关注页，再重试。</p>';
    } finally {
      $h('followingLoad').disabled = false;
    }
  }

  function renderFollowing() {
    if (!followUsers.length) {
      $h('followingList').innerHTML = '<p class="following-empty">没有读到关注用户。请在登录浏览器里打开抖音关注列表后重试。</p>';
      return;
    }
    $h('followingList').innerHTML = followUsers.map((user, index) => {
      const name = user.nickname || user.name || user.title || ('关注用户 ' + (index + 1));
      const url = user.url || (user.sec_uid ? 'https://www.douyin.com/user/' + user.sec_uid : '');
      const avatar = user.avatar || user.avatar_url || '';
      return `<div class="following-row"><span class="following-avatar">${avatar ? '<img src="' + esc(avatar) + '" alt="" loading="lazy">' : esc(String(name).slice(0, 1))}</span><span class="following-name"><strong>${esc(name)}</strong><small>${esc(user.unique_id || user.sec_uid || '')}</small></span><span class="following-actions">${url ? '<button data-follow-open="' + esc(url) + '" class="subtle">打开主页</button>' : ''}<button data-follow-watch="${index}" class="text-btn">加入追更</button><button data-follow-copy="${esc(url)}" class="text-btn">复制链接</button></span></div>`;
    }).join('');
  }

  async function addFollowingToWatch(index) {
    const user = followUsers[index];
    if (!user) return;
    const url = user.url || (user.sec_uid ? 'https://www.douyin.com/user/' + user.sec_uid : '');
    if (!url) { toast('这个用户没有可打开的主页地址', true); return; }
    fillFollowForm({
      source: 'creator', platform: 'dy', target: url,
      name: user.nickname || user.name || '关注博主',
      interval: 60, limit: 20, mode: 'package', enabled: true, keep_video: true,
    });
    toast('已填入追更表单，确认间隔后保存');
  }

  function exportFollowing() {
    if (!followUsers.length) return;
    const lines = ['昵称,主页,sec_uid,unique_id'];
    followUsers.forEach((user) => {
      const cells = [user.nickname || user.name || '', user.url || (user.sec_uid ? 'https://www.douyin.com/user/' + user.sec_uid : ''), user.sec_uid || '', user.unique_id || ''];
      lines.push(cells.map((cell) => '"' + String(cell).replace(/"/g, '""') + '"').join(','));
    });
    const blob = new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = '抖音关注名单_' + new Date().toISOString().slice(0, 10) + '.csv';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 500);
    toast('关注名单已导出 CSV');
  }

  async function loadRules(silent) {
    try {
      const rules = await api('/api/pipeline/rules');
      $h('ruleEnabled').checked = !!rules.enabled;
      $h('ruleCollectAi').checked = !!rules.after_collect_ai;
      $h('ruleFrames').checked = !!rules.after_collect_frames;
      $h('ruleKeepVideo').checked = !!rules.followup_keep_video;
      $h('ruleAutoIndex').checked = !!rules.auto_index;
      $h('ruleFollowMinutes').value = rules.followup_default_minutes || 60;
      $h('ruleAudioEngine').value = rules.audio_engine || 'sapi';
      $h('ruleBadge').textContent = rules.enabled ? '自动运行已开启' : '默认关闭';
      $h('ruleBadge').classList.toggle('recording', !!rules.enabled);
      if (!silent) $h('ruleStatus').textContent = '已读取本机规则。';
    } catch (error) { $h('ruleStatus').textContent = '读取失败：' + error.message; }
  }

  async function saveRules() {
    try {
      await api('/api/pipeline/rules', { method: 'POST', body: {
        enabled: $h('ruleEnabled').checked,
        after_collect_ai: $h('ruleCollectAi').checked,
        after_collect_frames: $h('ruleFrames').checked,
        followup_default_minutes: Number($h('ruleFollowMinutes').value || 60),
        followup_keep_video: $h('ruleKeepVideo').checked,
        audio_engine: $h('ruleAudioEngine').value,
        auto_index: $h('ruleAutoIndex').checked,
      }});
      $h('ruleStatus').textContent = '规则已保存。';
      toast('流水线规则已保存');
      await loadRules(true);
      await loadFollowPlans();
    } catch (error) { toast(error.message, true); }
  }

  async function loadAudio() {
    await hubEnsureToken();
    if (!audioVoicesReady) await loadAudioVoices();
    try {
      const rules = await api('/api/pipeline/rules');
      const selected = $h('audioVoice').selectedOptions[0];
      if (rules.audio_engine === 'sapi') $h('audioEngine').value = 'sapi';
      else if (rules.audio_engine === 'sherpa' && selected && selected.textContent.includes('本地模型')) $h('audioEngine').value = 'sherpa';
    } catch (error) { /* the rules endpoint is optional here */ }
    await loadAudioLibrary();
  }

  async function loadAudioVoices() {
    try {
      const data = await api('/api/audio/voices');
      const voices = data.voices || [];
      $h('audioVoice').innerHTML = voices.length ? voices.map((voice) => '<option value="' + esc(voice.id) + '">' + esc(voice.name) + (voice.engine === 'sapi' ? ' · 系统' : ' · 本地模型') + '</option>').join('') : '<option value="">未找到中文音色</option>';
      audioVoicesReady = true;
      if (!voices.length) {
        $h('audioBatchStatus').textContent = '没有可用中文音色：请安装本地中文配音组件，或使用带中文语音的 Windows。';
      }
    } catch (error) {
      $h('audioBatchStatus').textContent = '读取音色失败：' + error.message;
    }
  }

  async function loadAudioLibrary() {
    const query = ($h('audioSearch').value || '').trim();
    const tag = ($h('audioTagCloud').dataset.tag || '');
    try {
      const data = await api('/api/audio/library?q=' + encodeURIComponent(query) + '&tag=' + encodeURIComponent(tag));
      renderAudioTags(data.tags || []);
      renderAudioRows(data.items || []);
    } catch (error) {
      $h('audioLibrary').innerHTML = '<p class="hub-empty">音频库读取失败：' + esc(error.message) + '</p>';
    }
  }

  function renderAudioTags(tags) {
    const active = $h('audioTagCloud').dataset.tag || '';
    $h('audioTagCloud').innerHTML = tags.length ? tags.map((tag) => '<button class="hub-tag ' + (tag === active ? 'is-active' : '') + '" data-audio-tag="' + esc(tag) + '">#' + esc(tag) + '</button>').join('') : '';
  }

  function renderAudioRows(rows) {
    if (!rows.length) {
      $h('audioLibrary').innerHTML = '<p class="hub-empty">还没有音频。先在上方生成一条。</p>';
      return;
    }
    $h('audioLibrary').innerHTML = rows.map((row, index) => `
      <article class="audio-row">
        <div class="audio-row-head"><strong>${esc(row.name || row.file)}</strong><small>${esc(row.engine === 'sapi' ? '系统语音' : '本地模型')} · ${Number(row.duration || 0).toFixed(1)} 秒</small></div>
        <audio controls preload="metadata" src="/api/audio/media/${encodeURIComponent(row.id)}?token=${encodeURIComponent(hubToken)}"></audio>
        <p>${esc(row.text || '')}</p>
        <div class="audio-row-meta"><span>${esc(row.voice || '')}</span><span>${timeText(row.created)}</span>${(row.tags || []).map((tag) => '<span>#' + esc(tag) + '</span>').join('')}<button data-audio-rename="${index}">改名</button><button data-audio-tags="${index}">改标签</button><button data-audio-delete="${esc(row.id)}">删除</button></div>
      </article>`).join('');
    $h('audioLibrary').querySelectorAll('[data-audio-rename]').forEach((button) => {
      button.addEventListener('click', async () => {
        const row = rows[Number(button.dataset.audioRename)];
        const value = window.prompt('新的音频名称（不用带 .wav）：', row.name || row.file || '');
        if (value === null) return;
        const name = value.trim();
        if (!name) { toast('名称不能为空', true); return; }
        try { await api('/api/audio/update', { method: 'POST', body: { id: row.id, name } }); toast('已改名'); await loadAudioLibrary(); }
        catch (error) { toast(error.message, true); }
      });
    });
    $h('audioLibrary').querySelectorAll('[data-audio-tags]').forEach((button) => {
      button.addEventListener('click', async () => {
        const row = rows[Number(button.dataset.audioTags)];
        const value = window.prompt('标签（逗号或空格分隔，留空清除）：', (row.tags || []).join(', '));
        if (value === null) return;
        const tags = value.split(/[,，、\s]+/).map((tag) => tag.replace(/^#/, '').trim()).filter(Boolean);
        try { await api('/api/audio/update', { method: 'POST', body: { id: row.id, tags } }); toast('标签已保存'); await loadAudioLibrary(); }
        catch (error) { toast(error.message, true); }
      });
    });
    $h('audioLibrary').querySelectorAll('[data-audio-delete]').forEach((button) => {
      button.addEventListener('click', async () => {
        if (!window.confirm('删除这条音频？文件会从音频库移除，无法恢复。')) return;
        try { await api('/api/audio/delete', { method: 'POST', body: { id: button.dataset.audioDelete } }); toast('已删除'); await loadAudioLibrary(); }
        catch (error) { toast(error.message, true); }
      });
    });
  }

  async function batchAudio() {
    const texts = ($h('audioText').value || '').split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    if (!texts.length) { toast('请先输入要配音的文字，一行一条', true); return; }
    if (!$h('audioVoice').value) { toast('没有可用音色', true); return; }
    $h('audioBatch').disabled = true;
    $h('audioBatchStatus').textContent = '正在提交 ' + texts.length + ' 条配音…';
    try {
      const data = await api('/api/audio/batch', { method: 'POST', timeoutMs: 30000, body: {
        texts, voice: $h('audioVoice').value, engine: $h('audioEngine').value,
        speed: Number($h('audioSpeed').value || 1), prefix: $h('audioPrefix').value,
        tags: ($h('audioTags').value || '').split(/[,，、\s]+/).filter(Boolean),
      }});
      toast('配音任务已建立：' + (data.title || data.id));
      $h('audioBatchStatus').textContent = '任务已建立，正在后台生成；生成好后会自动出现在音频库。';
      await refresh();
      pollAudioJob(data.id);
    } catch (error) {
      $h('audioBatchStatus').textContent = '提交失败：' + error.message;
      toast(error.message, true);
      $h('audioBatch').disabled = false;
    }
  }

  function pollAudioJob(jid) {
    if (audioPolling) clearInterval(audioPolling);
    audioPolling = setInterval(async () => {
      try {
        const job = await api('/api/jobs/' + encodeURIComponent(jid) + '/status');
        $h('audioBatchStatus').textContent = (job.message || '处理中') + (job.progress ? ' · ' + job.progress + '%' : '');
        if (['done', 'error', 'interrupted', 'cancelled'].includes(job.status)) {
          clearInterval(audioPolling); audioPolling = null;
          $h('audioBatch').disabled = false;
          await refresh(); await loadAudioLibrary();
          if (job.status === 'done') { toast(job.message || '批量配音完成'); $h('audioBatchStatus').textContent = job.message || '批量配音完成'; }
          else { toast('配音失败：' + (job.message || job.status), true); $h('audioBatchStatus').textContent = '配音失败：' + (job.message || job.status); }
        }
      } catch (error) { /* one poll failure should not stop the next one */ }
    }, 1200);
  }

  function bind() {
    document.querySelectorAll('.hub-tab').forEach((button) => {
      button.addEventListener('click', () => showTab(button.dataset.hubTab));
    });
    $h('hubQuery').addEventListener('keydown', (event) => { if (event.key === 'Enter') runHubSearch(); });
    $h('hubSearchBtn').addEventListener('click', runHubSearch);
    $h('hubSearchClear').addEventListener('click', () => { $h('hubQuery').value = ''; hubTag = ''; loadHubSearch(); });
    $h('hubTagCloud').addEventListener('click', (event) => {
      const button = event.target.closest('[data-hub-tag-value]');
      if (!button) return;
      hubTag = hubTag === button.dataset.hubTagValue ? '' : button.dataset.hubTagValue;
      renderTagCloud(Array.from(new Set(hubFeatureRows.flatMap((item) => item.tags || []))));
      renderFeatures();
    });
    $h('hubFeatures').addEventListener('click', (event) => {
      const tagButton = event.target.closest('[data-feature-tag]');
      if (tagButton) { event.stopPropagation(); promptFeatureTags(tagButton.dataset.featureTag); return; }
      const go = event.target.closest('[data-feature-go]');
      if (go) { event.stopPropagation(); openFeatureById(go.dataset.featureGo); return; }
      const card = event.target.closest('[data-feature-id]');
      if (card) openFeatureById(card.dataset.featureId);
    });
    $h('hubFeatures').addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        const card = event.target.closest('[data-feature-id]');
        if (card) openFeatureById(card.dataset.featureId);
      }
    });
    $h('hubTagSaveAll').addEventListener('click', saveAllTags);
    $h('hubTagReset').addEventListener('click', async () => {
      if (!window.confirm('清空所有功能标签？')) return;
      try {
        for (const item of hubFeatureRows) await api('/api/discovery/tags', { method: 'POST', body: { feature_id: item.id, tags: [] } });
        toast('已清空全部标签'); await loadHubSearch();
      } catch (error) { toast(error.message, true); }
    });
    $h('followForm').addEventListener('submit', saveFollowPlan);
    $h('followCancel').addEventListener('click', resetFollowForm);
    $h('followSource').addEventListener('change', () => {
      const source = $h('followSource').value;
      $h('followFolder').closest('.field').style.display = source === 'fav' ? '' : 'none';
      $h('followTarget').placeholder = source === 'keyword' ? '关键词，例如：咖啡教程' : source === 'creator' ? '博主主页 / 作品页地址' : '收藏夹地址';
    });
    $h('followPlans').addEventListener('click', (event) => {
      const run = event.target.closest('[data-plan-run]');
      if (run) { planAction('run', run.dataset.planRun); return; }
      const edit = event.target.closest('[data-plan-edit]');
      if (edit) {
        api('/api/followup/plans').then((data) => {
          const plan = data.plans.find((item) => item.id === edit.dataset.planEdit);
          if (plan) fillFollowForm(plan);
        });
        return;
      }
      const toggle = event.target.closest('[data-plan-toggle]');
      if (toggle) { planAction('toggle', toggle.dataset.planToggle); return; }
      const del = event.target.closest('[data-plan-delete]');
      if (del) planAction('delete', del.dataset.planDelete);
    });
    $h('followingLoad').addEventListener('click', loadFollowing);
    $h('followingExport').addEventListener('click', exportFollowing);
    $h('followingList').addEventListener('click', (event) => {
      const open = event.target.closest('[data-follow-open]');
      if (open) {
        api('/api/browser/open', { method: 'POST', body: { url: open.dataset.followOpen }, timeoutMs: 60000 })
          .then(() => toast('已在专用浏览器打开主页，可直接在页面里关注或取关'))
          .catch((error) => toast(error.message, true));
        return;
      }
      const watch = event.target.closest('[data-follow-watch]');
      if (watch) { addFollowingToWatch(Number(watch.dataset.followWatch)); return; }
      const copy = event.target.closest('[data-follow-copy]');
      if (copy) {
        navigator.clipboard.writeText(copy.dataset.followCopy || '').then(() => toast('链接已复制')).catch(() => toast('复制失败，请手动选择链接', true));
      }
    });
    $h('audioBatch').addEventListener('click', batchAudio);
    $h('audioOpenFolder').addEventListener('click', () => api('/api/audio/open-folder', { method: 'POST' }).catch((error) => toast(error.message, true)));
    $h('audioRefresh').addEventListener('click', loadAudioLibrary);
    $h('audioSearchBtn').addEventListener('click', loadAudioLibrary);
    $h('audioSearch').addEventListener('keydown', (event) => { if (event.key === 'Enter') loadAudioLibrary(); });
    $h('audioTagCloud').addEventListener('click', (event) => {
      const button = event.target.closest('[data-audio-tag]');
      if (!button) return;
      $h('audioTagCloud').dataset.tag = $h('audioTagCloud').dataset.tag === button.dataset.audioTag ? '' : button.dataset.audioTag;
      loadAudioLibrary();
    });
    $h('audioVoice').addEventListener('change', () => {
      const selected = $h('audioVoice').selectedOptions[0];
      if (selected && selected.textContent.includes('系统')) $h('audioEngine').value = 'sapi';
      else if (selected) $h('audioEngine').value = 'sherpa';
    });
    $h('ruleSave').addEventListener('click', saveRules);
    $h('ruleReload').addEventListener('click', () => loadRules());
    $h('ruleMemory').addEventListener('click', () => { if (typeof openMemory === 'function') openMemory(); else if ($h('memoryOpen')) $h('memoryOpen').click(); });
    $h('globalSearchBtn').addEventListener('click', runGlobalSearch);
    $h('globalSearch').addEventListener('keydown', (event) => { if (event.key === 'Enter') runGlobalSearch(); });
    document.querySelectorAll('[data-goto-hub-rules]').forEach((button) => button.addEventListener('click', () => {
      goto('hub');
      showTab('rules');
    }));
    $h('followSource').dispatchEvent(new Event('change'));
  }

  function runGlobalSearch() {
    const value = ($h('globalSearch').value || '').trim();
    goto('search');
    if (typeof window.hubShowSearch === 'function') window.hubShowSearch();
    if (!value) return;
    $h('hubQuery').value = value;
    setTimeout(runHubSearch, 60);
  }

  window.hubShowSearch = function () { showTab('search'); };
  window.hubShowFollow = function () { showTab('follow'); };
  window.hubOnShow = function () {
    showTab('audio');
    loadRules(true);
  };
  window.runGlobalSearch = runGlobalSearch;

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => { bind(); loadHubSearch(); });
  else { bind(); loadHubSearch(); }
})();

