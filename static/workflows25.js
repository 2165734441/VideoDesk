'use strict';
// Page structure lives here; processing and persistence use the shared contracts.
const purposePicker=document.querySelector('.purpose-picker');
purposePicker.hidden=true;purposePicker.previousElementSibling.hidden=true;
$('analysisStart').textContent='生成 AI 视频资料包';
document.querySelector('#page-extract h1').textContent='视频抽帧';
document.querySelector('#page-extract .page-heading p').textContent='从本机、上传副本或已有素材里取画面；只输出图片、时间索引与可选音轨。';
for(const id of ['analysisTranscriptFile','analysisStartTime','analysisDuration']){
  const field=$(id).closest('label');document.querySelector('#page-analysis details.advanced').append(field);
}
const aiPreset=$('analysisPreset').closest('label');
aiPreset.after(cellsField);
document.querySelector('#analysisAdvanced summary').textContent='高级设置 · 完整分镜策略';
const onlineHeightField=$('analysisHeight')?.closest('label');if(onlineHeightField)onlineHeightField.hidden=true;
const combineChoice=document.createElement('label');combineChoice.className='field';
combineChoice.innerHTML='多视频资料包<select id="packageLayout"><option value="separate">分别生成资料包</option><option value="combined">生成联合资料包</option></select><small>保留每集标题与分界，不合成 MP4。</small>';
$('analysisStart').before(combineChoice);
combineChoice.querySelector('select').onchange=()=>{workflowSettings.board.ai_package.combined=$('packageLayout').value==='combined';syncExportPanels();};
// Keep local, link and existing-material merge controls in the same source column.
$('episodeCombined').closest('label').hidden=true;

// One collection page: link / platform / web recording are panes, not jump cards.
const collectPage=$('page-collect'),collectPanes=$('collectPanes');
for(const id of ['page-download','page-crawler','page-capture']){
  const pane=$(id);pane.classList.add('collect-pane');collectPanes.append(pane);
}
// Search and follow used to live under the old hub. They are collection workflows now.
for(const [id,sourceId] of [['page-search','hub-search'],['page-follow','hub-follow']]){
  const wrapper=document.createElement('section');wrapper.id=id;wrapper.className='page collect-pane';wrapper.hidden=true;
  const source=$(sourceId);if(source)wrapper.append(source);
  collectPanes.append(wrapper);
}

