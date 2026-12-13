/* LumaDesk Studio · built-in English layer (no network, no external service). */
(function () {
  "use strict";
  var DICT = window.__VD_I18N_DICT__ || {};
  var TERMS = window.__VD_I18N_TERMS__ || [];
  var BRANDS = [
    ["映格 VideoDesk Studio", "LumaDesk Studio"],
    ["映格VideoDesk Studio", "LumaDesk Studio"],
    ["映格 VideoDesk", "LumaDesk"],
    ["映格VideoDesk", "LumaDesk"],
    ["VideoDesk Studio", "LumaDesk Studio"],
    ["VIDEO DESK STUDIO", "LUMADESK STUDIO"],
    ["映格画质工作室", "LumaDesk Studio"],
    ["映格", "LumaDesk"],
    ["Yingge VideoDesk Studio", "LumaDesk Studio"],
    ["Yingge VideoDesk", "LumaDesk"],
    ["Yingge", "LumaDesk"]
  ];
  var CJK = /[\u3400-\u9fff]/;
  var ATTRS = ["placeholder", "title", "aria-label", "alt"];
  var VALUE_DEFAULTS = {
    "我的视频研究": "My Video Research",
    "联合AI分析资料": "Combined AI Analysis Package",
    "单任务 · 串行请求": "Single task · serial requests"
  };
  // 导航标签等少量原生节点没有进入服务端词典，这里补精确映射。
  var EXTRA = {
    "AI 助手": "AI Assistant",
    "AI助手": "AI Assistant",
    "双引擎已安装": "Both engines installed"
  };
  var LIVE_NOTE = [
    [/^录播保存位置跟随顶部设置：(.*)。已开始的任务继续使用原目录；录播分段保留，停止会关闭自动监控。$/,
      function (m) { return "Replay output follows the top setting: " + m[1] + ". Running tasks keep their original folder; replay segments are kept, and Stop disables automatic monitoring."; }],
    [/^录播使用独立保存位置：(.*)。已开始的任务继续使用原目录；录播分段保留，停止会关闭自动监控。$/,
      function (m) { return "Replay output uses its own folder: " + m[1] + ". Running tasks keep their original folder; replay segments are kept, and Stop disables automatic monitoring."; }]
  ];
  var applyingUntil = 0;
  var observer = null;
  var current = "en";

  function hasCJK(s) { return !!s && CJK.test(s); }
  function brand(s) {
    for (var i = 0; i < BRANDS.length; i++) s = s.split(BRANDS[i][0]).join(BRANDS[i][1]);
    return s;
  }
  function terms(s) {
    for (var i = 0; i < TERMS.length; i++) {
      if (s.indexOf(TERMS[i][0]) !== -1) s = s.split(TERMS[i][0]).join(TERMS[i][1]);
    }
    return s;
  }
  function one(core) {
    if (!core) return core;
    if (core.indexOf("下载中心 · ") === 0) return "Download center · " + core.slice(7);
    if (core.indexOf("Download中心 · ") === 0) return "Download center · " + core.slice(13);
    for (var li = 0; li < LIVE_NOTE.length; li++) {
      var lm = core.match(LIVE_NOTE[li][0]);
      if (lm) return LIVE_NOTE[li][1](lm);
    }
    if (EXTRA[core]) return EXTRA[core];
    var hit = DICT[core];
    if (!hit) {
      var old = core.replace(/LumaDesk Studio/g, "映格 VideoDesk Studio").replace(/LumaDesk/g, "映格");
      hit = DICT[old];
    }
    if (hit) return brand(hit);
    var out = brand(core);
    if (hasCJK(out)) {
      // Try sentence/clause-level lookup first; this keeps longer help text
      // readable even when the whole paragraph is not an exact dictionary key.
      var parts = out.split(/(?<=[。！？；\n])/);
      if (parts.length > 1) {
        var all = true, translated = [];
        for (var i = 0; i < parts.length; i++) {
          var p = parts[i].trim();
          if (!p) continue;
          var q = DICT[p];
          if (q) translated.push(brand(q));
          else { all = false; translated.push(p); }
        }
        if (all && translated.length) return translated.join(" ");
      }
      out = terms(out);
    }
    return out;
  }
  function t(input) {
    if (!input || current !== "en") return input;
    if (!hasCJK(input) && input.indexOf("VideoDesk") === -1 && input.indexOf("映格") === -1) return input;
    var lead = input.match(/^\s*/)[0];
    var tail = input.match(/\s*$/)[0];
    var core = input.trim();
    if (!core) return input;
    return lead + one(core) + tail;
  }

  function attrOriginal(el, name) {
    if (!el.__vdZhAttrs) el.__vdZhAttrs = {};
    if (!(name in el.__vdZhAttrs)) el.__vdZhAttrs[name] = el.getAttribute(name) || "";
    return el.__vdZhAttrs[name];
  }
  function translateAttr(el, name) {
    var cur = el.getAttribute(name);
    if (!cur || (!hasCJK(cur) && cur.indexOf("VideoDesk") === -1)) return;
    var orig = attrOriginal(el, name);
    var out = t(orig);
    el.__vdEnAttrs = el.__vdEnAttrs || {};
    el.__vdEnAttrs[name] = out;
    if (out !== cur) el.setAttribute(name, out);
  }
  function restoreAttr(el, name) {
    var orig = el.__vdZhAttrs && el.__vdZhAttrs[name];
    var en = el.__vdEnAttrs && el.__vdEnAttrs[name];
    if (orig !== undefined && (!el.getAttribute(name) || el.getAttribute(name) === en)) {
      el.setAttribute(name, orig);
    }
  }

  function injectStyle() {
    if (document.getElementById("vdFileStyle")) return;
    var s = document.createElement("style");
    s.id = "vdFileStyle";
    s.textContent =
      ".vd-file-hidden{position:absolute!important;left:-9999px!important;width:1px!important;height:1px!important;opacity:0!important;overflow:hidden!important}" +
      ".vd-file-pick{display:inline-flex;align-items:center;gap:8px;border:1px solid rgba(127,140,160,.45);background:rgba(127,140,160,.12);" +
      "border-radius:8px;padding:7px 12px;margin:0 8px 0 0;color:inherit;font:inherit;cursor:pointer}" +
      ".vd-file-pick:hover{background:rgba(127,140,160,.2)}" +
      ".vd-file-name{opacity:.72;font-size:13px}";
    document.head.appendChild(s);
  }

  function fileLabel(el) {
    if (!el.__vdFileUi) {
      var pick = document.createElement("button");
      pick.type = "button";
      pick.className = "vd-file-pick";
      pick.textContent = "Choose file";
      var name = document.createElement("span");
      name.className = "vd-file-name";
      pick.addEventListener("click", function (ev) { ev.preventDefault(); el.click(); });
      el.parentNode.insertBefore(pick, el.nextSibling);
      el.parentNode.insertBefore(name, pick.nextSibling);
      el.classList.add("vd-file-hidden");
      el.__vdFileUi = { pick: pick, name: name };
      var update = function () {
        var files = el.files || [];
        name.textContent = files.length ? Array.prototype.map.call(files, function (f) { return f.name; }).join(", ") : "No file selected";
      };
      el.addEventListener("change", update);
      el.__vdFileUpdate = update;
      update();
    }
    el.__vdFileUi.name.textContent = (el.files && el.files.length)
      ? Array.prototype.map.call(el.files, function (f) { return f.name; }).join(", ")
      : "No file selected";
  }

  function restoreFile(el) {
    if (!el.__vdFileUi) return;
    el.classList.remove("vd-file-hidden");
    if (el.__vdFileUi.pick.parentNode) el.__vdFileUi.pick.parentNode.removeChild(el.__vdFileUi.pick);
    if (el.__vdFileUi.name.parentNode) el.__vdFileUi.name.parentNode.removeChild(el.__vdFileUi.name);
    el.__vdFileUi = null;
  }

  function translateValue(el) {
    if (el.__vdZhValue === undefined && VALUE_DEFAULTS[el.value]) el.__vdZhValue = el.value;
    if (el.__vdZhValue === undefined) return;
    if (el.value === el.__vdZhValue) {
      el.value = VALUE_DEFAULTS[el.__vdZhValue];
      el.__vdEnValue = el.value;
    } else if (el.value !== el.__vdEnValue) {
      el.__vdZhValue = undefined;
      el.__vdEnValue = undefined;
    }
  }

  function restoreValue(el) {
    if (el.__vdZhValue !== undefined && el.value === el.__vdEnValue) el.value = el.__vdZhValue;
  }

  function walk(root, toZh) {
    if (!root) return;
    if (root.nodeType === 3) {
      var raw = root.nodeValue;
      if (!raw) return;
      if (toZh) {
        var en = root.__vdEnText;
        if (root.__vdZhText !== undefined && (!en || raw === en)) root.nodeValue = root.__vdZhText;
        return;
      }
      if (!hasCJK(raw) && raw.indexOf("VideoDesk") === -1) return;
      var lead = raw.match(/^\s*/)[0], tail = raw.match(/\s*$/)[0], core = raw.trim();
      if (!core) return;
      if (root.__vdZhText === undefined || (raw !== root.__vdZhText && raw !== root.__vdEnText)) {
        root.__vdZhText = raw;
      }
      var out = lead + one(core) + tail;
      root.__vdEnText = out;
      if (out !== raw) root.nodeValue = out;
      return;
    }
    if (root.nodeType !== 1) return;
    var el = root;
    var tag = (el.tagName || "").toLowerCase();
    if (tag === "script" || tag === "style" || tag === "noscript" || tag === "template") return;
    // User-provided titles, file names and error text must never be machine-
    // translated as if they were interface labels.
    if (el.hasAttribute && el.hasAttribute("data-vd-no-i18n")) return;
    if (toZh) {
      ATTRS.forEach(function (a) { restoreAttr(el, a); });
      if (tag === "input" && el.type === "file") restoreFile(el);
      if (tag === "input" || tag === "textarea") restoreValue(el);
      var val = el.__vdZhValue, enVal = el.__vdEnValue;
      if (val !== undefined && el.value === enVal) el.value = val;
    } else {
      ATTRS.forEach(function (a) { translateAttr(el, a); });
      if (tag === "input" && el.type === "file") {
        injectStyle();
        fileLabel(el);
      }
      if (tag === "input" || tag === "textarea") {
        if (tag === "input" && ["button", "submit", "file", "checkbox", "radio"].indexOf(el.type) !== -1) {
          /* handled below or left to the browser */
        } else {
          translateValue(el);
        }
      }
      if (tag === "input" && (el.type === "button" || el.type === "submit") && el.value) {
        if (el.__vdZhValue === undefined || (el.value !== el.__vdZhValue && el.value !== el.__vdEnValue)) el.__vdZhValue = el.value;
        var v = t(el.__vdZhValue);
        el.__vdEnValue = v;
        if (v !== el.value) el.value = v;
      }
    }
    var kids = el.childNodes;
    for (var i = 0; i < kids.length; i++) walk(kids[i], toZh);
  }

  function all(toZh) {
    applyingUntil = Date.now() + 100;
    walk(document.documentElement, toZh);
    if (toZh) {
      // restore the page title in Chinese too
    }
    applyingUntil = 0;
  }

  function schedule() {
    if (!observer || current !== "en") return;
    observer.takeRecords();
    setTimeout(function () {
      if (Date.now() < applyingUntil) return;
      all(false);
    }, 40);
  }

  function toggleButton() {
    var tools = document.querySelector(".topbar-tools");
    if (!tools) return;
    var b = document.getElementById("vdLangToggle");
    if (!b) {
      b = document.createElement("button");
      b.id = "vdLangToggle";
      b.className = "subtle";
      b.type = "button";
      b.setAttribute("aria-label", "Switch language");
      b.addEventListener("click", function () {
        var next = current === "en" ? "zh" : "en";
        try { localStorage.setItem("vd_lang", next); } catch (e) {}
        if (next === "zh") {
          // 英文模式运行期间，页面会不断重建任务卡片和下载设置；这些新节点
          // 记录下来的“中文原文”其实是英文，逐节点回翻会得到半英半中。
          // 切回中文时直接以 zh 冷启动，保证整页从源模板重新渲染。
          try {
            var url = new URL(location.href);
            url.searchParams.set("vd_lang", "zh");
            location.replace(url.toString());
            return;
          } catch (e) {}
        }
        setLang(next);
      });
      tools.appendChild(b);
    }
    b.textContent = current === "en" ? "Chinese" : "EN";
    b.title = current === "en" ? "Switch to Chinese" : "Switch to English";
  }

  function setLang(next) {
    current = String(next || "en").toLowerCase().indexOf("en") === 0 ? "en" : "zh";
    document.documentElement.lang = current === "en" ? "en" : "zh-CN";
    if (current === "en") all(false);
    else all(true);
    toggleButton();
    try { document.dispatchEvent(new CustomEvent("vd-language", { detail: { lang: current } })); } catch (e) {}
  }

  function boot() {
    var q = new URLSearchParams(location.search).get("vd_lang");
    var saved = null;
    try { saved = localStorage.getItem("vd_lang"); } catch (e) {}
    current = (q || saved || "en").toLowerCase().indexOf("en") === 0 ? "en" : "zh";
    if (current === "en") all(false);
    document.documentElement.lang = current === "en" ? "en" : "zh-CN";
    toggleButton();
    observer = new MutationObserver(function (mutations) {
      if (Date.now() < applyingUntil) return;
      for (var i = 0; i < mutations.length; i++) {
        if (mutations[i].type !== "attributes" || ATTRS.indexOf(mutations[i].attributeName) !== -1) {
          schedule();
          return;
        }
      }
    });
    observer.observe(document.documentElement, {
      subtree: true,
      childList: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTRS
    });
  }

  window.VD_I18N = { t: t, setLang: setLang, getLang: function () { return current; }, translateAll: function () { all(false); } };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
