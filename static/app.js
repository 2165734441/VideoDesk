'use strict';
function jobProgress(j){
  const active=['transferring','queued','running','processing','waiting','waiting_source','recording'].includes(j.status);
  if(!active&&j.status!=='done')return '';
  const percent=j.status==='done'?100:Math.max(0,Math.min(99,Number(j.progress)||0));
  const waiting=['waiting','waiting_source'].includes(j.status),pending=j.status==='queued';
  const unknown=!!j.progress_indeterminate||pending||j.status==='recording';
  const d=j.progress_detail||{},parts=[];
  const bytes=n=>n>=1048576?`${(n/1048576).toFixed(1)} MB`:`${Math.round(n/1024)} KB`;
  if(d.downloaded_bytes){parts.push(`${bytes(d.downloaded_bytes)}${d.total_bytes?' / '+bytes(d.total_bytes):''}`);}
  if(d.speed)parts.push(`${bytes(d.speed)}/秒`);
  if(Number.isFinite(d.completed)&&Number.isFinite(d.total))parts.push(`本步骤 ${d.completed} / ${d.total}`);
  if(Number.isFinite(d.elapsed))parts.push(`本步骤耗时 ${d.elapsed} 秒`);
  if(Number.isFinite(d.eta)&&d.eta>0)parts.push(`本阶段剩余约 ${Math.ceil(d.eta)} 秒`);
  const label=waiting?(j.status==='waiting_source'?'等待来源 · 重新选择并继续':j.kind==='translation'?'等待检查双语字幕 · 修改后继续':j.kind==='live-recording'?'等待直播连接 · 正在自动重试':['collect','crawler'].includes(j.kind)?'等待平台验证 · 点“打开验证窗口”处理':'等待网站验证 · 手动处理后继续'):pending?'排队中':j.status==='recording'?'正在录制':unknown?'正在处理 · 当前阶段时长待确定':j.status==='done'?'已完成 100%':`总进度约 ${percent}%`;
  return `<div class="task-progress ${unknown&&!waiting?'is-indeterminate':''} ${waiting?'is-paused':''}"><div class="task-progress-label"><strong>${html(label)}</strong><span>${html(parts.join(' · '))}</span></div><div class="progress" role="progressbar" aria-label="任务总进度" aria-valuemin="0" aria-valuemax="100" ${unknown?'':`aria-valuenow="${percent}"`}><span style="width:${unknown?35:percent}%"></span></div></div>`;
}
const $ = id => document.getElementById(id);
// Task timestamps follow the viewer's own locale and timezone; the old code
// forced zh-CN + Asia/Shanghai for everyone (issue 38).
const localStamp = ms => new Date(Number(ms) * 1000).toLocaleString();
// Re-rendering the whole card grid on every poll destroys an open category
// <select> (issue 32). Skip the redraw while the user is inside that control.
function jobListInteracting() { const el = document.activeElement; return !!(el && el.tagName === 'SELECT' && el.closest && el.closest('#jobs')); }
document.addEventListener('focusout', event => {
  const el = event.target;
  if (el && el.tagName === 'SELECT' && el.closest && el.closest('#jobs') && window.__vdJobsDirty) {
    window.__vdJobsDirty = false;
    setTimeout(renderJobs, 0);
  }
}, true);
let token = '', jobs = [], currentPage = 'center';
const collectPages={capture:'capture',download:'download',crawler:'crawler',live:'live',search:'search',follow:'follow'};
const desktopShell=!!window.__VD_DESKTOP__;
function desktopMedia(url){
  if(!desktopShell || !url || url.startsWith('blob:') || url.startsWith('data:')) return url;
  if(/\.(webm|ogv)(\?|$)/i.test(url) || url.includes('/api/quality/webm')) return url;
  return '/api/quality/webm?src='+encodeURIComponent(url);
}
let knownCategories = ['未分类'], workbenchLoaded = false;
let jobRenderLimit = 60;
function markReady() {
  if (document.body) document.body.classList.add('ui-ready');
  const splash = $('appSplash');
  if (splash) setTimeout(() => splash.remove(), 450);
}
setTimeout(markReady, 8000);
let sourceStream = null, region = null, localRegion = null, localObjectUrl = null, savedSource = null;
let session = null, finishing = false, rendering = false;
const video = $('sourceVideo'), preview = $('preview');
const previewCtx = preview.getContext('2d');
const outputCanvas = document.createElement('canvas'), outputCtx = outputCanvas.getContext('2d', {alpha: false});
const statusLabels = {transferring:'手机回放传输中',queued:'排队中',running:'处理中',waiting:'待人工验证',waiting_source:'等待来源',recording:'采集中',processing:'正在保存',done:'已完成',error:'失败',cancelled:'已取消',interrupted:'已中断'};
const html = text => String(text ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const activeStatus = s => ['transferring','queued','running','recording','processing','waiting','waiting_source'].includes(s);
const hardActiveStatus = s => ['transferring','queued','running','recording','processing'].includes(s);
function toast(message, error = false) {
  $('toast').textContent = message; $('toast').classList.toggle('error', error); $('toast').hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => $('toast').hidden = true, error ? 10000 : 5500);
}
async function api(url, {method = 'GET', body, raw = false, timeoutMs} = {}) {
  if (method==='POST' && typeof pickLegacy21==='function' && ['/api/pick-directory','/api/pick-video'].includes(url))return pickLegacy21(url.endsWith('directory')?'folder':'files');
  const headers = {};
  if (method !== 'GET') headers['X-App-Token'] = token;
  else if (token && (url.indexOf('/api/download-center/') === 0 ||
           (url.indexOf('/api/jobs/') === 0 && url.split('?')[0].endsWith('/status')))) {
    headers['X-App-Token'] = token;
  }
  if (body !== undefined && !raw) {headers['Content-Type'] = 'application/json'; body = JSON.stringify(body);}
  const controller = new AbortController();
  const timer = setTimeout(()=>controller.abort(), timeoutMs??(method==='GET'?15000:15000));
  try {
    const response = await fetch(url, {method, headers, body, signal:controller.signal});
    const data = await response.json().catch(e=>{if(e.name==='AbortError')throw e;return {};});
    if (!response.ok) {
      const error = new Error(typeof data.detail === 'string' ? data.detail : response.status===422?'参数不正确，请检查数量、时间和所选内容。':`请求失败（${response.status}），请检查参数。`);
      error.status=response.status;error.code=data.code;error.canDisableBackground=!!data.can_disable_background;throw error;
    }
    return data;
  } catch(e) {
    if(e.status)throw e;
    const error=new Error(e.name==='AbortError'?'本机请求超时，请重试；选择和设置已保留。':'本机服务连接已断开。请点击重连；若地址已失效，请从系统托盘重新打开工作台。');error.connection=true;throw error;
  } finally {clearTimeout(timer);}
}
function bind(id, fn) {$(id).addEventListener('click', async () => {const b=$(id);if(b.dataset.pending==='1')return;b.dataset.pending='1';b.setAttribute('aria-busy','true');try{await fn();}catch(e){toast(e.message,true);}finally{delete b.dataset.pending;b.removeAttribute('aria-busy');}});}
async function busy(button, fn) {
  button.disabled = true; const label = button.textContent; button.textContent = '处理中…';
  try {return await fn();} finally {button.disabled = false; button.textContent = label;}
}
function showCollectPane(name){
  const page=$('page-collect');if(!page)return false;
  page.hidden=false;
  for(const pane of page.querySelectorAll(':scope > #collectPanes > .page'))pane.hidden=pane.id!==`page-${name}`;
  for(const tab of page.querySelectorAll('[data-collect-tab]'))tab.classList.toggle('active',tab.dataset.collectTab===name);
  if(name==='search'&&typeof window.hubShowSearch==='function')window.hubShowSearch();
  if(name==='follow'&&typeof window.hubShowFollow==='function')window.hubShowFollow();
  if(name==='live'&&typeof window.load26==='function')window.load26().catch(e=>toast(e.message,true));
  return true;
}
function goto(page) {
  const collect=collectPages[page];
  const target=collect?'collect':(page==='center'?'center':page);
  currentPage=target;
  document.querySelectorAll('.page').forEach(el => el.hidden = el.id !== `page-${target}`);
  if(collect)showCollectPane(page);
  const parent=collect?'download':({dedup:'library',center:'center'}[page]||page);
  document.querySelectorAll('.nav').forEach(el => el.classList.toggle('active', el.dataset.page === parent));
  const label={live:'采集与发现 · 直播采集',collect:'采集与发现',center:'下载中心',agent:'AI 助手',analysis:'AI 视频分析',subtitles:'字幕截图',settings:'账号与模型',capture:'采集与发现 · 网页录制',download:'采集与发现 · 链接采集',crawler:'采集与发现 · 平台采集',search:'采集与发现 · 搜索与标签',follow:'采集与发现 · 追更与关注',extract:'视频抽帧',dedup:'照片与截图去重',library:'已有素材',hub:'音频与自动化'}[page]||'采集与发现';
  $('breadcrumb').textContent = page === 'center' ? label : '工作空间 / ' + label;
  if (page === 'library') {renderJobs();loadLibraryStats();}
  if (page === 'dedup' && typeof refreshDedup === 'function') refreshDedup().catch(e=>toast(e.message,true));
  if (page === 'hub' && typeof window.hubOnShow === 'function') window.hubOnShow();
  if (page === 'agent' && typeof window.agentOnShow === 'function') window.agentOnShow();
  if (typeof onWorkflowPage==='function') onWorkflowPage(page);
  window.scrollTo(0,0);
}
document.querySelectorAll('[data-page]').forEach(el => el.addEventListener('click', () => goto(el.dataset.page)));
document.querySelectorAll('[data-goto]').forEach(el => el.addEventListener('click', () => goto(el.dataset.goto)));
document.querySelectorAll('[data-collect-tab]').forEach(el => el.addEventListener('click', () => goto(el.dataset.collectTab)));
async function refresh() {
  const state = await api('/api/state');if(state.application!=='video-desk')throw new Error('此地址已失效，请从系统托盘重新打开映格工作台。'); token = state.token; jobs = state.jobs;
  const persist = state.runtime && state.runtime.persistence;
  if (persist && persist.ok === false && persist.message && persist.message !== window.__vdPersistWarn) { window.__vdPersistWarn = persist.message; toast('任务记录未能保存：' + persist.message, true); }
  if (persist && persist.ok !== false) window.__vdPersistWarn = '';
  if(typeof window!=='undefined'&&typeof CustomEvent!=='undefined')window.dispatchEvent(new CustomEvent('video-desk-state',{detail:state}));
  $('connectionText').textContent='本地服务已连接';$('connectionBadge').classList.remove('disconnected');
  if (!$('output').value) $('output').value = state.settings.output;
  $('jobCount').textContent = jobs.length;
  if (currentPage === 'library') {if(!jobListInteracting())renderJobs();else window.__vdJobsDirty=true;loadLibraryStats();fillEnhanceJobs();if(!workbenchLoaded)loadWorkbench().catch(e=>toast(e.message,true));}
  if ($('youtubeStatus') && state.youtube) $('youtubeStatus').textContent=state.youtube.ready?'YouTube 组件已就绪':'YouTube 需 Node.js 22+ 与 yt-dlp[default]';
  if ($('engineStatus') && state.engines) $('engineStatus').textContent = state.engines.mediacrawler ? '双引擎已安装' : 'MediaCrawler 环境待安装';
  if (currentPage === 'dedup' && typeof refreshDedup === 'function') {
    try {await refreshDedup();}
    catch (error) {$('dedupStatus').textContent = '去重结果读取失败：' + error.message;}
  }
  markReady();
  return state;
}
bind('pickDir', () => busy($('pickDir'), async () => {const result = await api('/api/pick-directory', {method:'POST'}); if (result.path) {$('output').value = result.path; await saveDirectory();}}));
async function saveDirectory() {await api('/api/settings', {method:'POST',body:{output:$('output').value}}); toast('保存位置已更新');}
bind('saveDir', saveDirectory);

