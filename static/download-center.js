(function () {
  "use strict";

  var T = function (zh, en) {
    // 直接以页面实际语言为准。切回中文时全局翻译层的 current 可能还没同步，
    // 旧实现会让 build() 仍取英文，随后又被词表逐词翻成“半英半中”。
    try {
      var lang = (document.documentElement.lang || "").toLowerCase();
      return lang.indexOf("en") === 0 ? en : zh;
    } catch (e) { return zh; }
  };
  var $ = function (id) { return document.getElementById(id); };
  var root = $("downloadCenter");
  if (!root) return;

  var DEFAULT_SETTINGS = {
    video: true, audio: false, mute: false, danmaku: false, comments: false, cover: false,
    subtitles: "off", audio_format: "m4a", comments_limit: 100, connections: 8, login: true,
    max_height: 0, codec: ""
  };
  var state = {
    results: [], selection: new Map(), collapsed: new Set(), urlsText: "",
    jobs: [], settings: loadSettings(), diskFree: 0, resolving: false, starting: false,
    lastBatch: "", statusError: false, batchSig: ""
  };

  function loadSettings() {
    var saved = {};
    try { saved = JSON.parse(localStorage.getItem("vd_dc_defaults") || "{}") || {}; } catch (e) { saved = {}; }
    var out = {};
    Object.keys(DEFAULT_SETTINGS).forEach(function (key) { out[key] = DEFAULT_SETTINGS[key]; });
    Object.keys(DEFAULT_SETTINGS).forEach(function (key) { if (saved[key] !== undefined) out[key] = saved[key]; });
    return out;
  }

  function saveSettings(values) {
    try { localStorage.setItem("vd_dc_defaults", JSON.stringify(values)); } catch (e) {}
  }

  function plural(n, zh, enOne, enMany) {
    return n + " " + T(zh, n === 1 ? enOne : enMany);
  }
  function esc(value) {
    return String(value == null ? "" : value).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function httpsUrl(value) {
    var text = String(value || "");
    return text.replace(/^http:\/\//i, "https://");
  }

  function fmtBytes(value) {
    var bytes = Number(value || 0);
    if (!isFinite(bytes) || bytes <= 0) return "0 B";
    var units = ["B", "KB", "MB", "GB", "TB"];
    var index = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
    var number = bytes / Math.pow(1024, index);
    return (number >= 100 || index === 0 ? number.toFixed(0) : number.toFixed(1)) + " " + units[index];
  }

  function fmtDuration(value) {
    var seconds = Math.max(0, Math.round(Number(value || 0)));
    var h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60), s = seconds % 60;
    return h ? (h + ":" + String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0"))
      : (m + ":" + String(s).padStart(2, "0"));
  }

  function statusLabel(status) {
    var labels = {
      queued: T("排队中", "Queued"), running: T("下载中", "Downloading"), done: T("已完成", "Done"),
      error: T("失败", "Failed"), cancelled: T("已取消", "Cancelled"),
      interrupted: T("已中断", "Interrupted"), waiting: T("等待中", "Waiting")
    };
    return labels[status] || status || T("未知", "Unknown");
  }

  function stageLabel(stage) {
    var labels = {
      video: T("音视频流", "Video stream"), audio: T("音频流", "Audio stream"),
      finalize: T("整理文件", "Finishing"), done: T("完成", "Done"), extras: T("附加内容", "Extras")
    };
    return labels[stage] || "";
  }

  function setStatus(text, isError) {
    var line = $("dcStatus");
    state.statusError = !!isError;
    if (!line) return;
    line.textContent = text || "";
    line.classList.toggle("error", !!isError);
  }

  function build() {
    var s = state.settings;
    root.innerHTML = [
      '<div class="dc-hero">',
      '  <div class="dc-kicker">DOWNLOAD CENTER</div>',
      '  <h1>' + T("把想看的，完整带回家。", "Bring the whole story home.") + '</h1>',
      '  <p>' + T("粘贴 B 站视频、整季合集、YouTube 或其他可访问链接；先解析、再按需要调整，最后才开始下载。未调整时直接使用默认设置。", "Paste a Bilibili video, a full season, YouTube, or any accessible link. Resolve first, adjust only what you need, then download. Sensible defaults are ready when you are.") + '</p>',
      '  <div class="dc-composer">',
      '    <textarea id="dcUrls" rows="2" placeholder="' + T("粘贴链接，每行一个；支持 B 站、合集、YouTube、直链…", "Paste links, one per line: Bilibili, seasons, YouTube, direct files…") + '"></textarea>',
      '    <div class="dc-composer-bar">',
      '      <div class="dc-chips">',
      '        <button type="button" class="dc-chip" data-dc-fill="https://www.bilibili.com/video/BV1GJ411x7h7">' + T("B站 超清 MV", "Bilibili 4K MV") + '</button>',
      '        <button type="button" class="dc-chip" data-dc-fill="https://www.bilibili.com/video/BV1uPCvzzEGC">' + T("B站 整季合集", "Bilibili season") + '</button>',
      '        <button type="button" class="dc-chip" data-dc-fill="https://www.youtube.com/watch?v=dQw4w9WgXcQ">YouTube</button>',
      '      </div>',
      '      <div class="dc-composer-actions"><span id="dcLinkCount" class="dc-link-count">0 ' + T("条链接", "links") + '</span><button type="button" id="dcResolve" class="dc-resolve-btn">' + T("解析链接", "Resolve") + '</button></div>',
      '    </div>',
      '  </div>',
      '  <div class="dc-quick-row"><span><strong>' + T("B 站 4K / 8K", "Bilibili 4K / 8K") + '</strong> ' + T("登录后可见；未登录时按账号可见清晰度下载。", "visible after login; otherwise the account-visible quality is used.") + '</span><span><strong>' + T("多连接加速", "Multi-connection") + '</strong> ' + T("只对服务器允许分段的直链生效。", "works when the server allows byte ranges.") + '</span><span><strong>' + T("默认不会改名", "No renaming") + '</strong> ' + T("原始文件、附加内容各归其位。", "originals and extras stay separate.") + '</span></div>',
      '  <div id="dcStatus" class="dc-status-line" role="status"></div>',
      '</div>',
      '<div class="dc-main-grid">',
      '  <section class="dc-results-panel">',
      '    <div class="dc-section-head"><div><div class="dc-no">01 / RESOLVE</div><h2>' + T("解析结果", "Resolved items") + '</h2><p id="dcResultSummary">' + T("等待解析。解析不会下载任何文件。", "Nothing resolved yet. Resolving does not download files.") + '</p></div><button type="button" id="dcClear" class="dc-text-btn">' + T("清空", "Clear") + '</button></div>',
      '    <div id="dcResults"></div>',
      '  </section>',
      '  <aside class="dc-config-panel" id="dcConfig">',
      '    <div class="dc-config-head"><h2>' + T("下载设置", "Download setup") + '</h2><span>' + T("可改 · 未改即默认", "Edit only if needed") + '</span></div>',
      '    <div class="dc-default-note">' + T("默认：最高可用画质 + 完整视频，先解析、可直接开始。选择“仅音乐”就只保存音频。", "Default: best available video, ready after resolve. Choose “Music only” to save just the audio.") + '</div>',
      '    <label class="dc-field"><span>' + T("清晰度", "Quality") + '<em id="dcQualityMeta"></em></span><div class="dc-quality-row"><select id="dcQuality"></select></div><div id="dcLoginNote" class="dc-login-badge"></div></label>',
      '    <div class="dc-preset-row"><button type="button" class="dc-preset" data-dc-preset="music">' + T("仅音乐", "Music only") + '</button><button type="button" class="dc-preset" data-dc-preset="video">' + T("完整视频", "Full video") + '</button><button type="button" class="dc-preset" data-dc-preset="video-audio">' + T("视频 + 音频", "Video + audio") + '</button><button type="button" class="dc-preset" data-dc-preset="package">' + T("总包", "Everything") + '</button></div>',
      '    <div class="dc-checks">',
      '      <label class="dc-check" data-dc-check="video"><input id="dcVideo" type="checkbox">' + T("完整视频", "Video file") + '</label>',
      '      <label class="dc-check" data-dc-check="audio"><input id="dcAudio" type="checkbox">' + T("单独音频", "Audio file") + '</label>',
      '      <label class="dc-check" data-dc-check="mute"><input id="dcMute" type="checkbox">' + T("视频去音轨", "Mute video") + '</label>',
      '      <label class="dc-check" data-dc-check="danmaku"><input id="dcDanmaku" type="checkbox">' + T("弹幕 XML", "Danmaku XML") + '</label>',
      '      <label class="dc-check" data-dc-check="comments"><input id="dcComments" type="checkbox">' + T("评论", "Comments") + '</label>',
      '      <label class="dc-check" data-dc-check="cover"><input id="dcCover" type="checkbox">' + T("封面", "Cover") + '</label>',
      '    </div>',
      '    <label class="dc-field"><span>' + T("字幕", "Subtitles") + '</span><div class="dc-sub-row"><select id="dcSubtitles"><option value="off">' + T("不下载字幕", "Off") + '</option><option value="original">' + T("原语言字幕", "Original tracks") + '</option><option value="bilingual">' + T("中英双语字幕", "Chinese + English") + '</option></select></div></label>',
      '    <label class="dc-field"><span>' + T("音频格式", "Audio format") + '</span><div class="dc-sub-row"><select id="dcAudioFormat"><option value="m4a">M4A</option><option value="mp3">MP3</option></select></div></label>',
      '    <label class="dc-field"><span>' + T("评论条数", "Comments") + '<em>' + T("按接口可用数量", "API permitting") + '</em></span><input id="dcCommentsLimit" type="number" min="10" max="1000" step="10"></label>',
      '    <label class="dc-field"><span>' + T("多连接数", "Connections") + '<em id="dcConnectionValue">8</em></span><div class="dc-range-row"><input id="dcConnections" type="range" min="1" max="16" step="1"><span class="dc-range-value" id="dcConnectionsValue">8</span></div></label>',
      '    <label class="dc-check" data-dc-check="login"><input id="dcLogin" type="checkbox">' + T("使用本机浏览器的登录态（B 站 4K / 会员内容）", "Use this browser login (Bilibili 4K / member content)") + '</label>',
      '    <div class="dc-disk" id="dcDisk">' + T("保存位置沿用顶部“保存位置”。", "Uses the “Save location” set at the top.") + '</div>',
      '    <button type="button" id="dcStart" class="dc-start-btn">' + T("开始下载", "Start download") + '</button>',
      '    <div style="display:flex;justify-content:space-between;gap:8px;margin-top:8px"><button type="button" id="dcSaveDefault" class="dc-text-btn">' + T("存为默认", "Save as default") + '</button><button type="button" id="dcResetDefault" class="dc-text-btn">' + T("恢复默认", "Reset") + '</button></div>',
      '    <p class="dc-hint">' + T("解析后可以先看标题、清晰度和每一集，再开始。下载任务会在后台并发执行。", "After resolving, review titles, quality, and episodes before starting. Downloads run concurrently in the background.") + '</p>',
      '  </aside>',
      '</div>',
      '<section class="dc-batches-panel">',
      '  <div class="dc-section-head"><div><div class="dc-no">02 / QUEUE</div><h2>' + T("下载队列", "Download queue") + '</h2><p>' + T("当前占用 / 总占用、每一集的进度与速度都在这里。", "Current / total size, per-episode progress, and speed appear here.") + '</p></div><span id="dcWorkerNote" class="dc-mini-badge"></span></div>',
      '  <div id="dcBatches"><div class="dc-batch-empty">' + T("还没有下载任务。解析并开始后，队列会显示在这里。", "No downloads yet. Resolve and start a batch to see the queue here.") + '</div></div>',
      '</section>'
    ].join("\n");
    $("dcUrls").value = state.urlsText;
    applySettingsToUI();
    updateLinkCount();
    bind();
    renderQualityMenu();
    renderResults();
    renderBatches(true);
  }

  function applySettingsToUI() {
    var s = state.settings;
    var map = { dcVideo: "video", dcAudio: "audio", dcMute: "mute", dcDanmaku: "danmaku",
      dcComments: "comments", dcCover: "cover", dcLogin: "login" };
    Object.keys(map).forEach(function (id) {
      var input = $(id); if (input) input.checked = !!s[map[id]];
    });
    if ($("dcSubtitles")) $("dcSubtitles").value = s.subtitles || "off";
    if ($("dcAudioFormat")) $("dcAudioFormat").value = s.audio_format || "m4a";
    if ($("dcCommentsLimit")) $("dcCommentsLimit").value = Number(s.comments_limit || 100);
    if ($("dcConnections")) $("dcConnections").value = Number(s.connections || 8);
    syncChecks();
    updateConnectionValue();
  }

  function settingsFromUI() {
    var s = {
      video: !!($("dcVideo") && $("dcVideo").checked),
      audio: !!($("dcAudio") && $("dcAudio").checked),
      mute: !!($("dcMute") && $("dcMute").checked),
      danmaku: !!($("dcDanmaku") && $("dcDanmaku").checked),
      comments: !!($("dcComments") && $("dcComments").checked),
      cover: !!($("dcCover") && $("dcCover").checked),
      subtitles: $("dcSubtitles") ? $("dcSubtitles").value : "off",
      audio_format: $("dcAudioFormat") ? $("dcAudioFormat").value : "m4a",
      comments_limit: Number($("dcCommentsLimit") ? $("dcCommentsLimit").value : 100) || 100,
      connections: Number($("dcConnections") ? $("dcConnections").value : 8) || 8,
      login: !!($("dcLogin") && $("dcLogin").checked),
      max_height: 0, codec: ""
    };
    var picked = parseQualityValue($("dcQuality") ? $("dcQuality").value : "0");
    s.max_height = picked.height;
    s.codec = picked.codec;
    state.settings = s;
    return s;
  }

  function syncChecks() {
    document.querySelectorAll(".dc-check").forEach(function (label) {
      var input = label.querySelector("input");
      label.classList.toggle("checked", !!(input && input.checked));
    });
  }

  function updateConnectionValue() {
    var input = $("dcConnections");
    var value = input ? input.value : "8";
    if ($("dcConnectionsValue")) $("dcConnectionsValue").textContent = value;
    if ($("dcConnectionValue")) $("dcConnectionValue").textContent = value;
  }

  function updateLinkCount() {
    var value = $("dcUrls") ? $("dcUrls").value : state.urlsText;
    var count = value.split(/\r?\n/).map(function (line) { return line.trim(); }).filter(Boolean).length;
    if ($("dcLinkCount")) $("dcLinkCount").textContent = plural(count, "条链接", "link", "links");
  }

  function qualityKey(height, codec) {
    return String(Number(height) || 0) + (codec ? ":" + codec : "");
  }

  function parseQualityValue(value) {
    var text = String(value || "0");
    var parts = text.split(":");
    return { height: Number(parts[0]) || 0, codec: parts[1] || "" };
  }

  function qualityMenu() {
    var seen = {};
    state.results.forEach(function (result) {
      if (!result || !result.ok) return;
      (result.qualities || []).forEach(function (quality) {
        var height = Number(quality.height || 0);
        if (!height) return;
        var key = qualityKey(height, quality.codec || "");
        if (!seen[key]) seen[key] = quality;
      });
    });
    var list = Object.keys(seen).map(function (key) { return seen[key]; })
      .sort(function (a, b) {
        return (Number(b.height) - Number(a.height)) ||
          String(a.codec || "").localeCompare(String(b.codec || ""));
      });
    return list;
  }

  function renderQualityMenu() {
    var select = $("dcQuality");
    if (!select) return;
    var previous = qualityKey(state.settings.max_height || 0, state.settings.codec || "");
    var list = qualityMenu();
    var html = '<option value="0">' + T("最高可用", "Best available") + '</option>';
    list.forEach(function (quality) {
      html += '<option value="' + esc(qualityKey(quality.height, quality.codec || "")) + '">' + esc(quality.label) +
        (quality.codec ? " · " + esc(quality.codec) : "") + '</option>';
    });
    select.innerHTML = html;
    var hasPrevious = list.some(function (quality) {
      return qualityKey(quality.height, quality.codec || "") === previous;
    });
    select.value = hasPrevious ? previous : "0";
    var picked = parseQualityValue(select.value);
    state.settings.max_height = picked.height;
    state.settings.codec = picked.codec;
    select.disabled = !list.length;
    updateQualityMeta();
  }

  function selectedQuality() {
    var select = $("dcQuality");
    var picked = parseQualityValue(select ? select.value : "0");
    for (var i = 0; i < state.results.length; i++) {
      var result = state.results[i];
      if (!result || !result.ok) continue;
      var match = (result.qualities || []).find(function (quality) {
        return Number(quality.height) === picked.height &&
          (!picked.codec || String(quality.codec || "") === picked.codec);
      });
      if (match) return match;
      if (!picked.height && result.qualities && result.qualities.length) return result.qualities[0];
    }
    return null;
  }

  function updateQualityMeta() {
    var quality = selectedQuality();
    var meta = $("dcQualityMeta");
    if (meta) meta.textContent = quality ? ("≈ " + fmtBytes(quality.size || 0)) : "";
    var note = $("dcLoginNote");
    if (!note) return;
    var warnings = [];
    state.results.forEach(function (result) {
      if (!result || !result.ok) return;
      if (result.login_note === "bili_login_for_4k") warnings.push(T("登录 B 站后可选 4K / 8K；当前未登录。", "Log in to Bilibili to see 4K / 8K; currently signed out."));
      if (result.login_note === "bili_vip_for_4k") warnings.push(T("当前账号可见的清晰度已列出；4K 通常需要大会员。", "Only account-visible quality is listed; 4K usually needs a membership."));
    });
    note.textContent = warnings.length ? warnings[0] : "";
    note.classList.toggle("warn", warnings.length > 0);
  }

  function episodeKey(resultIndex, episodeIndex) { return resultIndex + ":" + episodeIndex; }

  function countSelected() { return state.selection.size; }

  function selectAll(resultIndex, checked) {
    var result = state.results[resultIndex];
    if (!result || !result.ok) return;
    (result.episodes || []).forEach(function (episode, episodeIndex) {
      var key = episodeKey(resultIndex, episodeIndex);
      if (checked) state.selection.set(key, { resultIndex: resultIndex, episodeIndex: episodeIndex, result: result, episode: episode });
      else state.selection.delete(key);
    });
    renderResultSelectionState();
  }

  function defaultSelection() {
    state.selection.clear();
    state.results.forEach(function (result, resultIndex) {
      if (!result || !result.ok) return;
      var episodes = result.episodes || [];
      var currents = episodes.filter(function (episode) { return !!episode.current; });
      // 合集链接会带回几十集；默认只勾“当前集”，避免误点开始就下载整个合集。
      // 真想整季下载时，点“全选这一组”即可。
      var chosen = currents.length ? currents : episodes;
      chosen.forEach(function (episode) {
        var episodeIndex = episodes.indexOf(episode);
        state.selection.set(episodeKey(resultIndex, episodeIndex), { resultIndex: resultIndex, episodeIndex: episodeIndex, result: result, episode: episode });
      });
    });
  }

  function renderResultSelectionState() {
    var total = 0;
    state.results.forEach(function (result) {
      if (result && result.ok) total += (result.episodes || []).length;
    });
    document.querySelectorAll("[data-dc-episode]").forEach(function (label) {
      var key = label.dataset.dcEpisode;
      var input = label.querySelector("input");
      var checked = state.selection.has(key);
      label.classList.toggle("checked", checked);
      if (input) input.checked = checked;
    });
    document.querySelectorAll("[data-dc-all]").forEach(function (input) {
      var resultIndex = Number(input.dataset.dcAll);
      var result = state.results[resultIndex];
      if (!result || !result.ok) return;
      var count = (result.episodes || []).length;
      var chosen = 0;
      (result.episodes || []).forEach(function (_, episodeIndex) {
        if (state.selection.has(episodeKey(resultIndex, episodeIndex))) chosen++;
      });
      input.checked = count > 0 && chosen === count;
      input.indeterminate = chosen > 0 && chosen < count;
      var badge = document.querySelector('[data-dc-count="' + resultIndex + '"]');
      if (badge) badge.textContent = chosen + " / " + count;
    });
    var summary = $("dcResultSummary");
    if (summary) {
      var okCount = state.results.filter(function (result) { return result && result.ok; }).length;
      summary.textContent = okCount
        ? (plural(okCount, "条链接", "link", "links") + " · " + plural(total, "个视频", "video", "videos") + " · " + T("已选", "selected") + " " + plural(countSelected(), "个", "item", "items"))
        : T("等待解析。解析不会下载任何文件。", "Nothing resolved yet. Resolving does not download files.");
    }
    var start = $("dcStart");
    if (start) start.disabled = state.starting || countSelected() === 0;
  }

  function renderResults() {
    var container = $("dcResults");
    if (!container) return;
    if (!state.results.length) {
      container.innerHTML = '<div class="dc-empty"><span class="dc-empty-mark">↓</span><strong>' + T("先粘贴一条链接", "Start with a link") + '</strong><span>' + T("解析只会读取标题、封面、清晰度和分集，不会立即下载。", "Resolve only reads titles, covers, quality, and episodes. It does not download.") + '</span></div>';
      renderResultSelectionState();
      return;
    }
    var html = "";
    state.results.forEach(function (result, resultIndex) {
      if (!result || !result.ok) {
        html += '<div class="dc-result-error"><strong>' + T("这条链接没有解析成功", "This link could not be resolved") + '</strong><p data-vd-no-i18n>' + esc((result && result.error) || T("未知错误", "Unknown error")) + '</p><p data-vd-no-i18n>' + esc((result && result.url) || "") + '</p></div>';
        return;
      }
      var episodes = result.episodes || [];
      var selected = 0;
      episodes.forEach(function (_, episodeIndex) {
        if (state.selection.has(episodeKey(resultIndex, episodeIndex))) selected++;
      });
      var collapsed = state.collapsed.has(resultIndex);
      var kind = result.kind === "season" || result.kind === "playlist"
        ? T("合集 / 整季", "Season / playlist") : T("单条", "Single");
      var cover = result.thumbnail
        ? '<img class="dc-cover" src="' + esc(httpsUrl(result.thumbnail)) + '" alt="">'
        : '<div class="dc-cover"></div>';
      html += '<article class="dc-result' + (collapsed ? " collapsed" : "") + '" data-dc-result="' + resultIndex + '">' +
        '<div class="dc-result-head">' + cover +
        '<div class="dc-result-copy"><span class="dc-platform-pill">' + esc(result.platform || result.site || "link") + ' · ' + esc(kind) + '</span><h3 data-vd-no-i18n>' + esc(result.title || T("未命名", "Untitled")) + '</h3><p data-vd-no-i18n>' + esc(result.uploader || result.site || "") + ' · ' + plural(episodes.length, "个视频", "video", "videos") + ' · ' + fmtDuration(result.duration) + (result.best_height ? " · " + T("最高", "up to") + " " + result.best_height + "P" : "") + '</p></div>' +
        '<div class="dc-result-head-actions"><button type="button" class="dc-collapse" data-dc-collapse="' + resultIndex + '">' + (collapsed ? T("展开", "Open") : T("收起", "Fold")) + '</button><span class="dc-mini-badge" data-dc-count="' + resultIndex + '">' + selected + ' / ' + episodes.length + '</span></div></div>' +
        '<div class="dc-result-body"><div class="dc-episodes-head"><label class="dc-select-all"><input type="checkbox" data-dc-all="' + resultIndex + '">' + T("全选这一组", "Select all") + '</label><span>' + T("勾选要下载的分集", "Choose episodes") + '</span></div><div class="dc-episode-list">';
      episodes.forEach(function (episode, episodeIndex) {
        var key = episodeKey(resultIndex, episodeIndex);
        var checked = state.selection.has(key);
        html += '<label class="dc-episode' + (checked ? " checked" : "") + '" data-dc-episode="' + key + '"><input type="checkbox" data-dc-pick="' + key + '"' + (checked ? " checked" : "") + '><span class="dc-ep-index">' + String(episodeIndex + 1).padStart(2, "0") + '</span><span class="dc-ep-title" data-vd-no-i18n>' + esc(episode.title || ("P" + (episodeIndex + 1))) + '</span>' + (episode.current ? '<span class="dc-ep-current">' + T("当前", "Current") + '</span>' : '') + '<span class="dc-ep-duration">' + fmtDuration(episode.duration) + '</span></label>';
      });
      html += '</div>' + (result.truncated ? '<p class="dc-mini-badge">' + T("条目较多，只列出前 500 个。", "Only the first 500 entries are shown.") + '</p>' : '') + '</div></article>';
    });
    container.innerHTML = html;
    renderResultSelectionState();
  }

  function renderBatches(force) {
    var container = $("dcBatches");
    if (!container) return;
    var tasks = (state.jobs || []).filter(function (job) {
      return job && job.options && job.options.center && job.options.center.batch_id;
    });
    var groups = {};
    tasks.forEach(function (job) {
      var id = String(job.options.center.batch_id);
      if (!groups[id]) groups[id] = [];
      groups[id].push(job);
    });
    var ids = Object.keys(groups).sort(function (a, b) {
      var aa = Math.max.apply(null, groups[a].map(function (job) { return Number(job.created || 0); }));
      var bb = Math.max.apply(null, groups[b].map(function (job) { return Number(job.created || 0); }));
      return bb - aa;
    });
    var signature = ids.map(function (id) {
      return id + ":" + groups[id].map(function (job) { return job.id + "/" + job.status + "/" + job.progress + "/" + JSON.stringify(job.progress_detail || {}); }).join(",");
    }).join("|");
    if (!force && signature === state.batchSig) return;
    state.batchSig = signature;
    if (!ids.length) {
      container.innerHTML = '<div class="dc-batch-empty">' + T("还没有下载任务。解析并开始后，队列会显示在这里。", "No downloads yet. Resolve and start a batch to see the queue here.") + '</div>';
      return;
    }
    var html = "";
    ids.slice(0, 12).forEach(function (id) {
      var jobs = groups[id];
      var first = jobs[0];
      var title = first.options.center.batch_title || first.options.center.title || id;
      var done = 0, error = 0, cancelled = 0, interrupted = 0, active = 0, queued = 0, total = 0, current = 0;
      jobs.forEach(function (job) {
        if (job.status === "done") done++;
        else if (job.status === "error") error++;
        else if (job.status === "cancelled") cancelled++;
        else if (job.status === "interrupted") interrupted++;
        else if (job.status === "queued") queued++;
        else active++;
        var detail = job.progress_detail || {};
        var bytesTotal = Number(detail.total_bytes || 0);
        if (!bytesTotal) {
          if (job.status === "done" && job.files) {
            bytesTotal = (job.files || []).reduce(function (sum, file) { return sum + Number(file.size || 0); }, 0);
          } else if (job.options.center.size) bytesTotal = Number(job.options.center.size || 0);
        }
        var bytesDone = Number(detail.downloaded_bytes || 0);
        if (!bytesDone && job.status === "done") bytesDone = bytesTotal;
        total += bytesTotal;
        current += bytesDone;
      });
      var pct = total > 0 ? Math.round(current / total * 100) : Math.round(jobs.reduce(function (sum, job) { return sum + Number(job.progress || 0); }, 0) / jobs.length);
      if (done === jobs.length) pct = 100;
      var stateClass = error > 0 && active === 0 && queued === 0 ? " error" : (done === jobs.length ? " done" : "");
      var statusText = active > 0 ? T("下载中", "Downloading")
        : queued > 0 ? T("排队中", "Queued")
        : done === jobs.length ? T("已完成", "Done")
        : interrupted > 0 ? T("已中断", "Interrupted")
        : cancelled > 0 && error === 0 ? T("已取消", "Cancelled")
        : error > 0 ? T("有失败", "Errors")
        : T("已取消", "Cancelled");
      html += '<article class="dc-batch" data-dc-batch="' + esc(id) + '"><div class="dc-batch-head"><span class="dc-batch-tag">BATCH</span><h3 data-vd-no-i18n>' + esc(title) + '</h3><span class="dc-batch-meta">' + done + ' / ' + jobs.length + ' · ' + statusText + '</span>' + (active > 0 || queued > 0 ? '<button type="button" class="dc-icon-btn" data-dc-cancel-batch="' + esc(id) + '">' + T("全部取消", "Cancel all") + '</button>' : '') + '</div>' +
        '<div class="dc-batch-progress"><div class="dc-bar' + stateClass + '"><i style="width:' + Math.max(0, Math.min(100, pct)) + '%"></i></div><span class="dc-batch-pct">' + pct + '%</span><span class="dc-batch-bytes">' + fmtBytes(current) + ' / ' + (total ? fmtBytes(total) : T("等待计算", "calculating")) + '</span></div><div class="dc-task-list">';
      jobs.forEach(function (job) {
        var detail = job.progress_detail || {};
        var taskPct = Math.max(0, Math.min(100, Number(job.progress || 0)));
        if (job.status === "done") taskPct = 100;
        var bytesTotal = Number(detail.total_bytes || 0);
        if (!bytesTotal && job.status === "done" && job.files) {
          bytesTotal = (job.files || []).reduce(function (sum, file) { return sum + Number(file.size || 0); }, 0);
        }
        if (!bytesTotal) bytesTotal = Number(job.options.center.size || 0);
        var bytesDone = Number(detail.downloaded_bytes || 0) || (job.status === "done" ? bytesTotal : 0);
        var stage = stageLabel(detail.stage) || statusLabel(job.status);
        var taskClass = job.status === "error" ? " error" : (job.status === "done" ? " done" : "");
        html += '<div class="dc-task"><div class="dc-task-title" data-vd-no-i18n>' + esc(job.options.center.title || job.title || job.id) + '<small>' + esc(statusLabel(job.status)) + (stage ? " · " + esc(stage) : "") + '</small></div>' +
          '<div class="dc-task-bar' + taskClass + '"><i style="width:' + taskPct + '%"></i></div><span class="dc-task-bytes">' + fmtBytes(bytesDone) + ' / ' + (bytesTotal ? fmtBytes(bytesTotal) : "—") + '</span><div class="dc-task-actions">' +
          (job.status === "queued" || job.status === "running" || job.status === "waiting" ? '<button type="button" class="dc-icon-btn" data-dc-cancel="' + esc(job.id) + '">' + T("取消", "Cancel") + '</button>' : '') +
          '<button type="button" class="dc-icon-btn" data-dc-folder="' + esc(job.id) + '">' + T("目录", "Folder") + '</button></div></div>';
      });
      html += '</div></article>';
    });
    container.innerHTML = html;
    var workerNote = $("dcWorkerNote");
    if (workerNote) workerNote.textContent = T("后台并发下载", "Parallel downloads");
  }

  function bind() {
    if (root.__dcBound) return;
    root.__dcBound = true;
    root.addEventListener("click", function (event) {
      var target = event.target.closest ? event.target.closest("button, input, label") : event.target;
      if (!target) return;
      var preset = target.closest("[data-dc-preset]");
      if (preset) { applyPreset(preset.dataset.dcPreset); return; }
      var fill = target.closest("[data-dc-fill]");
      if (fill) {
        var text = fill.dataset.dcFill || "";
        var current = $("dcUrls").value.trim();
        var present = current.split(/\r?\n/).map(function (line) { return line.trim(); }).filter(Boolean);
        if (present.indexOf(text) === -1) {
          $("dcUrls").value = (current ? current + "\n" : "") + text;
          state.urlsText = $("dcUrls").value;
          updateLinkCount();
        }
        return;
      }
      if (target.closest("#dcResolve")) { resolveLinks(); return; }
      if (target.closest("#dcClear")) { clearResults(); return; }
      if (target.closest("#dcStart")) { startDownload(); return; }
      if (target.closest("#dcSaveDefault")) { saveCurrentAsDefault(); return; }
      if (target.closest("#dcResetDefault")) { resetDefaults(); return; }
      var collapse = target.closest("[data-dc-collapse]");
      if (collapse) {
        var index = Number(collapse.dataset.dcCollapse);
        if (state.collapsed.has(index)) state.collapsed.delete(index); else state.collapsed.add(index);
        renderResults();
        return;
      }
      var cancel = target.closest("[data-dc-cancel]");
      if (cancel) { cancelJob(cancel.dataset.dcCancel); return; }
      var cancelBatch = target.closest("[data-dc-cancel-batch]");
      if (cancelBatch) { cancelBatchJobs(cancelBatch.dataset.dcCancelBatch); return; }
      var folder = target.closest("[data-dc-folder]");
      if (folder) { openFolder(folder.dataset.dcFolder); return; }
    });

    root.addEventListener("change", function (event) {
      var input = event.target;
      if (input && input.matches && input.matches("[data-dc-pick]")) {
        var key = input.dataset.dcPick;
        if (input.checked) {
          var resultIndex = Number(key.split(":")[0]);
          var episodeIndex = Number(key.split(":")[1]);
          var result = state.results[resultIndex];
          var episode = result && result.episodes ? result.episodes[episodeIndex] : null;
          if (result && episode) state.selection.set(key, { resultIndex: resultIndex, episodeIndex: episodeIndex, result: result, episode: episode });
        } else {
          state.selection.delete(key);
        }
        var label = input.closest(".dc-episode");
        if (label) label.classList.toggle("checked", input.checked);
        renderResultSelectionState();
        return;
      }
      if (input && input.matches && input.matches("[data-dc-all]")) {
        selectAll(Number(input.dataset.dcAll), input.checked);
        return;
      }
      if (input && input.matches && input.matches("#dcQuality")) {
        var pickedQuality = parseQualityValue(input.value);
        state.settings.max_height = pickedQuality.height;
        state.settings.codec = pickedQuality.codec;
        updateQualityMeta();
        return;
      }
      if (input && input.matches && input.matches("#dcConnections")) { updateConnectionValue(); return; }
      if (input && input.matches && input.matches(".dc-check input, #dcLogin")) { syncChecks(); return; }
      if (input && input.matches && input.matches("#dcUrls")) { state.urlsText = input.value; updateLinkCount(); return; }
    });

    root.addEventListener("input", function (event) {
      if (event.target && event.target.id === "dcUrls") { state.urlsText = event.target.value; updateLinkCount(); }
    });
  }

  function applyPreset(name) {
    var checks = { video: true, audio: false, mute: false, danmaku: false, comments: false, cover: false };
    if (name === "music") { checks.video = false; checks.audio = true; checks.cover = false; }
    else if (name === "video") { checks.video = true; }
    else if (name === "video-audio") { checks.video = true; checks.audio = true; }
    else if (name === "package") { checks.video = true; checks.audio = true; checks.danmaku = true; checks.comments = true; checks.cover = true; }
    state.settings.video = checks.video; state.settings.audio = checks.audio; state.settings.mute = checks.mute;
    state.settings.danmaku = checks.danmaku; state.settings.comments = checks.comments; state.settings.cover = checks.cover;
    state.settings.subtitles = name === "package" ? "bilingual" : "off";
    applySettingsToUI();
  }

  function saveCurrentAsDefault() {
    var values = settingsFromUI();
    saveSettings(values);
    window.vdToast && window.vdToast(T("已把这套设置存为默认", "Saved as default"));
  }

  function resetDefaults() {
    try { localStorage.removeItem("vd_dc_defaults"); } catch (e) {}
    state.settings = {};
    Object.keys(DEFAULT_SETTINGS).forEach(function (key) { state.settings[key] = DEFAULT_SETTINGS[key]; });
    applySettingsToUI();
    window.vdToast && window.vdToast(T("已恢复默认设置", "Defaults restored"));
  }

  async function resolveLinks() {
    if (state.resolving) return;
    var urls = ($("dcUrls").value || "").split(/\r?\n/).map(function (line) { return line.trim(); }).filter(Boolean);
    if (!urls.length) { setStatus(T("先粘贴至少一条链接。", "Paste at least one link first."), true); return; }
    if (urls.length > 30) { setStatus(T("一次最多解析 30 条链接。", "Resolve up to 30 links at a time."), true); return; }
    var settings = settingsFromUI();
    state.resolving = true;
    var button = $("dcResolve");
    if (button) { button.disabled = true; button.textContent = T("解析中…", "Resolving…"); }
    setStatus(T("正在读取标题、封面、清晰度与分集…", "Reading titles, covers, quality, and episodes…"), false);
    try {
      var data = await window.vdApi("/api/download-center/resolve", {
        method: "POST", timeoutMs: 120000,
        body: { urls: urls, login: settings.login, cookie_id: "", max_items: 500 }
      });
      state.results = data.results || [];
      state.diskFree = Number(data.disk_free || 0);
      state.collapsed.clear();
      defaultSelection();
      renderQualityMenu();
      renderResults();
      renderDisk();
      var ok = state.results.filter(function (result) { return result && result.ok; }).length;
      var fail = state.results.length - ok;
      setStatus(fail ? (T("已解析 ", "Resolved ") + ok + T(" 条；", "; ") + fail + T(" 条失败，请看下方提示。", " failed — see below.")) : T("解析完成，检查清晰度和选集，然后开始。", "Resolved. Check quality and episodes, then start."), !!fail);
    } catch (error) {
      setStatus(T("解析失败：", "Resolve failed: ") + (error && error.message ? error.message : error), true);
    } finally {
      state.resolving = false;
      if (button) { button.disabled = false; button.textContent = T("解析链接", "Resolve"); }
    }
  }

  function clearResults() {
    state.results = []; state.selection.clear(); state.collapsed.clear(); state.lastBatch = "";
    renderResults(); renderQualityMenu(); renderDisk();
    setStatus("");
  }

  function qualitySizeFor(result, height, codec) {
    if (!result || !result.qualities) return 0;
    var match = result.qualities.find(function (quality) {
      return Number(quality.height) === Number(height) &&
        (!codec || String(quality.codec || "") === codec);
    });
    if (!match) match = result.qualities[0];
    return match ? Number(match.size || 0) : 0;
  }
  function audioSizeFor(result, height, codec) {
    if (!result || !result.qualities) return 0;
    var match = result.qualities.find(function (quality) {
      return Number(quality.height) === Number(height) &&
        (!codec || String(quality.codec || "") === codec);
    });
    if (!match) match = result.qualities[0];
    return match ? Number(match.audio_size || 0) : 0;
  }

  async function startDownload() {
    if (state.starting) return;
    if (!state.selection.size) {
      if (!state.results.length) {
        await resolveLinks();
      }
      if (!state.selection.size) { setStatus(T("请先解析，并勾选至少一个视频。", "Resolve and select at least one episode first."), true); return; }
    }
    var settings = settingsFromUI();
    if (!settings.video && !settings.audio) { setStatus(T("至少选择“完整视频”或“单独音频”中的一项。", "Choose at least Video file or Audio file."), true); return; }
    var items = [];
    state.selection.forEach(function (entry) {
      var result = entry.result;
      var episode = entry.episode;
      if (!result || !episode || !episode.url) return;
      var audioOnlySize = audioSizeFor(result, settings.max_height, settings.codec);
      if (!settings.video && !audioOnlySize) audioOnlySize = Math.round(Number(episode.duration || 0) * 24000);
      items.push({
        url: episode.url, title: episode.title || result.title || "video",
        platform: result.platform || "", bvid: episode.bvid || "", aid: Number(episode.aid || 0),
        cid: Number(episode.cid || 0), index: Number(episode.index || 0),
        duration: Number(episode.duration || 0),
        size: settings.video ? qualitySizeFor(result, settings.max_height, settings.codec) : audioOnlySize,
        thumbnail: result.thumbnail || ""
      });
    });
    if (!items.length) { setStatus(T("选中的视频没有可下载地址。", "The selected episode has no downloadable URL."), true); return; }
    state.starting = true;
    var button = $("dcStart");
    if (button) { button.disabled = true; button.textContent = T("正在创建任务…", "Creating jobs…"); }
    setStatus(T("正在创建 ", "Creating ") + items.length + T(" 个下载任务…", " download jobs…"), false);
    try {
      var data = await window.vdApi("/api/download-center/start", {
        method: "POST", timeoutMs: 60000,
        body: {
          items: items, output: ($("output") && $("output").value) || "", login: settings.login,
          cookie_id: "", max_height: settings.max_height, codec: settings.codec || "",
          connections: settings.connections,
          content: {
            video: settings.video, audio: settings.audio, mute: settings.mute,
            danmaku: settings.danmaku, comments: settings.comments, cover: settings.cover,
            subtitles: settings.subtitles, audio_format: settings.audio_format,
            comments_limit: settings.comments_limit
          },
          batch_title: (state.results.find(function (result) { return result && result.ok; }) || {}).title || ""
        }
      });
      state.lastBatch = data.batch_id || "";
      saveSettings(settings);
      setStatus(T("已加入队列：", "Queued: ") + (data.count || items.length) + T(" 个任务，下载会并发进行。", " jobs will run concurrently."), false);
      if (window.vdRefresh) await window.vdRefresh();
      renderBatches(true);
      var batches = $("dcBatches");
      if (batches && batches.scrollIntoView) batches.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      setStatus(T("创建下载失败：", "Could not start: ") + (error && error.message ? error.message : error), true);
    } finally {
      state.starting = false;
      if (button) { button.disabled = state.selection.size === 0; button.textContent = T("开始下载", "Start download"); }
    }
  }

  async function cancelJob(id) {
    try {
      await window.vdApi("/api/jobs/" + encodeURIComponent(id) + "/cancel", { method: "POST" });
      window.vdToast && window.vdToast(T("已请求取消", "Cancellation requested"));
      if (window.vdRefresh) await window.vdRefresh();
    } catch (error) { window.vdToast && window.vdToast(error && error.message ? error.message : error, true); }
  }

  async function cancelBatchJobs(batchId) {
    var jobs = (state.jobs || []).filter(function (job) {
      return job && job.options && job.options.center && String(job.options.center.batch_id) === String(batchId) &&
        (job.status === "queued" || job.status === "running" || job.status === "waiting");
    });
    for (var i = 0; i < jobs.length; i++) {
      try { await window.vdApi("/api/jobs/" + encodeURIComponent(jobs[i].id) + "/cancel", { method: "POST" }); } catch (e) {}
    }
    window.vdToast && window.vdToast(T("已请求取消这一批", "Batch cancellation requested"));
    if (window.vdRefresh) await window.vdRefresh();
  }

  async function openFolder(id) {
    try {
      await window.vdApi("/api/jobs/" + encodeURIComponent(id) + "/open-folder", { method: "POST" });
    } catch (error) { window.vdToast && window.vdToast(error && error.message ? error.message : error, true); }
  }

  function renderDisk() {
    var disk = $("dcDisk");
    if (!disk) return;
    var free = Number(state.diskFree || 0);
    disk.textContent = free > 0
      ? (T("下载目录所在磁盘剩余 ", "Free space at the download folder: ") + fmtBytes(free) + T("。", "."))
      : T("保存位置沿用顶部“保存位置”。", "Uses the “Save location” set at the top.");
  }

  var queueTimer = null;
  function startQueuePolling() {
    if (queueTimer) return;
    queueTimer = setInterval(async function () {
      var page = document.getElementById("page-center");
      if (document.hidden || (page && page.hidden) || state.resolving || state.starting) return;
      try {
        var data = await window.vdApi("/api/download-center/state");
        state.jobs = (data && data.jobs) || [];
        renderBatches(false);
      } catch (error) { /* the shared app poll will surface connection errors */ }
    }, 4000);
  }
  window.addEventListener("video-desk-state", function (event) {
    var detail = event && event.detail ? event.detail : {};
    state.jobs = detail.jobs || [];
    renderBatches(false);
  });

  document.addEventListener("vd-language", function () {
    var urls = $("dcUrls") ? $("dcUrls").value : state.urlsText;
    state.urlsText = urls;
    if ($("dcUrls")) settingsFromUI();
    build();
    renderDisk();
  });

  function bootCenter() {
    build();
    renderDisk();
    startQueuePolling();
    if (window.vdRefresh) window.vdRefresh().catch(function () {});
  }

  if (document.readyState === "loading" || document.readyState === "interactive") {
    document.addEventListener("DOMContentLoaded", bootCenter, { once: true });
  } else {
    bootCenter();
  }
})();