// ---- 字幕截图：颜色自动定位 + 单击画框 ------------------------------------
const subtitlesPage=document.createElement('section');subtitlesPage.id='page-subtitles';subtitlesPage.className='page';subtitlesPage.hidden=true;
subtitlesPage.innerHTML=`<div class="page-heading"><div><div class="eyebrow">HARD SUBTITLE CAPTURE</div><h1>字幕截图长图</h1><p>不用先猜字幕在画面的哪个位置。选一种字幕颜色，软件会在每张截图上重新找；也可以直接在画面上单击出框。</p></div><span class="badge">按颜色 / 手动画框</span></div>
<div class="subtitle-layout">
  <section class="panel padded subtitle-source-panel">
    <h2>1. 选择视频</h2>
    <select id="subtitleSource" hidden><option value="local">本机视频</option><option value="job">已有素材</option></select>
    <div class="capsule-tabs" id="subtitleSourceCapsules" role="tablist" aria-label="字幕截图视频来源"><button type="button" class="capsule active" data-subtitle-source="local">本机视频</button><button type="button" class="capsule" data-subtitle-source="job">已有素材</button></div>
    <div id="subtitleLocalPanel"><div id="subtitleLocalSources" class="local-source-panel"></div><p class="mini-note">选择视频后，先别急着抽帧；先在右侧选字幕定位方式。</p></div>
    <div id="subtitleJobPanel" hidden><label class="field">选择已有素材<select id="subtitleJobSelect"><option value="">请选择包含视频的素材</option></select></label><p id="subtitleJobName" class="mini-note">从软件内完成的任务里选一个视频，不复制、不重新下载。</p></div>
  </section>
  <section class="panel padded" id="subtitleOptions">
    <h2>2. 定位字幕</h2>
    <select id="subtitleLocate" hidden><option value="color">按颜色自动定位</option><option value="draw">在画面上画框</option></select>
    <div class="capsule-tabs" id="subtitleLocateCapsules" role="tablist" aria-label="字幕定位方式"><button type="button" class="capsule active" data-subtitle-locate="color">按颜色自动定位</button><button type="button" class="capsule" data-subtitle-locate="draw">在画面上画框</button></div>
    <div id="subtitleColorPanel">
      <label class="field">字幕颜色<input id="subtitleColor" type="color" value="#ffffff"></label>
      <div class="color-presets" aria-label="常用字幕颜色"><button type="button" class="color-dot active" data-subtitle-color="#ffffff" style="--dot:#fff" title="白色"></button><button type="button" class="color-dot" data-subtitle-color="#ffe36e" style="--dot:#ffe36e" title="黄色"></button><button type="button" class="color-dot" data-subtitle-color="#7df7c7" style="--dot:#7df7c7" title="绿色"></button><button type="button" class="color-dot" data-subtitle-color="#ff8b8b" style="--dot:#ff8b8b" title="红色"></button><button type="button" class="color-dot" data-subtitle-color="#8fd3ff" style="--dot:#8fd3ff" title="蓝色"></button></div>
      <p class="mini-note">每次截图都会按这个颜色重新找位置；字幕换到上方或下方、但颜色不变时，也会自动重新框选。没有找到时会回退到底部字幕带。</p>
    </div>
    <div id="subtitleDrawPanel" hidden>
      <div class="inline-fields"><label class="field">框形<select id="subtitleShape"><option value="bar">横条 · 80% × 10%</option><option value="rect">矩形 · 60% × 18%</option><option value="square">方块 · 30% × 30%</option><option value="full">整幅宽 · 100% × 12%</option></select></label><label class="field">框宽 %<input id="subtitleBoxWidth" type="number" value="80" min="5" max="100"></label><label class="field">框高 %<input id="subtitleBoxHeight" type="number" value="10" min="2" max="80"></label></div>
      <button id="subtitleLoadFrame" class="subtle wide">载入画面首帧</button>
      <div class="subtitle-canvas-wrap"><canvas id="subtitleCanvas" aria-label="字幕区域画框预览"></canvas><div id="subtitleCanvasHint" class="mini-note">载入首帧后，在画面上单击即可出框；再点一次可以换位置。</div></div>
      <div class="button-row"><button id="subtitleResetBox" class="text-btn">重置画框</button><span id="subtitleBoxNote" class="mini-note">尚未画框</span></div>
      <p class="mini-note">先用上方胶囊打开“本机视频”或“已有素材”，再载入首帧。左键单击直接出框，不需要拖画；框形和宽高随时可换。</p>
    </div>
    <h2 class="section-space">3. 截图参数</h2>
    <div class="inline-fields"><label class="field">起始时间（秒）<input id="subtitleStartTime" type="number" min="0" step="0.1" value="0"></label><label class="field">处理时长（秒，0 到片尾）<input id="subtitleDuration" type="number" min="0" max="86400" step="0.1" value="0"></label></div>
    <div class="inline-fields"><label class="field">截图间隔（秒）<input id="subtitleStripStep" type="number" value="3" min="0.5" step="0.5"></label><label class="field">最多条数<input id="subtitleStripCount" type="number" value="24" min="1" max="100"></label></div>
    <label class="field">处理速度<select id="subtitlePerformance"><option value="auto">自动</option><option value="low">低占用</option><option value="balanced">均衡</option><option value="high">高性能</option></select></label>
    <button id="subtitleStart" class="primary wide">生成字幕截图长图</button>
    <p class="mini-note">采样可能漏掉短暂字幕；这不是 TXT / SRT 转写，也不会去除视频里的字幕。</p>
  </section>
</div>`;
document.querySelector('#page-analysis').after(subtitlesPage);
mountSourcePanel($('subtitleLocalSources'),'subtitles');
renderLocalSources();