// Draw the selection over the preview only. Saved frames never contain the overlay.
function drawSelection(ctx, crop, width, height) {
  if (!crop) return;
  const [x,y,w,h] = crop.map((v,i) => v * (i % 2 ? height : width));
  ctx.fillStyle = '#07161977';
  ctx.fillRect(0,0,width,y); ctx.fillRect(0,y+h,width,height-y-h);
  ctx.fillRect(0,y,x,h); ctx.fillRect(x+w,y,width-x-w,h);
  ctx.strokeStyle = '#78ddbf'; ctx.lineWidth = Math.max(2, width / 500); ctx.strokeRect(x,y,w,h);
}
function makeCrop(canvas, getRegion, setRegion, draw, isLocked = () => false) {
  let start = null;
  function point(event) {
    const box = canvas.getBoundingClientRect();
    // object-fit:contain may add letterboxing inside the canvas element.
    const scale = Math.min(box.width / canvas.width, box.height / canvas.height);
    const w = canvas.width * scale, h = canvas.height * scale;
    return [Math.max(0,Math.min(1,(event.clientX-box.left-(box.width-w)/2)/w)),
            Math.max(0,Math.min(1,(event.clientY-box.top-(box.height-h)/2)/h))];
  }
  canvas.addEventListener('pointerdown', event => {
    if (isLocked()) return;
    start = point(event); canvas.setPointerCapture(event.pointerId); event.preventDefault();
  });
  canvas.addEventListener('pointermove', event => {
    if (!start) return;
    const end = point(event); setRegion([Math.min(start[0],end[0]),Math.min(start[1],end[1]),Math.abs(start[0]-end[0]),Math.abs(start[1]-end[1])]); draw();
  });
  function finish() {if (!start) return; start = null; const c = getRegion(); if (!c || c[2]<.01 || c[3]<.01) setRegion(null); draw();}
  canvas.addEventListener('pointerup', finish); canvas.addEventListener('pointercancel', finish);
}
function drawOutput() {
  if (!video.videoWidth) return false;
  const [x,y,w,h] = region || [0,0,1,1];
  const width = Math.max(2,Math.round(w * video.videoWidth)), height = Math.max(2,Math.round(h * video.videoHeight));
  if (outputCanvas.width !== width || outputCanvas.height !== height) {outputCanvas.width = width; outputCanvas.height = height;}
  outputCtx.drawImage(video, x*video.videoWidth,y*video.videoHeight,w*video.videoWidth,h*video.videoHeight,0,0,width,height);
  return true;
}
function drawPreview() {
  if (!video.videoWidth) return;
  if (preview.width !== video.videoWidth || preview.height !== video.videoHeight) {preview.width=video.videoWidth;preview.height=video.videoHeight;}
  previewCtx.drawImage(video,0,0,preview.width,preview.height);
  drawSelection(previewCtx,region,preview.width,preview.height);
  const crop = region || [0,0,1,1];
  $('resolution').textContent = `${video.videoWidth} × ${video.videoHeight} · 保存区域 ${Math.round(crop[2]*video.videoWidth)} × ${Math.round(crop[3]*video.videoHeight)}`;
}
function startRender() {
  if (rendering) return; rendering = true;
  // Keep an explicit timer for the recorder, independent from animation frames.
  const timer = setInterval(() => {if (!sourceStream) {clearInterval(timer);rendering=false;return;} drawOutput();drawPreview();}, 1000/30);
}
makeCrop(preview,()=>region,c=>region=c,drawPreview,()=>!!session);
function updateSourceButtons() {
  const ready = !!sourceStream;
  $('selectSource').disabled = !!session; $('replaceSource').disabled = !ready || !!session;
  $('resetCrop').disabled = !ready || !!session; $('releaseSource').disabled = !ready || !!session;
  $('startCapture').disabled = !ready || !!session;
}
async function selectSource() {
  if (session) throw new Error('请先停止并保存当前采集。');
  if (!navigator.mediaDevices?.getDisplayMedia) throw new Error('请在最新版 Chrome / Edge 中打开本机地址，以使用标签页共享。');
  const stream = await navigator.mediaDevices.getDisplayMedia({video:{frameRate:{ideal:30,max:60}},audio:true,
    selfBrowserSurface:'exclude',surfaceSwitching:'include',systemAudio:'include'});
  if (sourceStream) sourceStream.getTracks().forEach(t=>t.stop());
  sourceStream=stream;region=null;video.srcObject=stream;await video.play();
  $('previewEmpty').hidden=true;preview.hidden=false;
  $('captureBadge').textContent='来源已连接';$('captureBadge').className='badge';
  $('audioState').textContent=stream.getAudioTracks().length?'标签页':'无音轨';
  stream.getVideoTracks()[0].addEventListener('ended', async () => {
    if (sourceStream!==stream) return;
    if (session && !finishing) {toast('来源共享已停止，正在保存已采集素材。');await stopCapture().catch(e=>toast(e.message,true));}
    sourceStream=null;video.srcObject=null;preview.hidden=true;$('previewEmpty').hidden=false;updateSourceButtons();
  });
  startRender();updateSourceButtons();
}
bind('selectSource',selectSource);bind('replaceSource',selectSource);
bind('resetCrop',()=>{region=null;drawPreview();});
bind('releaseSource',()=>{if(session) return;sourceStream?.getTracks().forEach(t=>t.stop());sourceStream=null;video.srcObject=null;preview.hidden=true;$('previewEmpty').hidden=false;$('resolution').textContent='尚未连接画面';$('audioState').textContent='—';$('captureBadge').textContent='等待选择来源';updateSourceButtons();});
function frequency() {
  const value=Number($('shotValue').value),mode=$('shotMode').value;
  if (!(value>0) || (mode==='fps' && value>10) || (mode==='seconds' && value<.1)) throw new Error('实时截图支持每秒最多 10 张，或最短每 0.1 秒一张。');
  return mode==='fps'?1/value:value;
}
function frequencyHelp() {$('frequencyHelp').textContent=$('shotMode').value==='fps'?`每秒保存 ${$('shotValue').value} 张图片`:`每 ${$('shotValue').value} 秒保存 1 张图片`;}
$('shotMode').addEventListener('change',frequencyHelp);$('shotValue').addEventListener('input',frequencyHelp);
function elapsed(s=session) {return s?(performance.now()-s.start-s.pauseTotal-(s.paused?performance.now()-s.pauseAt:0))/1000:0;}
function clock(seconds) {return `${String(Math.floor(seconds/60)).padStart(2,'0')}:${String(Math.floor(seconds%60)).padStart(2,'0')}`;}
async function reliableUpload(url, blob) {
  let last;
  for (let attempt=0;attempt<3;attempt++) {
    try {return await api(url,{method:'POST',body:blob,raw:true});}
    catch(e) {last=e;if(attempt<2) await new Promise(r=>setTimeout(r,500*(attempt+1)));}
  }
  throw last;
}
function enqueueUpload(s,url,blob,onSuccess) {
  s.pending++;
  s.chain=s.chain.then(async()=>{
    try {await reliableUpload(url,blob);onSuccess?.();}
    catch(e) {s.failed.push({url,blob,onSuccess});toast('素材上传失败，数据暂存于网页内存，请保持网页打开，停止后点击重试。',true);}
    finally {s.pending--;}
  });
}
async function takeShot(s) {
  if (!s || s.shotBusy || s.paused || finishing || s.shots>=s.limit) return;
  s.shotBusy=true;
  try {
    drawOutput();const seconds=elapsed(s),index=s.shots++;
    const blob=await new Promise(resolve=>outputCanvas.toBlob(resolve,'image/jpeg',.91));
    if (!blob) throw new Error('截图失败');
    enqueueUpload(s,`/api/capture/${s.id}/shot?index=${index}&seconds=${seconds.toFixed(3)}`,blob,()=>{$('shotCount').textContent=++s.saved;});
  } catch(e) {toast(e.message,true);} finally {s.shotBusy=false;}
}
function lockCaptureFields(locked) {document.querySelectorAll('.controls-panel input,.controls-panel select').forEach(e=>e.disabled=locked);updateSourceButtons();}
async function startCapture() {
  if (!sourceStream || session) return;
  if (!$('recordVideo').checked && !$('takeShots').checked) throw new Error('请至少选择录制视频或定时截图。');
  const interval=frequency(),duration=Number($('stopAfter').value),limit=Number($('shotLimit').value);
  if (!Number.isInteger(limit)||limit<1||limit>100000||!Number.isFinite(duration)||duration<0||duration>86400) throw new Error('请检查自动停止时间与截图上限。');
  const shouldRecord=$('recordVideo').checked;
  if (shouldRecord && !window.MediaRecorder) throw new Error('此浏览器不支持录制，请改用最新版 Chrome / Edge。');
  drawOutput();
  const result=await api('/api/capture',{method:'POST',body:{title:$('captureTitle').value||'网页采集',source:$('sourceUrl').value,
    output:$('output').value,options:{crop:region,interval,record:shouldRecord,shots:$('takeShots').checked,audio:sourceStream.getAudioTracks().length>0}}});
  const s={id:result.id,start:performance.now(),pauseTotal:0,pauseAt:0,paused:false,interval,duration,limit,shots:0,saved:0,
    chunks:0,chain:Promise.resolve(),failed:[],pending:0,takeShots:$('takeShots').checked,nextShot:0,mp4:$('convertMp4').checked};
  session=s;finishing=false;$('shotCount').textContent='0';
  try {
    if (shouldRecord) {
      s.canvasStream=outputCanvas.captureStream(30);
      s.recordStream=new MediaStream([...s.canvasStream.getVideoTracks(),...sourceStream.getAudioTracks()]);
      const mime=['video/webm;codecs=vp9,opus','video/webm;codecs=vp8,opus','video/webm'].find(t=>MediaRecorder.isTypeSupported(t));
      if (!mime) throw new Error('当前浏览器没有可用的 WebM 录制编码器。');
      s.recorder=new MediaRecorder(s.recordStream,{mimeType:mime,videoBitsPerSecond:5000000});
      s.recorder.ondataavailable=event=>{if(event.data.size) {const index=s.chunks++;enqueueUpload(s,`/api/capture/${s.id}/chunk?index=${index}`,event.data);}};
      s.recorder.onerror=()=>{toast('录制器遇到错误，正在保存已取得的素材。',true);stopCapture().catch(e=>toast(e.message,true));};
      s.recorder.start(2000);
    }
    s.timer=setInterval(()=>{
      const seconds=elapsed(s);$('elapsed').textContent=clock(seconds);
      if (!s.paused && s.takeShots && seconds>=s.nextShot && !s.shotBusy) {s.nextShot=seconds+s.interval;takeShot(s);}
      if (s.duration>0 && seconds>=s.duration && !finishing) stopCapture().catch(e=>toast(e.message,true));
    },40);
    $('captureBadge').textContent='● 正在采集';$('captureBadge').className='badge recording';
    $('pauseCapture').disabled=false;$('stopCapture').disabled=false;lockCaptureFields(true);
    toast(sourceStream.getAudioTracks().length?'采集已开始，画面与标签页声音会一起保存。':'采集已开始。当前没有音轨；需要解说声音时请重新共享并勾选音频。');
  } catch(e) {await stopCapture().catch(()=>{});throw e;}
}
bind('startCapture',()=>busy($('startCapture'),startCapture).finally(updateSourceButtons));
bind('pauseCapture',()=>{
  const s=session;if(!s||finishing) return;
  if (!s.paused) {s.paused=true;s.pauseAt=performance.now();if(s.recorder?.state==='recording') s.recorder.pause();$('pauseCapture').textContent='继续采集';$('captureBadge').textContent='已暂停 · 可手动验证';}
  else {s.pauseTotal+=performance.now()-s.pauseAt;s.paused=false;if(s.recorder?.state==='paused') s.recorder.resume();$('pauseCapture').textContent='暂停采集';$('captureBadge').textContent='● 正在采集';}
});
async function stopCapture() {
  const s=session;if(!s||finishing) return;finishing=true;
  clearInterval(s.timer);$('pauseCapture').disabled=true;$('stopCapture').disabled=true;$('captureBadge').textContent='正在保存素材…';
  if (s.recorder && s.recorder.state!=='inactive') {
    await new Promise(resolve=>{s.recorder.addEventListener('stop',resolve,{once:true});s.recorder.stop();});
  }
  while(s.shotBusy) await new Promise(resolve=>setTimeout(resolve,30));
  s.canvasStream?.getTracks().forEach(t=>t.stop());
  await s.chain;
  if (s.failed.length) {$('retryUploads').hidden=false;throw new Error(`有 ${s.failed.length} 份素材上传失败，请点击重试。不要关闭页面。`);}
  await finalizeCapture(s);
}
async function finalizeCapture(s) {
  try {await api(`/api/capture/${s.id}/finish`,{method:'POST',body:{chunks:s.chunks,mp4:s.mp4,audio:s.mp4}});}
  catch(e) {$('retryUploads').hidden=false;throw e;}
  session=null;finishing=false;$('retryUploads').hidden=true;
  $('pauseCapture').textContent='暂停采集';$('captureBadge').textContent='已提交保存';$('captureBadge').className='badge';
  lockCaptureFields(false);await refresh();toast('采集已提交保存。到素材与任务查看处理结果。');
}
bind('stopCapture',stopCapture);
bind('retryUploads',()=>busy($('retryUploads'),async()=>{
  const s=session;if(!s) return;
  const failed=s.failed.splice(0);
  for (const entry of failed) enqueueUpload(s,entry.url,entry.blob,entry.onSuccess);
  await s.chain;
  if(s.failed.length) throw new Error('仍有素材上传失败，请检查本机服务后再次重试。');
  await finalizeCapture(s);
}));
window.addEventListener('beforeunload',event=>{if(session) {event.preventDefault();event.returnValue='';}});
document.addEventListener('visibilitychange',()=>{$('visibilityWarning').hidden=!document.hidden||!session;if(document.hidden&&session&&!session.paused) toast('请将采集工作台保持可见，避免浏览器降低采集频率。',true);});

function frameSettings(prefix='') {
  return {mode:$(prefix+'frameMode').value,value:Number($(prefix+'frameValue').value),crop:localRegion,
    start:Number($('frameStart').value),duration:Number($('frameDuration').value),limit:Number($('frameLimit').value),audio:$('extractAudio').checked};
}
function collectSwitch(id){return $(id)?.dataset.value==='yes';}
function collectFrameOptions(){
  return {mode:$('downloadFrameMode').value,value:Number($('downloadFrameValue').value)||3,
    start:Number($('downloadFrameStart').value)||0,duration:Number($('downloadFrameDuration').value)||0,
    limit:Number($('downloadFrameLimit').value)||2000,audio:$('downloadFrameAudio').checked};
}
function syncCollectSwitches(){
  if(!$('collectExtractSwitch'))return;
  const extract=collectSwitch('collectExtractSwitch');
  const noVideo=extract&&collectSwitch('collectNoVideoSwitch');
  for(const [id,on] of [['collectExtractSwitch',extract],['collectNoVideoSwitch',noVideo]]){
    const button=$(id);if(!button)continue;button.classList.toggle('on',on);button.setAttribute('aria-checked',on?'true':'false');
  }
  $('collectFrameSettings').hidden=!extract;
  $('collectNoVideoRow').classList.toggle('is-disabled',!extract);
  const noVideoButton=$('collectNoVideoSwitch');if(noVideoButton)noVideoButton.disabled=!extract;
  $('downloadBtn').textContent=!extract?'↓ 添加到下载队列':noVideo?'▦ 添加到直接抽帧队列':'↓ 下载并抽帧';
  $('collectModeNote').textContent=!extract?'当前只保存视频；需要图片时把“是否抽帧”打开。':noVideo?'只保留图片，不保存原视频。':'先保存原视频，再按下方频率抽帧。';
}
for(const id of ['collectExtractSwitch','collectNoVideoSwitch']){
  const button=$(id);if(!button)continue;
  button.addEventListener('click',()=>{
    if(button.disabled)return;
    const next=button.dataset.value!=='yes';button.dataset.value=next?'yes':'no';
    if(id==='collectExtractSwitch'&&!next){const no=$('collectNoVideoSwitch');if(no)no.dataset.value='no';}
    syncCollectSwitches();
  });
}
syncCollectSwitches();
bind('downloadBtn',()=>busy($('downloadBtn'),async()=>{
  const urls=$('downloadUrls').value.split('\n').map(x=>x.trim()).filter(Boolean);
  if(!urls.length)throw new Error('请先粘贴视频链接');
  const extract=collectSwitch('collectExtractSwitch'),noVideo=extract&&collectSwitch('collectNoVideoSwitch');
  const result=await api('/api/download',{method:'POST',body:{urls,output:$('output').value,login:$('useLogin').checked,
    cookie_id:$('downloadCookie')?.value||'',max_height:Number($('downloadHeight')?.value)||0,
    extract:extract&&!noVideo,frames_only:noVideo,frames:extract?collectFrameOptions():null}});
  toast(`已添加 ${result.ids.length} 个${noVideo?'直接抽帧':extract?'下载并抽帧':'下载'}任务`);await refresh();goto('library');
}));
async function openLogin(url,button) {
  if (!url) throw new Error('请先填写要登录或打开的视频链接');
  if (button?.dataset.pending==='1') return;
  if (button) {button.dataset.pending='1';button.disabled=true;}
  const old=button?.textContent;
  if (button) button.textContent='正在打开登录窗口…';
  try {
    const result=await api('/api/browser/open',{method:'POST',body:{url},timeoutMs:45000});
    toast(result.message || '登录窗口已打开，请完成验证后返回。');
  } catch(e) {
    toast(e.connection?'登录窗口打开超时。请检查网络，或点“打开搜索页”再试一次。':e.message,true);
  } finally {
    if (button) {delete button.dataset.pending;button.disabled=false;if(old)button.textContent=old;}
  }
}
document.querySelectorAll('.login-btn').forEach(button=>button.addEventListener('click',()=>openLogin(button.dataset.url,button)));
bind('openFirstUrl',()=>openLogin($('downloadUrls').value.split('\n').find(x=>x.trim())||'', $('openFirstUrl')));