let subtitleManualBox=null,subtitleFrameReady=false;
const subtitlePreviewVideo=document.createElement('video');subtitlePreviewVideo.muted=true;subtitlePreviewVideo.preload='metadata';subtitlePreviewVideo.hidden=true;document.body.append(subtitlePreviewVideo);
function subtitleMode(){return $('subtitleSource').value==='job'?'job':'local';}
function syncSubtitleSource(){
  const mode=subtitleMode();
  $('subtitleLocalPanel').hidden=mode!=='local';$('subtitleJobPanel').hidden=mode!=='job';
  document.querySelectorAll('#subtitleSourceCapsules .capsule').forEach(button=>button.classList.toggle('active',button.dataset.subtitleSource===mode));
  if(mode==='job')refreshSubtitleJobs();
}
function refreshSubtitleJobs(){
  const select=$('subtitleJobSelect');if(!select)return;
  const value=select.value;
  const candidates=jobs.filter(j=>!j.superseded_by&&!j.materials_deleted&&(j.files||[]).some(f=>isVideo(f.name)));
  const signature=candidates.map(j=>j.id).join(',');
  if(select.dataset.signature!==signature){
    select.innerHTML='<option value="">请选择包含视频的素材</option>'+candidates.map(j=>`<option value="${j.id}">${html(j.title)} · ${html(statusLabels[j.status]||j.status)}</option>`).join('');
    select.value=value;select.dataset.signature=signature;
  }
  const selected=candidates.find(j=>j.id===select.value);
  $('subtitleJobName').textContent=selected?'将使用：'+selected.title:'从软件内完成的任务里选一个视频，不复制、不重新下载。';
}
function syncSubtitleLocate(){
  const mode=$('subtitleLocate').value;
  $('subtitleColorPanel').hidden=mode!=='color';$('subtitleDrawPanel').hidden=mode!=='draw';
  document.querySelectorAll('#subtitleLocateCapsules .capsule').forEach(button=>button.classList.toggle('active',button.dataset.subtitleLocate===mode));
  if(mode==='draw'&&!subtitleFrameReady)loadSubtitleFrame().catch(e=>toast(e.message,true));
}
async function subtitleFrameUrl(){
  if(subtitleMode()==='job'){
    const id=$('subtitleJobSelect').value, job=jobs.find(j=>j.id===id), file=job?.files.find(f=>isVideo(f.name));
    if(!job||!file)throw new Error('请先选择一个包含视频的已有素材');
    return `/api/jobs/${job.id}/files/${file.name.split('/').map(encodeURIComponent).join('/')}`;
  }
  const source=localSources.find(s=>s.status!=='invalid')||localSources[0];
  if(!source)throw new Error('请先在本机视频胶囊里选择或拖入一个视频');
  if(source.kind==='path'){const result=await api('/api/local-video/preview',{method:'POST',body:{path:source.path}});return result.url;}
  const result=await api(`/api/sources/${source.id}/preview`,{method:'POST'});if(!result.url)throw new Error('这个网页文件暂时不能生成首帧预览；仍可直接生成字幕长图');return result.url;
}
function drawSubtitleCanvas(){
  const canvas=$('subtitleCanvas');if(!canvas||!subtitleFrameReady)return;
  const ctx=canvas.getContext('2d');ctx.clearRect(0,0,canvas.width,canvas.height);
  if(subtitlePreviewVideo.readyState>=2)ctx.drawImage(subtitlePreviewVideo,0,0,canvas.width,canvas.height);
  if(subtitleManualBox){
    const [x,y,w,h]=subtitleManualBox;const px=x*canvas.width,py=y*canvas.height,pw=w*canvas.width,ph=h*canvas.height;
    ctx.fillStyle='rgba(5,12,16,.55)';ctx.fillRect(0,0,canvas.width,py);ctx.fillRect(0,py+ph,canvas.width,canvas.height-py-ph);ctx.fillRect(0,py,px,ph);ctx.fillRect(px+pw,py,canvas.width-px-pw,ph);
    ctx.strokeStyle='#4cd7ba';ctx.lineWidth=Math.max(2,canvas.width/480);ctx.strokeRect(px,py,pw,ph);
    ctx.fillStyle='#4cd7ba';ctx.font='600 14px Segoe UI,Microsoft YaHei,sans-serif';ctx.fillText(`字幕区域 ${Math.round(w*100)}% × ${Math.round(h*100)}%`,Math.min(px+7,canvas.width-180),Math.max(py-8,18));
  }
}
async function loadSubtitleFrame(){
  const url=await subtitleFrameUrl();
  subtitleFrameReady=false;
  await new Promise((resolve,reject)=>{
    subtitlePreviewVideo.onloadeddata=()=>{subtitleFrameReady=true;const canvas=$('subtitleCanvas');canvas.width=subtitlePreviewVideo.videoWidth||1280;canvas.height=subtitlePreviewVideo.videoHeight||720;drawSubtitleCanvas();$('subtitleCanvasHint').textContent='首帧已载入：在画面上单击即可出框。';resolve();};
    subtitlePreviewVideo.onerror=()=>reject(new Error('浏览器无法预览这个视频的首帧；可以改用“按颜色自动定位”，后端仍能处理'));
    subtitlePreviewVideo.src=desktopMedia(url);
  });
}
function subtitleClick(event){
  const canvas=$('subtitleCanvas');if(!subtitleFrameReady)return;
  const rect=canvas.getBoundingClientRect();
  const nx=Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width));
  const ny=Math.max(0,Math.min(1,(event.clientY-rect.top)/rect.height));
  let w=Math.max(5,Math.min(100,Number($('subtitleBoxWidth').value)||80))/100;
  let h=Math.max(2,Math.min(80,Number($('subtitleBoxHeight').value)||10))/100;
  if($('subtitleShape').value==='full')w=1;
  let x=Math.max(0,Math.min(1-w,nx-w/2));let y=Math.max(0,Math.min(1-h,ny-h/2));
  subtitleManualBox=[x,y,w,h];drawSubtitleCanvas();
  $('subtitleBoxNote').textContent=`已画框：左 ${(x*100).toFixed(0)}% · 上 ${(y*100).toFixed(0)}% · 宽 ${(w*100).toFixed(0)}% · 高 ${(h*100).toFixed(0)}%`;
}
$('subtitleCanvas').addEventListener('click',subtitleClick);
$('subtitleShape').addEventListener('change',()=>{
  const shape=$('subtitleShape').value;
  if(shape==='bar'){$('subtitleBoxWidth').value=80;$('subtitleBoxHeight').value=10;}
  else if(shape==='rect'){$('subtitleBoxWidth').value=60;$('subtitleBoxHeight').value=18;}
  else if(shape==='square'){$('subtitleBoxWidth').value=30;$('subtitleBoxHeight').value=30;}
  else if(shape==='full'){$('subtitleBoxWidth').value=100;$('subtitleBoxHeight').value=12;}
});
$('subtitleBoxWidth').addEventListener('input',()=>{if(subtitleManualBox){subtitleManualBox[2]=Math.max(.05,Number($('subtitleBoxWidth').value)/100);drawSubtitleCanvas();}});
$('subtitleBoxHeight').addEventListener('input',()=>{if(subtitleManualBox){subtitleManualBox[3]=Math.max(.02,Number($('subtitleBoxHeight').value)/100);drawSubtitleCanvas();}});
$('subtitleResetBox').addEventListener('click',()=>{subtitleManualBox=null;$('subtitleBoxNote').textContent='尚未画框';drawSubtitleCanvas();});
$('subtitleSource').addEventListener('change',syncSubtitleSource);
document.querySelectorAll('#subtitleSourceCapsules .capsule').forEach(button=>button.addEventListener('click',()=>{$('subtitleSource').value=button.dataset.subtitleSource;syncSubtitleSource();}));
$('subtitleJobSelect').addEventListener('change',refreshSubtitleJobs);
$('subtitleLocate').addEventListener('change',syncSubtitleLocate);
document.querySelectorAll('#subtitleLocateCapsules .capsule').forEach(button=>button.addEventListener('click',()=>{$('subtitleLocate').value=button.dataset.subtitleLocate;syncSubtitleLocate();}));
document.querySelectorAll('[data-subtitle-color]').forEach(button=>button.addEventListener('click',()=>{$('subtitleColor').value=button.dataset.subtitleColor;document.querySelectorAll('[data-subtitle-color]').forEach(x=>x.classList.toggle('active',x===button));}));
$('subtitleColor').addEventListener('input',()=>{document.querySelectorAll('[data-subtitle-color]').forEach(x=>x.classList.toggle('active',x.dataset.subtitleColor.toLowerCase()===$('subtitleColor').value.toLowerCase()));});
$('subtitleLoadFrame').addEventListener('click',()=>loadSubtitleFrame().catch(e=>toast(e.message,true)));
bind('subtitleStart',()=>busy($('subtitleStart'),async()=>{
  const source=$('subtitleSource').value;
  const base={start:numberValue('subtitleStartTime'),duration:numberValue('subtitleDuration'),transcript:'off',ocr:false,strip_step:numberValue('subtitleStripStep'),strip_count:numberValue('subtitleStripCount')};
  if($('subtitleLocate').value==='draw'){
    if(!subtitleManualBox)throw new Error('先在画面上单击出框，或切回“按颜色自动定位”');
    base.subtitle_box=subtitleManualBox;
  }else{
    base.subtitle_color=$('subtitleColor').value;
  }
  workflowSettings.subtitles.performance=$('subtitlePerformance').value;
  if(source==='local'){await submitLocalBatch('subtitles',base);return;}
  const jobId=$('subtitleJobSelect').value;if(!jobId)throw new Error('请先选择一个已有素材');
  const job=jobs.find(j=>j.id===jobId);if(!job)throw new Error('素材已不存在，请刷新后重选');
  const result=await api('/api/analysis',{method:'POST',body:{input:job.source||'已有素材',source_job:jobId,output:$('output').value,mode:'cache',login:false,cookie_id:'',language:'auto',kind:'subtitles',strategy:'compact',pick:'mid',start:base.start,duration:base.duration,max_frames:0,max_sheets:0,max_cells_per_sheet:0,batch_seconds:0,max_height:1080,transcript:'off',transcript_file:'',detail:'med',ocr:false,keep_frames:false,audio:false,performance:workflowSettings.subtitles.performance,hotwords:'',terms:{},integral:false,integral_seconds:6,scan_gap:0,tier_map:{},subtitle_color:base.subtitle_color||'',subtitle_box:base.subtitle_box||null,strip_step:base.strip_step,strip_count:base.strip_count}});
  await refresh();await openAnalysis(result.id);
}));
syncSubtitleSource();syncSubtitleLocate();refreshSubtitleJobs();