const localVideo=$('localVideo'),localCanvas=$('localCrop'),localCtx=localCanvas.getContext('2d');
let localFrame=null;
function updateExtractMode() {
  const mode=$('extractMode').value;
  for(const [id,value] of [['extractLocalPanel','local'],['extractUploadPanel','upload'],['extractSavedPanel','saved']]){const panel=$(id);if(panel)panel.hidden=mode!==value;}
  localVideo.pause();localVideo.hidden=true;$('localCropWrap').hidden=true;localRegion=null;localFrame=null;
  $('extractSource').hidden=false;
  $('extractBtn').textContent=mode==='upload'?'▦ 导入并抽帧':'▦ 直接抽帧';
  document.querySelectorAll('#extractSourceCapsules .capsule').forEach(button=>button.classList.toggle('active',button.dataset.extractSource===mode));
  if(mode==='saved'&&savedSource){localVideo.hidden=false;localVideo.src=desktopMedia(`/api/jobs/${savedSource.id}/files/${savedSource.file.split('/').map(encodeURIComponent).join('/')}`);}
}
$('extractMode').addEventListener('change',updateExtractMode);
document.querySelectorAll('#extractSourceCapsules .capsule').forEach(button=>button.addEventListener('click',()=>{$('extractMode').value=button.dataset.extractSource;updateExtractMode();}));
$('localVideoPath').addEventListener('input',()=>{localRegion=null;localFrame=null;localVideo.pause();localVideo.hidden=true;$('localCropWrap').hidden=true;});
async function previewLocalPath() {
  const result=await api('/api/local-video/preview',{method:'POST',body:{path:$('localVideoPath').value}});
  if(localObjectUrl){URL.revokeObjectURL(localObjectUrl);localObjectUrl=null;}
  localRegion=null;localFrame=null;localVideo.src=desktopMedia(result.url);localVideo.hidden=false;
  $('extractSource').textContent='已直接加载原视频，可拖动画面框选区域。不会在素材目录保存视频副本。';
}
bind('previewLocalPath',()=>busy($('previewLocalPath'),()=>typeof previewSelected21==='function'?previewSelected21():previewLocalPath()));
bind('pickVideo',()=>busy($('pickVideo'),async()=>{const result=await api('/api/pick-video',{method:'POST'});if(result.path){$('localVideoPath').value=result.path;await previewLocalPath();}}));
function drawLocal() {
  if(!localFrame) return;
  localCtx.clearRect(0,0,localCanvas.width,localCanvas.height);localCtx.drawImage(localFrame,0,0);drawSelection(localCtx,localRegion,localCanvas.width,localCanvas.height);
}
function grabLocal() {
  if(!localVideo.videoWidth) return;
  localCanvas.width=localVideo.videoWidth;localCanvas.height=localVideo.videoHeight;
  localFrame=document.createElement('canvas');localFrame.width=localCanvas.width;localFrame.height=localCanvas.height;
  localFrame.getContext('2d').drawImage(localVideo,0,0);drawLocal();$('localCropWrap').hidden=false;
}
makeCrop(localCanvas,()=>localRegion,c=>localRegion=c,drawLocal);
localVideo.addEventListener('loadeddata',grabLocal);localVideo.addEventListener('seeked',grabLocal);
$('videoFile').addEventListener('change',()=>{
  const file=$('videoFile').files[0];if(!file) return;
  if(localObjectUrl) URL.revokeObjectURL(localObjectUrl);
  savedSource=null;localRegion=null;localFrame=null;localObjectUrl=URL.createObjectURL(file);localVideo.src=localObjectUrl;localVideo.hidden=false;
  $('fileLabel').textContent=file.name;$('extractSource').textContent='已选择本地文件，点击开始后导入并抽帧。';
});
bind('resetLocalCrop',()=>{localRegion=null;drawLocal();});
bind('extractBtn',()=>busy($('extractBtn'),async()=>{
  if($('extractMode').value==='local' && typeof submitLocalBatch==='function' && localSources.length){await submitLocalBatch('rules');return;}
  const opts=frameSettings();
  const mode=$('extractMode').value;
  if(mode==='local')await api('/api/extract-local',{method:'POST',body:{path:$('localVideoPath').value,output:$('output').value,frames:opts}});
  else if (mode==='saved'&&savedSource) await api(`/api/jobs/${savedSource.id}/extract`,{method:'POST',body:{file:savedSource.file,output:$('output').value,frames:opts}});
  else {
    const file=$('videoFile').files[0];if(!file) throw new Error('请先选择一个视频文件。');
    const data=new FormData();data.append('file',file);data.append('options',JSON.stringify(opts));data.append('output',$('output').value);
    await api('/api/extract',{method:'POST',body:data,raw:true});
  }
  await refresh();goto('library');toast('抽帧任务已加入队列');
}));
function useSavedVideo(jid,name) {
  savedSource={id:jid,file:name};localRegion=null;localFrame=null;
  $('extractMode').querySelector('[value="saved"]').disabled=false;$('extractMode').value='saved';updateExtractMode();$('savedVideoName').textContent=name;
  if(localObjectUrl) {URL.revokeObjectURL(localObjectUrl);localObjectUrl=null;}
  localVideo.src=desktopMedia(`/api/jobs/${jid}/files/${name.split('/').map(encodeURIComponent).join('/')}`);localVideo.hidden=false;
  $('videoFile').value='';$('fileLabel').textContent=name;$('extractSource').textContent='将直接处理已保存的视频，无需重复导入。';
  $('filesDialog').close();goto('extract');
}
function libraryClock(seconds){
  seconds=Math.max(0,Math.round(Number(seconds)||0));const h=Math.floor(seconds/3600),m=Math.floor(seconds%3600/60),s=seconds%60;
  return h?`${h}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`:`${m}:${String(s).padStart(2,'0')}`;
}
async function loadLibraryStats(){
  if(!$('libraryStats'))return;
  try{
    const data=await api('/api/library/stats',{timeoutMs:15000});
    if(!data.packages){$('libraryStats').textContent='索引尚未建立。点击“重建索引”扫描已完成的 AI 包。';return;}
    const when=data.updated?localStamp(data.updated):'—';
    $('libraryStats').innerHTML=`<span class="library-stats-line"><span><b>${data.packages}</b> 个 AI 包</span><span><b>${data.segments}</b> 条片段</span><span>台词 <b>${data.transcript}</b> · 画面文字 <b>${data.ocr}</b></span><span>索引 ${when}</span><span>${(data.size/1024/1024).toFixed(1)} MB</span></span>`;
  }catch(err){$('libraryStats').textContent='索引统计暂时不可用：'+err.message;}
}
function renderLibraryResults(data){
  const box=$('libraryResults');if(!box)return;
  if(!data.items||!data.items.length){box.innerHTML=`<p class="library-empty">没有找到“${html(data.query)}”。可以换一个更短的词，或先重建索引。</p>`;return;}
  box.innerHTML=data.items.map(item=>`<article class="library-hit"><div class="library-hit-head"><strong>${html(item.title)}</strong><span class="badge">${item.kind==='ocr'?'画面文字':'口述'} · ${libraryClock(item.start)}</span></div><p>${html(item.text)}</p><div class="library-hit-meta"><span>${html(item.visual_id||'')} ${html(item.directory||'')}</span><button class="text-btn" data-library-job="${html(item.job_id||'')}">打开所在目录 ↗</button></div></article>`).join('')+`<p class="mini-note">由 ${data.engine==='fts'?'全文索引':'兼容检索'} 返回 ${data.count} 条；时间均为原片时间。</p>`;
}
async function searchLibrary(){
  const query=$('libraryQuery').value.trim();if(!query){toast('请输入要查找的词',true);return;}
  const kind=$('libraryKind').value;
  const data=await api(`/api/library/search?q=${encodeURIComponent(query)}&limit=30&kind=${encodeURIComponent(kind)}`,{timeoutMs:20000});
  renderLibraryResults(data);await loadLibraryStats();
}

async function loadWorkbench(){
  const [settings,cats]=await Promise.all([api('/api/workbench/settings'),api('/api/workbench/categories')]);
  knownCategories=(cats.categories&&cats.categories.length)?cats.categories:['未分类'];
  if(!knownCategories.includes('未分类'))knownCategories.unshift('未分类');
  $('categoryRules').value=knownCategories.filter(c=>c!=='未分类').join('\n');
  $('backupRoot').value=settings.backup_root||'';
  if($('backupAfterDone')) $('backupAfterDone').checked=!!settings.backup_after_done;
  renderCategoryFilter();
  workbenchLoaded=true;
}
function renderCategoryFilter(){
  const select=$('categoryFilter');if(!select)return;
  const keep=select.value;
  select.innerHTML='<option value="">全部分类</option>'+knownCategories.map(c=>`<option value="${html(c)}">${html(c)}</option>`).join('');
  select.value=keep;
}
function fillEnhanceJobs(){
  const select=$('enhanceJob');if(!select)return;
  const keep=select.value;
  const usable=jobs.filter(j=>j.kind!=='backup');
  select.innerHTML='<option value="">请选择素材任务</option>'+usable.map(j=>`<option value="${j.id}">${html(j.title||j.id)} · ${html(j.category||'未分类')}</option>`).join('');
  select.value=keep;
}
async function saveCategoryRules(){
  const names=$('categoryRules').value.split(/\n|,/).map(x=>x.trim()).filter(Boolean);
  await api('/api/workbench/settings',{method:'POST',body:{categories:names}});
  await loadWorkbench();renderJobs();toast('分类已保存；可在每个任务右侧给素材选分类');
}
async function saveBackupRoot(){
  const root=$('backupRoot').value.trim();if(!root){toast('请填写备份目录，例如 K:\\VideoDesk备份',true);return;}
  await api('/api/workbench/settings',{method:'POST',body:{backup_root:root,backup_after_done:$('backupAfterDone')?.checked||false}});
  toast('备份目录已保存');await loadWorkbench();
}
async function backupDone(){
  const root=$('backupRoot').value.trim();
  const data=await api('/api/workbench/backup',{method:'POST',timeoutMs:60000,body:{all_done:true,target:root}});
  toast(`已建立备份任务：${data.count} 个已完成任务 → ${data.target}`);await refresh();
}
async function buildEnhance(){
  const jid=$('enhanceJob').value;
  if(!jid){toast('请先选择一个素材任务',true);return;}
  const body={job_id:jid,file:$('enhanceFile').value.trim(),
    width:Number($('enhanceWidth').value)||0,height:Number($('enhanceHeight').value)||0,
    fps:Number($('enhanceFps').value)||0,bitrate:$('enhanceBitrate').value.trim(),
    schedule_at:$('enhanceSchedule').value||''};
  if(!body.width&&!body.height&&!body.fps&&!body.bitrate){toast('请至少填写宽、高、帧率或码率中的一项',true);return;}
  const data=await api('/api/enhance',{method:'POST',timeoutMs:60000,body});
  toast(data.message||'已建立增强任务');await refresh();
}
function shortJobTitle(title){const value=String(title||'');const match=value.match(/\bp\d{1,4}\b\s+(.+)$/i);return (match&&match[1])?match[1].trim():value;}
function renderJobs() {  $('totalJobs').textContent=jobs.length;$('doneJobs').textContent=jobs.filter(j=>j.status==='done').length;
  $('totalFrames').textContent=jobs.reduce((n,j)=>n+(j.frames||0),0);
  const filter=$('jobFilter').value;
  const category=$('categoryFilter')?.value||'';
  const visible=jobs.filter(j=>($('showCleaned')?.checked||(!j.materials_deleted&&!j.superseded_by))&&(!category||(j.category||'未分类')===category)&&(filter==='all'||(filter==='active'?activeStatus(j.status):filter==='error'?['error','interrupted','cancelled'].includes(j.status):j.status===filter)));
  if($('cleanupBar'))$('cleanupBar').hidden=!visible.length;
  if(!visible.length) {$('jobs').innerHTML='<div class="jobs-empty"><strong>这里，准备装下你的灵感。</strong>从网页采集、链接下载或导入视频开始，素材会出现在这里。</div>';return;}
  const page=visible.slice(0,jobRenderLimit);
  $('jobs').innerHTML=page.map(j=>`<article class="job" id="job-${j.id}"><div class="job-icon">${{download:'↓',capture:'◉',extract:'▦',crawler:'◈',collect:'⌕',dedup:'▧',stream:'⇣'}[j.kind]||'▤'}</div><div><div class="job-title">${html(shortJobTitle(j.title))}</div><p class="job-message">${html(j.message)}</p>${jobProgress(j)}<div class="job-meta">${localStamp(j.created)} · ${j.frames||0} 张图片<br>${html(j.directory)}</div></div><div class="job-actions"><span class="status ${html(j.status)}">${j.status==='waiting'&&j.kind==='translation'?'待检查字幕':j.status==='waiting'&&j.kind==='live-recording'?'重连中':statusLabels[j.status]||html(j.status)}</span><button class="text-btn" data-action="folder" data-id="${j.id}">打开目录</button><button class="text-btn" data-action="files" data-id="${j.id}">查看素材</button><select class="text-btn" data-action="category" data-id="${j.id}" aria-label="素材分类">${knownCategories.map(c=>`<option value="${html(c)}" ${((j.category||'未分类')===c)?'selected':''}>${html(c)}</option>`).join('')}</select>${j.status==='done'&&j.kind!=='backup'?`<button class="text-btn" data-action="backup" data-id="${j.id}">备份到目标盘</button>`:''}${j.kind==='dedup'?`<button class="text-btn" data-action="dedup" data-id="${j.id}">查看去重结果</button>`:!activeStatus(j.status)&&j.frames?`<button class="text-btn" data-action="dedup-source" data-id="${j.id}">图片去重</button>`:''}${j.kind==='batch'&&j.counts&&j.counts.error?`<button class="text-btn" data-action="retry-failed" data-id="${j.id}">重试失败项</button>`:''}${['waiting','waiting_source'].includes(j.status)&&j.kind!=='live-recording'?`${j.status==='waiting'&&['collect','crawler'].includes(j.kind)?`<button class="subtle" data-action="verify" data-id="${j.id}">打开验证窗口</button>`:''}<button class="subtle" data-action="resume" data-id="${j.id}">${j.kind==='translation'?'检查双语字幕':j.status==='waiting'&&['collect','crawler'].includes(j.kind)?'我已完成验证，继续':'重新接管 / 继续'}</button>`:''}${activeStatus(j.status)&&!['recording','transferring'].includes(j.status)?`<button class="text-btn" data-action="cancel" data-id="${j.id}">取消</button>`:''}</div></article>`).join('')+(visible.length>page.length?`<div class="jobs-more"><span>已显示 ${page.length} / ${visible.length} 条</span><button class="subtle" data-jobs-more>继续显示</button></div>`:`<div class="jobs-count-line">共 ${visible.length} 条任务</div>`);
}
const isVideo=name=>/\.(mp4|webm|mkv|mov|avi|flv|m4v|ts)$/i.test(name);
const isImage=name=>/\.(png|jpe?g|webp|bmp|tiff?)$/i.test(name);
function openImagePreview(url,name){
  const dialog=$('imagePreviewDialog'),image=$('imagePreviewImage');
  if(!dialog||!image)return;
  $('imagePreviewTitle').textContent=name||'图片预览';
  image.src=url;
  $('imagePreviewOpen').href=url;
  if(!dialog.open)dialog.showModal();
}
if($('imagePreviewClose'))bind('imagePreviewClose',()=>$('imagePreviewDialog').close());
if($('imagePreviewDialog'))$('imagePreviewDialog').addEventListener('click',event=>{if(event.target===$('imagePreviewDialog'))$('imagePreviewDialog').close();});
async function showFiles(jid) {
  await refresh();const j=jobs.find(j=>j.id===jid);if(!j) return;
  $('filesTitle').textContent=j.title;
  const files=j.files||[];
  $('filesList').innerHTML=files.length?files.slice(0,350).map(f=>{
    const href=`/api/jobs/${jid}/files/${f.name.split('/').map(encodeURIComponent).join('/')}`;
    return `<div class="file-row">${isImage(f.name)?`<img loading="lazy" class="file-thumb" src="${href}?w=160" data-preview-url="${href}" data-preview-name="${html(f.name)}" alt="${html(f.name)} 预览" title="左键单击查看大图" tabindex="0">`:''}<div><a href="${href}" target="_blank" rel="noopener">${html(f.name)}</a><small>${(f.size/1024/1024).toFixed(2)} MB</small></div>${isVideo(f.name)?`<button class="subtle" data-extract-id="${jid}" data-file="${html(f.name)}">用此视频抽帧</button>`:''}${(isVideo(f.name)||isImage(f.name))?`<button class="subtle" data-quick-id="${jid}" data-quick-file="${html(f.name)}">快速修改</button>`:''}<a download href="${href}">保存</a></div>`;
  }).join('')+(files.length>350?'<p class="mini-note">仅显示前 350 个文件，其余请打开本机素材目录。</p>':''):'<p class="mini-note">暂时没有可展示文件。任务完成或取消后将更新，也可直接打开本机目录。</p>';
  if(!$('filesDialog').open) $('filesDialog').showModal();
}
$('jobs').addEventListener('click',event=>{
  const more=event.target.closest('[data-jobs-more]');if(more){jobRenderLimit+=80;renderJobs();return;}
  const b=event.target.closest('button[data-action]');if(!b) return;
  const handlers={dedup:()=>openDedup(b.dataset.id),'dedup-source':async()=>{await refresh();$('dedupSourceJob').value=b.dataset.id;$('dedupSource').disabled=true;goto('dedup');},folder:()=>api(`/api/jobs/${b.dataset.id}/open-folder`,{method:'POST'}),files:()=>showFiles(b.dataset.id),verify:async()=>{const job=jobs.find(j=>j.id===b.dataset.id);const url=job?.kind==='crawler'?`/api/jobs/${b.dataset.id}/verify`:'/api/collect/verify';const data=await api(url,{method:'POST',timeoutMs:30000});toast(data.message||'已把验证窗口切到前台');},resume:async()=>{const job=jobs.find(j=>j.id===b.dataset.id);if(job?.kind==='translation'&&job.status==='waiting'){toast('英文视频转中文已移至外部工作台，请在那里继续。',true);return;}if(job?.kind==='collect'&&job.status==='waiting'){await api('/api/collect/resume',{method:'POST'});toast('已通知采集引擎继续；验证完成后会自动读取');return;}await api(`/api/jobs/${b.dataset.id}/resume`,{method:'POST'});toast('已通知引擎继续，请等待结果');},'retry-failed':async()=>{await api(`/api/batches/${b.dataset.id}/retry`,{method:'POST'});toast('已把失败的视频重新排入队列，已完成的不重跑');await refresh();},backup:async()=>{const data=await api('/api/workbench/backup',{method:'POST',timeoutMs:60000,body:{job_ids:[b.dataset.id]}});toast(`已建立备份任务：${data.count} 个素材 → ${data.target}`);await refresh();},cancel:async()=>{await api(`/api/jobs/${b.dataset.id}/cancel`,{method:'POST'});toast('已请求取消');await refresh();}};
  handlers[b.dataset.action]().catch(e=>toast(e.message,true));
});
$('jobs').addEventListener('change',async event=>{
  const select=event.target.closest('[data-action="category"]');if(!select)return;
  try{
    await api(`/api/jobs/${select.dataset.id}/category`,{method:'POST',body:{category:select.value}});
    toast('已更新素材分类');await refresh();
  }catch(error){toast(error.message,true);}
});