function refreshExtractJobs(){
  const select=$('extractSavedJob');if(!select)return;
  const keep=select.value, candidates=jobs.filter(j=>!j.superseded_by&&!j.materials_deleted&&(j.files||[]).some(f=>isVideo(f.name)));
  const signature=candidates.map(j=>j.id).join(',');
  if(select.dataset.signature!==signature){select.innerHTML='<option value="">请选择包含视频的素材</option>'+candidates.map(j=>`<option value="${j.id}">${html(j.title)} · ${html(statusLabels[j.status]||j.status)}</option>`).join('');select.value=keep;select.dataset.signature=signature;}
}
$('extractLoadSaved')?.addEventListener('click',()=>{
  const jid=$('extractSavedJob').value,j=jobs.find(x=>x.id===jid),f=j?.files.find(x=>isVideo(x.name));
  if(!j||!f){toast('请先选择一个包含视频的已有素材',true);return;}
  useSavedVideo(j.id,f.name);
});
refreshExtractJobs();
function pollExtractJobs25(){
  refreshExtractJobs();
  if(currentPage==='subtitles')refreshSubtitleJobs();
}
setInterval(()=>{if(!document.hidden)pollExtractJobs25();},2500);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)pollExtractJobs25();});

const flowFields={board:['analysisSource','analysisMode','analysisPreset','analysisTranscript','analysisTranscriptFile','analysisStartTime','analysisDuration','analysisStrategy','analysisPickMode','analysisMaxFrames','analysisMaxSheets','analysisCellsPerSheet','analysisBatch','analysisHeight','analysisDetail','analysisOCR','analysisHotwords','analysisTerms','analysisIntegral','analysisIntegralSeconds','analysisScanGap','analysisTierMap'],rules:['extractMode','frameMode','frameValue','frameStart','frameDuration','frameLimit'],subtitles:['subtitleSource','subtitleLocate','subtitleColor','subtitleShape','subtitleBoxWidth','subtitleBoxHeight','subtitleStartTime','subtitleDuration','subtitleStripStep','subtitleStripCount','subtitlePerformance']};
document.addEventListener('change',event=>{for(const [kind,ids] of Object.entries(flowFields))if(ids.includes(event.target.id)){workflowSettings[kind].fields[event.target.id]=event.target.type==='checkbox'?event.target.checked:event.target.value;saveLocalState();}});
function restoreWorkflowFields(){for(const [kind,ids] of Object.entries(flowFields))for(const id of ids){const el=$(id),value=workflowSettings[kind].fields?.[id];if(el&&value!==undefined){if(el.type==='checkbox')el.checked=value;else el.value=value;}}updateAnalysisSource();updateExtractMode();materialMode();syncExportPanels();syncSubtitleSource();syncSubtitleLocate();refreshSubtitleJobs();}
function updateWorkflowStartLabels(){
  const o=workflowSettings.rules.outputs;
  if(!$('extractBtn').disabled)$('extractBtn').textContent='开始生成'+[['frames','图片'],['audio','音轨'],['clips','分段小视频']].filter(([k])=>o[k]).map(([,v])=>v).join('、');
  if($('packageLayout'))$('packageLayout').value=workflowSettings.board.ai_package.combined?'combined':'separate';
}
// Cleanup selection survives refresh; review always comes from server ownership checks.
const cleanupSelection=new Set();
const cleanupBar=document.createElement('div');cleanupBar.id='cleanupBar';cleanupBar.className='button-row cleanup-toolbar';cleanupBar.innerHTML='<button id="selectCleanupJobs" class="subtle">选择本页可清理任务</button><button id="batchCleanup" class="subtle">预览清理所选素材</button><label class="checkbox-line"><input id="showCleaned" type="checkbox">展开已清理 / 已被替换</label>';$('jobs').before(cleanupBar);
$('showCleaned').onchange=()=>renderJobs();
$('selectCleanupJobs').onclick=()=>{for(const el of document.querySelectorAll('[data-clean-select]')){el.checked=true;cleanupSelection.add(el.dataset.cleanSelect);}};
const renderJobsBefore25=renderJobs;
renderJobs=function(){renderJobsBefore25();for(const article of document.querySelectorAll('#jobs .job')){const id=article.querySelector('[data-id]')?.dataset.id,j=jobs.find(x=>x.id===id);if(!j||activeStatus(j.status)||j.materials_deleted)continue;const label=document.createElement('label');label.className='checkbox-line';label.innerHTML=`<input type="checkbox" data-clean-select="${id}" ${cleanupSelection.has(id)?'checked':''}>清理选择`;label.querySelector('input').onchange=e=>e.target.checked?cleanupSelection.add(id):cleanupSelection.delete(id);article.querySelector('.job-actions').prepend(label);}};
let cleanIds25=[];
async function previewCleanup25(ids){cleanIds25=ids;cleanDialog.querySelector('[data-clean-note]').textContent='正在核对生成文件、用户改动和共享引用，较多素材可能需要一些时间。';cleanDialog.querySelector('[data-clean-files]').textContent='';cleanDialog.querySelector('[data-clean-submit]').disabled=true;if(!cleanDialog.open)cleanDialog.showModal();const result=await api('/api/materials/cleanup-preview',{method:'POST',body:{ids},timeoutMs:120000});cleanDialog.querySelector('[data-clean-note]').textContent=`将把 ${result.files.length} 个生成文件（${(result.bytes/1048576).toFixed(1)} MB）放入系统回收站，并从默认列表移除所选任务。跳过 ${result.skipped.length} 项；无法回收时保留文件并提示。`;cleanDialog.querySelector('[data-clean-files]').textContent=result.files.map(x=>x.path).join('\n')+'\n\n跳过：\n'+result.skipped.map(x=>`${x.name}：${x.reason}`).join('\n');cleanDialog.querySelector('[data-clean-submit]').disabled=!result.ids.length;cleanDialog.querySelector('[data-clean-submit]').textContent='移入回收站并移出默认列表';if(!cleanDialog.open)cleanDialog.showModal();}
previewCleanup=id=>previewCleanup25([id]);
$('batchCleanup').onclick=()=>previewCleanup25([...cleanupSelection]).catch(e=>toast(e.message,true));
cleanDialog.querySelector('[data-clean-submit]').onclick=()=>busy(cleanDialog.querySelector('[data-clean-submit]'),async()=>{const result=await api('/api/materials/cleanup-batch',{method:'POST',body:{ids:cleanIds25},timeoutMs:300000});cleanDialog.close();cleanupSelection.clear();await refresh();toast(`已回收 ${result.deleted} 项；跳过 ${result.skipped.length} 项${result.errors.length?'；回收失败：'+result.errors[0].reason:''}`,!!result.errors.length);if(result.warnings?.length)toast(result.warnings[0].reason,true);}).catch(e=>toast(e.message,true));
restoreWorkflowFields();attachOptionHelp(subtitlesPage);
if(!document.getElementById('page-center') || document.getElementById('page-center').hidden)goto('download');
if(location.hash&&document.getElementById('page-'+location.hash.slice(1)))setTimeout(()=>goto(location.hash.slice(1)),0);