$('filesList').addEventListener('click',event=>{
  const thumb=event.target.closest('img[data-preview-url]');
  if(thumb){openImagePreview(thumb.dataset.previewUrl,thumb.dataset.previewName);return;}
  const quick=event.target.closest('[data-quick-id]');
  if(quick){if(typeof openQuickTool==='function')openQuickTool({job_id:quick.dataset.quickId,file:quick.dataset.quickFile});else toast('快速修改还没有加载完成，请刷新后再试',true);return;}
  const b=event.target.closest('[data-extract-id]');if(b) useSavedVideo(b.dataset.extractId,b.dataset.file);});
$('filesList').addEventListener('keydown',event=>{
  const thumb=event.target.closest('img[data-preview-url]');
  if(thumb&&['Enter',' '].includes(event.key)){event.preventDefault();openImagePreview(thumb.dataset.previewUrl,thumb.dataset.previewName);}
});
bind('closeFiles',()=>$('filesDialog').close());bind('refreshJobs',refresh);$('jobFilter').addEventListener('change',()=>{jobRenderLimit=60;renderJobs();});
bind('saveCategoryRules',()=>busy($('saveCategoryRules'),saveCategoryRules));
bind('saveBackupRoot',()=>busy($('saveBackupRoot'),saveBackupRoot));
bind('backupDone',()=>busy($('backupDone'),backupDone));
if($('categoryFilter')) $('categoryFilter').addEventListener('change',()=>renderJobs());
bind('libraryStatsReload',loadLibraryStats);
bind('librarySearchBtn',searchLibrary);
bind('libraryRebuild',async()=>{
  const data=await api('/api/library/rebuild',{method:'POST',timeoutMs:180000});
  toast(`索引已重建：${data.packages||0} 个 AI 包，${data.segments||0} 条片段`+(data.skipped?`，跳过 ${data.skipped} 个`:''));
  await loadLibraryStats();
});
if($('libraryResults')) $('libraryResults').addEventListener('click',event=>{
  const b=event.target.closest('button[data-library-job]');if(!b||!b.dataset.libraryJob)return;
  api(`/api/jobs/${b.dataset.libraryJob}/open-folder`,{method:'POST'}).catch(err=>toast(err.message,true));
});
if($('libraryQuery')) $('libraryQuery').addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();searchLibrary().catch(err=>toast(err.message,true));}});

if($('crawlerBtn')) bind('crawlerBtn',()=>busy($('crawlerBtn'),async()=>{
  const result=await api('/api/crawler',{method:'POST',body:{platform:$('crawlerPlatform').value,mode:$('crawlerMode').value,
    query:$('crawlerQuery').value,max_items:Number($('crawlerLimit').value),comments:$('crawlerComments').checked,
    extract:$('crawlerExtract').checked,output:$('output').value,use_login:true,
    cookie_id:$('crawlerCookie')?.value||'',
    frames:{mode:$('crawlerFrameMode').value,value:Number($('crawlerFrameValue').value)}}});
  toast('平台采集已加入队列，请在弹出的浏览器中手动登录或完成验证。');await refresh();goto('library');
}));
if($('crawlerMode')) $('crawlerMode').addEventListener('change',()=>{
  const mode=$('crawlerMode').value;
  $('crawlerQuery').placeholder=mode==='search'?'输入关键词，多个关键词用英文逗号分隔':mode==='detail'?'每行一个视频网址或视频 ID':'每行一个作者主页网址或作者 ID';
});
// 先读清单，再按勾选下载。默认直接保存原视频；也可以选生成 AI 包。
let collectItems=[];
let collectFolderList=[];
const collectBoxes=()=>[...document.querySelectorAll('#collectResult [data-collect-index]')];
const COLLECT_MODE_TEXT={
  video:['直接下载所选视频','只保存原视频、字幕和视频信息，不生成 AI 包。'],
  package:['下载并生成 AI 包（每期各一份）','每期视频各自分析，各生成一份 AI 阅读包。'],
  'package-combined':['下载并生成合并 AI 包','所有选中的视频合并分析，生成一份 AI 阅读包。'],
};
function collectModeText(mode){return COLLECT_MODE_TEXT[mode]||COLLECT_MODE_TEXT.video;}
async function focusCollectVerify(button){
  if(button.dataset.pending==='1')return;
  button.dataset.pending='1';button.disabled=true;const old=button.textContent;button.textContent='正在切到前台…';
  try{
    const data=await api('/api/collect/verify',{method:'POST',timeoutMs:30000});
    toast(data.message||'浏览器窗口已切到前台，请完成验证后重新读取。');
  }catch(err){toast(err.message,true);}
  finally{delete button.dataset.pending;button.disabled=false;button.textContent=old;}
}
if($('collectVerifyBtn')) $('collectVerifyBtn').addEventListener('click',()=>focusCollectVerify($('collectVerifyBtn')));

// 两个平台的“喜欢/点赞”“收藏/收藏夹”叫法不一样，按平台把文案和选项都换掉，
// 避免用户把“喜欢”（点赞）当成“收藏”。
const COLLECT_SOURCES={
  dy:[['creator','博主主页'],['liked','我的喜欢（点赞）'],['fav','我的收藏夹'],['search','关键词搜索']],
  bili:[['creator','UP 主空间'],['liked','我的点赞'],['fav','我的收藏夹'],['search','关键词搜索']],
};
const COLLECT_SORTS={
  dy:[['comprehensive','综合排序'],['latest','最新发布'],['likes','最多点赞']],
  bili:[['comprehensive','综合排序'],['latest','最新发布'],['plays','最多播放'],['favorites','最多收藏'],['danmaku','最多弹幕']],
};
function collectRefreshControls(){
  const platform=$('collectPlatform').value||'dy';
  const sourceSelect=$('collectSource'),keep=sourceSelect.value;
  sourceSelect.innerHTML=COLLECT_SOURCES[platform].map(([v,t])=>`<option value="${v}">${t}</option>`).join('');
  sourceSelect.value=keep;
  const source=sourceSelect.value||'creator',search=source==='search';
  $('collectSort').innerHTML=COLLECT_SORTS[platform].map(([v,t])=>`<option value="${v}">${t}</option>`).join('');
  $('collectSearchRow').hidden=!search;
  $('collectPageField').hidden=platform!=='bili';
  $('collectPublishField').hidden=platform!=='dy';
  $('collectFolderRow').hidden=true;
  $('collectFolder').innerHTML='';
  collectFolderList=[];
  let placeholder='粘贴主页、个人空间链接或 UID';
  if(search)placeholder='输入搜索关键词';
  else if(source==='liked'||source==='fav')placeholder=platform==='dy'?'抖音的喜欢和收藏可以留空；粘贴主页链接则读这位博主的':'粘贴 B 站空间链接或 UID；收藏夹需要先在映格浏览器登录 B 站';
  $('collectTarget').placeholder=placeholder;
  const label=$('collectTargetLabel');
  if(label)label.textContent=search?'搜索关键词':source==='fav'?'收藏夹空间链接 / UID':source==='liked'?'账号空间链接（可留空）':'主页链接 / 空间链接 / UID';
  if($('collectMentionsRow'))$('collectMentionsRow').hidden=!(platform==='dy'&&source==='creator');
  if($('autoBatchPanel'))$('autoBatchPanel').hidden=!search;
  $('collectListBtn').textContent=source==='fav'?'读取收藏夹列表（约 10–30 秒）':'读取清单（约 20–60 秒）';
}

// Register once.  The old version attached this inside collectRefreshControls,
// so every platform switch added another listener and one click could open
// several identical reads (the "重复/太多" feeling in the collection page).
bind('collectMentionsBtn',async()=>{
  const button=$('collectMentionsBtn'),old=button.textContent;button.disabled=true;button.textContent='正在读取简介…';
  $('collectMentions').innerHTML='<p class="mini-note">正在打开主页读取公开简介，请不要操作弹出的浏览器窗口…</p>';
  try{
    const data=await api('/api/collect/mentions',{method:'POST',timeoutMs:60000,body:{platform:$('collectPlatform').value,target:$('collectTarget').value.trim()}});
    const items=data.items||[];
    $('collectMentions').innerHTML=`<p class="mini-note">${html(data.bio?('简介：'+data.bio):'简介里没有读到文字。')}</p>`+
      (items.length?`<div class="button-row"><button class="text-btn" data-mentions="fill">把勾选的 @ 主页填入采集目标</button><button class="text-btn" data-mentions="all">全选</button></div>
      <div data-mentions-list>${items.map((it,i)=>`<label class="checkbox-line"><input type="checkbox" data-mention-index="${i}" data-url="${html(it.url||'')}" checked><span>@${html(it.name)} ${it.url?`· ${html(it.url)}`:'（简介提及，未读到主页入口）'}</span></label>`).join('')}</div>`:'<p class="mini-note">简介里没有读到公开 @ 账号；如果作者用图片写简介，需要人工查看。</p>');
  }finally{button.disabled=false;button.textContent=old;}
});
if($('collectMentions')) $('collectMentions').addEventListener('click',e=>{
  const b=e.target.closest('[data-mentions]');if(!b)return;
  const boxes=[...document.querySelectorAll('#collectMentions [data-mention-index]')];
  if(b.dataset.mentions==='all'){boxes.forEach(x=>x.checked=true);return;}
  if(b.dataset.mentions==='fill'){
    const urls=boxes.filter(x=>x.checked&&x.dataset.url).map(x=>x.dataset.url);
    if(!urls.length){toast('选中的账号没有读到主页入口，请手动打开抖音查看',true);return;}
    $('collectTarget').value=urls.join('\n');toast(`已填入 ${urls.length} 个公开主页链接`);
  }
});

async function collectReadList(folder='',folderName='',folderIndex=null){
  const platform=$('collectPlatform').value,source=$('collectSource').value,target=$('collectTarget').value.trim();
  if(!target&&!['liked','fav'].includes(source)) throw new Error(source==='search'?'请输入搜索关键词':'请粘贴主页或空间链接');
  if(!target&&source==='fav'&&platform==='bili') throw new Error('请粘贴 B 站空间链接或 UID；B 站收藏夹需要先登录');
  const button=$('collectListBtn'),label=button.textContent;
  button.disabled=true;button.textContent='正在读取…（30–60 秒）';
  $('collectResult').innerHTML='<p class="mini-note">正在打开页面并滚动读取，请不要操作弹出的浏览器窗口…</p>';
  try{
    const body={platform,source,target,limit:Number($('collectLimit').value)||30,
      folder:folder||'',folder_name:folderName||'',folder_index:folder?folderIndex:null,
      sort:source==='search'?$('collectSort').value:'',
      page:source==='search'?Number($('collectPage').value)||1:1,
      publish:source==='search'?$('collectPublish').value:''};
    const data=await api('/api/collect/list',{method:'POST',timeoutMs:240000,body});
    collectItems=data.items||[];
    $('collectResult').innerHTML=`<p class="mini-note">${html(data.hint||'')}</p>
      <div class="button-row"><button class="text-btn" data-collect="all">全选</button><button class="text-btn" data-collect="none">全不选</button><button class="text-btn" data-collect="invert">反选</button></div>
      <div data-collect-list>${collectItems.map((it,i)=>`<label class="checkbox-line"><input type="checkbox" data-collect-index="${i}" ${it.kind==='note'?'':'checked'}><span>${String(i+1).padStart(2,'0')} · ${html(it.title||it.url)}${it.kind==='note'?'（图文，暂不自动下载）':''}</span></label>`).join('')}</div>
      <button class="primary wide" data-collect="download">${collectModeText($('collectMode').value)[0]}</button>
      <p class="mini-note" id="collectDownloadHint">${collectModeText($('collectMode').value)[1]}</p>`;
  }catch(error){
    const needsVerify=/验证码|验证|登录/.test(error.message||'');
    $('collectResult').innerHTML=`<p class="mini-note">${html(error.message)}</p>${needsVerify?'<button class="subtle" data-collect="verify">打开验证窗口（浏览器）</button>':''}`;
    throw error;
  }finally{
    button.disabled=false;button.textContent=label;
  }
}

if($('collectPlatform')) $('collectPlatform').addEventListener('change',()=>{
  // 平台换了以后，来源和排序都按新平台的叫法重建；页码统一回到第 1 页。
  const page=$('collectPage');if(page)page.value=Math.min(Number(page.value)||1,50);
  collectRefreshControls();
});
if($('collectSource')) $('collectSource').addEventListener('change',collectRefreshControls);
if($('collectMode')) $('collectMode').addEventListener('change',()=>{
  const [label,hint]=collectModeText($('collectMode').value);
  const button=$('collectResult').querySelector('[data-collect="download"]');
  if(button)button.textContent=label;
  const note=$('collectDownloadHint');if(note)note.textContent=hint;
});
collectRefreshControls();

if($('autoSearchBtn')) $('autoSearchBtn').addEventListener('click',async()=>{
  const button=$('autoSearchBtn');
  if(button.dataset.pending==='1')return;
  const keyword=$('collectTarget').value.trim();
  if(!keyword){toast('请先在上方输入搜索关键词',true);$('collectTarget').focus();return;}
  if($('collectSource').value!=='search'){
    $('collectSource').value='search';
    $('collectSource').dispatchEvent(new Event('change',{bubbles:true}));
  }
  const platform=$('collectPlatform').value||'dy';
  button.dataset.pending='1';button.disabled=true;const old=button.textContent;button.textContent='正在建立批量任务…';
  const incremental=$('autoIncremental')?.checked||false;
  const keepVideo=$('autoKeepVideo')?.checked!==false;
  const sort=$('collectSort').value||'',publish=platform==='dy'?($('collectPublish').value||''):'';
  try{
    const pre=await api(`/api/collect/preflight?platform=${encodeURIComponent(platform)}&keyword=${encodeURIComponent(keyword)}&sort=${encodeURIComponent(sort)}&publish=${encodeURIComponent(publish)}&incremental=${incremental}`,{timeoutMs:15000});
    if(!pre.ok){toast((pre.warnings&&pre.warnings[0])||pre.message||'预检未通过',true);return;}
    if(pre.warnings&&pre.warnings.length)toast(pre.warnings[0]);
    await api('/api/collect/auto',{method:'POST',timeoutMs:30000,body:{
      platform,keyword,limit:Number($('collectLimit').value)||30,
      pages:1,
      sort,publish,mode:($('collectMode').value==='video'?'video':'package'),incremental,keep_video:keepVideo,output:$('output').value
    }});
    toast(`已加入关键词批量任务：${keyword}。到已有素材查看读取与生成进度。`);
    await refresh();goto('library');
  }catch(err){toast(err.message,true);}
  finally{delete button.dataset.pending;button.disabled=false;button.textContent=old;}
});
if($('collectListBtn')) $('collectListBtn').addEventListener('click',async()=>{
  const button=$('collectListBtn');if(button.dataset.pending==='1')return;
  button.dataset.pending='1';button.setAttribute('aria-busy','true');
  try{
    const platform=$('collectPlatform').value,source=$('collectSource').value,target=$('collectTarget').value.trim();
    if(source!=='fav'){await collectReadList('');return;}
    // 已经拿到具体收藏夹链接（带 fid=）时不需要再让人选一次。
    if(platform==='bili'&&/fid=\d+/.test(target)){await collectReadList('');return;}
    button.disabled=true;button.textContent='正在读取收藏夹…';
    $('collectResult').innerHTML='<p class="mini-note">正在读取收藏夹列表，请不要操作弹出的浏览器窗口…</p>';
    try{
      const data=await api('/api/collect/folders',{method:'POST',timeoutMs:120000,body:{platform,source,target}});
      collectFolderList=data.folders||[];
      if(!collectFolderList.length){
        // 抖音没有收藏夹时直接读“全部视频”；B 站则停下来讲清楚为什么要先登录，
        // 不再白等一轮“读全部收藏”再报错。
        if(platform==='dy'){await collectReadList('');return;}
        $('collectResult').innerHTML=`<p class="mini-note">${html(data.hint||'没有读到收藏夹。')}</p>`;
        toast('没有读到收藏夹，请按提示登录或粘贴带 fid= 的收藏夹链接',true);
        return;
      }
      $('collectFolder').innerHTML='<option value="">全部视频（默认）</option>'+collectFolderList.map((f,i)=>`<option value="${html(f.id||('idx:'+i))}" data-name="${html(f.name)}" data-index="${i}">${html(f.name)}${f.count!=null?'（'+f.count+'）':''}</option>`).join('');
      $('collectFolderRow').hidden=false;
      $('collectResult').innerHTML=`<p class="mini-note">${html(data.hint||'')}</p>`;
      toast('请选择收藏夹，再点“读取这个收藏夹”');
    }catch(error){
      $('collectResult').innerHTML=`<p class="mini-note">${html(error.message)}</p>`;
      throw error;
    }finally{
      button.disabled=false;
    }
  }catch(error){
    if(!$('collectResult').textContent.trim())$('collectResult').innerHTML=`<p class="mini-note">${html(error.message)}</p>`;
    toast(error.message,true);
  }finally{
    delete button.dataset.pending;button.removeAttribute('aria-busy');
    button.textContent=collectFolderList.length?'重新读取收藏夹列表':($('collectSource').value==='fav'?'读取收藏夹列表（约 10–30 秒）':'读取清单（约 20–60 秒）');
  }
});

if($('collectFolderBtn')) $('collectFolderBtn').addEventListener('click',async()=>{
  const option=$('collectFolder').selectedOptions[0];
  if(!option){toast('请先选一个收藏夹',true);return;}
  try{
    await collectReadList(option.value,option.dataset.name||'',option.value?Number(option.dataset.index||0):null);
  }catch(error){toast(error.message,true);}
});

if($('collectResult')) $('collectResult').addEventListener('click',async e=>{
  const b=e.target.closest('[data-collect]');if(!b)return;
  const action=b.dataset.collect;
  if(['all','none','invert'].includes(action)){
    collectBoxes().forEach(x=>{x.checked=action==='all'?true:action==='none'?false:!x.checked;});
    return;
  }
  if(action==='verify'){
    await focusCollectVerify(b);
    return;
  }
  if(action!=='download')return;
  const picked=collectBoxes().filter(x=>x.checked).map(x=>collectItems[Number(x.dataset.collectIndex)]).filter(Boolean);
  if(!picked.length){toast('请至少勾选一条视频',true);return;}
  if(b.dataset.pending==='1')return;b.dataset.pending='1';
  try{
    const mode=$('collectMode').value||'video';
    const job=await api('/api/collect/download',{method:'POST',timeoutMs:60000,body:{items:picked.map(i=>({url:i.url,title:i.title||'',kind:i.kind||'video'})),mode,output:$('output').value}});
    if(job.mode==='video')toast(`已建立 ${job.count} 个视频下载任务，完成后在已有素材查看；未生成 AI 包`);
    else toast(`已建立任务：${job.count} 期${job.combined?'，完成后合并成一份 AI 包':'，每期各一份 AI 包'}`);
    await refresh();goto('library');
  }catch(err){toast(err.message,true);}finally{delete b.dataset.pending;}
});
refresh().catch(e=>{markReady();toast(e.message,true);});
window.vdApi=api;window.vdToast=toast;window.vdRefresh=refresh;window.vdGoto=goto;
let statePollPending=false,stateNextCheck=0,stateBackoff=2500;
setInterval(async()=>{if(document.hidden||statePollPending||Date.now()<stateNextCheck)return;statePollPending=true;try{await refresh();stateBackoff=jobs.some(j=>activeStatus(j.status))?2500:7000;if(currentPage==='center')stateBackoff=Math.max(stateBackoff,12000);}catch(e){$('connectionText').textContent=e.connection?'本机服务已断开':'本机服务响应异常';$('connectionBadge').classList.add('disconnected');stateBackoff=Math.min(30000,stateBackoff*2);}finally{statePollPending=false;stateNextCheck=Date.now()+stateBackoff;}},2500);






