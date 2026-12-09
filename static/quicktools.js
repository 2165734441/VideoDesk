/* Quick rough cut / quick image touch-up. Opens over any page and keeps the
   browser preview as the only loaded video; cuts are streamed by ffmpeg. */
'use strict';

(function(){
  const VIDEO_EXT=/\.(mp4|mov|mkv|webm|avi|flv|m4v|ts|mts|3gp)$/i;
  const IMAGE_EXT=/\.(png|jpe?g|webp|bmp|tif?f|gif)$/i;
  let qtToken='', qtInfo=null, qtSource=null, qtSegments=[], qtSelected=0, qtTexts=[], qtMode='video', qtRotateSteps=0;
  let qtSettings={template:'',external_editor:'',idle_minutes:10};
  let qtMarkIn=0, qtMarkOut=0, qtJob=null, qtPoll=null, qtFramePath='';
  const $q=id=>document.getElementById(id);
  const esc=text=>String(text??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt=t=>{t=Math.max(0,Number(t)||0);const m=Math.floor(t/60),s=Math.floor(t%60),d=Math.floor((t%1)*10);return `${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}.${d}`;};
  const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));

  async function ensureToken(){
    if(qtToken) return qtToken;
    const response=await fetch('/api/state'); const state=await response.json(); qtToken=state.token||''; return qtToken;
  }

  function sourceBody(){
    if(!qtSource) return {};
    if(qtSource.job_id) return {job_id:qtSource.job_id,file:qtSource.file||''};
    return {path:qtSource.path||''};
  }

  async function loadQuickSettings(){
    try{
      const data=await api('/api/quicktools/settings',{timeoutMs:10000});
      qtSettings={...qtSettings,...(data.quick||{})};
      const input=$q('qtExternalPath');if(input)input.value=qtSettings.external_editor||'';
    }catch(error){}
  }

  async function saveQuickSettings(){
    try{
      const data=await api('/api/quicktools/settings',{method:'POST',body:{
        template:qtSettings.template||'',external_editor:$q('qtExternalPath')?.value.trim()||'',idle_minutes:Number(qtSettings.idle_minutes)||10},timeoutMs:10000});
      qtSettings={...qtSettings,...data};
      toast('已保存外部精修工具设置');
    }catch(error){toast(error.message,true);}
  }

  function openDialog(){
    const dlg=$q('quickDialog'); if(!dlg.open) dlg.showModal();
  }
  function closeDialog(){
    const dlg=$q('quickDialog'); if(dlg.open) dlg.close();
    const video=$q('qtVideo'); try{video.pause();}catch(e){}
    $q('qtVideo').removeAttribute('src'); $q('qtVideo').load();
    if(qtPoll){clearInterval(qtPoll);qtPoll=null;}
    qtJob=null;
    qtInfo=null;qtSource=null;qtSegments=[];qtTexts=[];qtFramePath='';
  }

  async function openQuickTool(source){
    try{
      await ensureToken();
      await loadQuickSettings();
      qtSource=source||{};qtMode='video';
      toast('正在读取素材…');
      const info=await api('/api/quicktools/source',{method:'POST',body:sourceBody(),timeoutMs:30000});
      qtInfo=info;
      $q('qtFileName').textContent=info.name;
      $q('qtFileMeta').textContent=(info.kind==='image'?'图片':'视频')+` · ${info.width||0}×${info.height||0}`+(info.kind==='video'?` · ${fmt(info.duration)}`:'')+` · ${(info.size/1048576).toFixed(1)} MB`;
      $q('qtBase').textContent=info.base||'';
      $q('qtFolderHint').textContent=info.kind==='image'?'保存到 '+info.base+'\\图片修整':'保存到 '+info.base+'\\剪辑';
      $q('qtName').value='';
      $q('qtName').placeholder='默认 '+defaultName(info.name)+(info.kind==='image'?'.jpg':'.mp4')+'（时间到秒）';
      const media=`/api/quicktools/media/${info.key}?token=${encodeURIComponent(qtToken)}`;
      if(info.kind==='image'){qtMode='image';$q('qtVideoPane').hidden=true;$q('qtImagePane').hidden=false;
        $q('qtImage').src=media;$q('qtImage').onload=()=>fitCropOverlay($q('qtImageWrap'));
        $q('qtRotate').value='0';['qtBrightness','qtContrast','qtSaturation','qtSharpen'].forEach(id=>$q(id).value=id==='qtBrightness'||id==='qtContrast'||id==='qtSaturation'?'1':'0');
        $q('qtText').value='';$q('qtCropOn').checked=false;resetCrop();
      }else{
        $q('qtVideoPane').hidden=false;$q('qtImagePane').hidden=true;
        const video=$q('qtVideo');video.src=media;video.load();
        video.onloadedmetadata=()=>{
          qtSegments=[{start:0,end:Number(video.duration)||Number(info.duration)||0}];qtSelected=0;qtTexts=[];qtMarkIn=0;qtMarkOut=qtSegments[0].end;
          renderSegments();renderTexts();resetCrop();$q('qtCropOn').checked=false;$q('qtVolume').value='100';
          $q('qtTime').textContent='00:00.0 / '+fmt(qtSegments[0].end);updateMarkLabels();
        };
        video.ontimeupdate=()=>{$q('qtTime').textContent=fmt(video.currentTime)+' / '+fmt(video.duration||0);updatePlayhead();};
        video.onerror=()=>toast('视频无法在网页里预览，仍可盲剪；请用下方的起止时间输入。',true);
      }
      $q('qtJobStatus').textContent='';
      $q('qtProgress').hidden=true;
      $q('qtExport').disabled=false;
      $q('qtExport').textContent=info.kind==='image'?'保存图片':'导出粗剪';
      if(info.kind==='image'){previewImage();}
      $q('qtReplaceFile')?.setAttribute('hidden','');
      $q('qtReplacePick').hidden=true;
      $q('qtFramePreview').hidden=true;
      $q('qtTabs').querySelectorAll('[data-qt-mode]').forEach(b=>b.classList.toggle('active',b.dataset.qtMode===qtMode));
      $q('qtVideoTools')?.setAttribute('hidden',qtMode!=='video');
      $q('qtTextSecondsWrap').hidden=qtMode!=='video';
      $q('qtFrame').hidden=qtMode!=='video';
      qtRotateSteps=0;$q('qtRotate').textContent='向右转 90°';
      openDialog();
    }catch(error){toast(error.message,true);}
  }

  function defaultName(name){
    const stem=String(name||'未命名').replace(/\.[^.]+$/,'');
    const d=new Date(),p=n=>String(n).padStart(2,'0');
    return `${stem}_${d.getFullYear()}${p(d.getMonth()+1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
  }

  function video(){return $q('qtVideo');}

  function renderSegments(){
    const list=$q('qtSegments');
    if(!qtSegments.length){list.innerHTML='<p class="mini-note">所有片段已删除。至少保留一段才能导出。</p>';return;}
    list.innerHTML=qtSegments.map((s,i)=>`<button class="qt-chip ${i===qtSelected?'active':''}" data-seg="${i}"><b>${i+1}</b> ${fmt(s.start)} – ${fmt(s.end)} <span>${((s.end-s.start)).toFixed(1)}s</span></button>`).join('');
  }

  function selectedSegment(){return qtSegments[qtSelected]||null;}

  function splitAt(time){
    const seg=selectedSegment(); if(!seg)return toast('先选中一个片段',true);
    const t=Number(time);
    if(t<=seg.start+0.08||t>=seg.end-0.08)return toast('播放头要落在当前片段内部才能分割',true);
    qtSegments.splice(qtSelected,1,{start:seg.start,end:t},{start:t,end:seg.end});
    renderSegments();toast('已在播放头分割');
  }

  function deleteSelected(){
    if(!qtSegments.length)return;
    const seg=qtSegments.splice(qtSelected,1)[0];
    qtSelected=Math.max(0,Math.min(qtSelected,qtSegments.length-1));
    renderSegments();toast(`已删除 ${fmt(seg.start)} – ${fmt(seg.end)}`);
  }

  function subtractRange(a,b){
    const out=[];
    for(const seg of qtSegments){
      if(b<=seg.start+0.02||a>=seg.end-0.02){out.push(seg);continue;}
      if(a>seg.start+0.02)out.push({start:seg.start,end:Math.min(a,seg.end)});
      if(b<seg.end-0.02)out.push({start:Math.max(b,seg.start),end:seg.end});
    }
    qtSegments=out;
  }

  function addRange(){
    if(!qtInfo)return;
    const start=Number($q('qtIn').value)||0,end=Number($q('qtOut').value)||qtInfo.duration;
    if(end-start<0.1)return toast('出点必须大于入点',true);
    subtractRange(start,end);
    qtSegments.push({start,end});qtSegments.sort((x,y)=>x.start-y.start);
    qtSelected=qtSegments.findIndex(s=>Math.abs(s.start-start)<0.01);
    if(qtSelected<0)qtSelected=0;
    renderSegments();toast('已加入保留片段');
  }

  function updateMarkLabels(){
    $q('qtIn').value=qtMarkIn.toFixed(2);$q('qtOut').value=qtMarkOut.toFixed(2);
    const total=Number(qtInfo?.duration)||0;
    $q('qtMarkIn').style.left=(total?qtMarkIn/total*100:0)+'%';
    $q('qtMarkOut').style.left=(total?qtMarkOut/total*100:0)+'%';
    $q('qtMarkRange').style.left=(total?qtMarkIn/total*100:0)+'%';
    $q('qtMarkRange').style.width=(total?Math.max(0,(qtMarkOut-qtMarkIn)/total*100):0)+'%';
  }

  function updatePlayhead(){
    const total=Number(qtInfo?.duration)||Number(video().duration)||0;
    $q('qtPlayhead').style.left=(total?video().currentTime/total*100:0)+'%';
  }

  function setMark(which){
    if(qtMode!=='video')return;
    const t=video().currentTime;
    if(which==='in'){qtMarkIn=clamp(t,0,qtMarkOut-0.1);}else{qtMarkOut=clamp(t,qtMarkIn+0.1,Number(qtInfo.duration)||t);}
    updateMarkLabels();
  }

  function resetCrop(){
    $q('qtCropX').value='0';$q('qtCropY').value='0';$q('qtCropW').value='100';$q('qtCropH').value='100';
    applyCrop();
  }
  function applyCrop(){
    const x=Number($q('qtCropX').value)||0,y=Number($q('qtCropY').value)||0,w=Number($q('qtCropW').value)||100,h=Number($q('qtCropH').value)||100;
    const box=$q(qtMode==='image'?'qtCropBoxImage':'qtCropBoxVideo');if(!box)return;
    box.style.left=x+'%';box.style.top=y+'%';
    box.style.width=Math.min(w,100-x)+'%';box.style.height=Math.min(h,100-y)+'%';
    box.hidden=!$q('qtCropOn').checked;
  }
  function cropPayload(){
    if(!$q('qtCropOn').checked)return null;
    const x=(Number($q('qtCropX').value)||0)/100,y=(Number($q('qtCropY').value)||0)/100;
    const w=Math.min(Number($q('qtCropW').value)||100,100-(Number($q('qtCropX').value)||0))/100;
    const h=Math.min(Number($q('qtCropH').value)||100,100-(Number($q('qtCropY').value)||0))/100;
    if(w>=0.995&&h>=0.995&&x<0.005&&y<0.005)return null;
    return {x,y,w,h};
  }
  function fitCropOverlay(wrap){applyCrop();}

  function previewImage(){
    const image=$q('qtImage');if(!image)return;
    image.style.filter=`brightness(${$q('qtBrightness').value}) contrast(${$q('qtContrast').value}) saturate(${$q('qtSaturation').value})`;
    image.style.transform=`rotate(${qtRotateSteps*90}deg)`;
  }

  function renderTexts(){
    $q('qtTextList').innerHTML=qtTexts.length?qtTexts.map((t,i)=>`<span class="qt-chip">${esc(t.text)} <small>${fmt(t.start)}–${fmt(t.end)}</small><button data-deltext="${i}" aria-label="删除文字">×</button></span>`).join(''):'<span class="mini-note">还没有文字</span>';
  }

  function addText(){
    if(!qtInfo)return;
    const text=$q('qtText').value.trim();if(!text)return toast('先输入要加的文字',true);
    const total=Number(qtInfo.duration)||0;
    const start=qtMode==='video'?Number(video().currentTime)||0:0;
    const end=qtMode==='video'?Math.min(total,start+Number($q('qtTextSeconds').value||3)):total;
    qtTexts.push({text,start,end,position:$q('qtTextPos').value,size:Number($q('qtTextSize').value)||42,color:'#ffffff',box:true});
    renderTexts();$q('qtText').value='';toast('文字已加入，可在导出前删除');
  }

  async function exportVideo(){
    if(qtMode!=='video')return exportImage();
    if(!qtSegments.length)return toast('请至少保留一个片段',true);
    if(qtJob)return;
    const button=$q('qtExport');button.disabled=true;button.textContent='正在导出…';
    try{
      const body={...sourceBody(),name:$q('qtName').value.trim(),segments:qtSegments.map(s=>({start:s.start,end:s.end})),crop:cropPayload(),volume:Number($q('qtVolume').value)/100,texts:qtTexts,replace:$q('qtReplace').checked};
      const result=await api('/api/quicktools/export',{method:'POST',body,timeoutMs:20000});
      qtJob=result.job_id;$q('qtJobStatus').textContent='已开始编码，保存到 '+result.output;
      $q('qtProgress').hidden=false;$q('qtProgress').querySelector('span').style.width='0%';
      $q('qtReplacePick').hidden=false;
      qtPoll=setInterval(async()=>{
        try{
          const status=await api(`/api/jobs/${qtJob}/status`);
          $q('qtJobStatus').textContent=status.message||'处理中';
          $q('qtProgress').querySelector('span').style.width=(status.progress||0)+'%';
          if(['done','error','cancelled'].includes(status.status)){
            clearInterval(qtPoll);qtPoll=null;qtJob=null;button.disabled=false;button.textContent='导出粗剪';
            if(status.status==='done'){toast('粗剪完成：'+status.message);qtFramePath='';}
            else toast(status.message||'粗剪失败',true);
          }
        }catch(e){clearInterval(qtPoll);qtPoll=null;qtJob=null;button.disabled=false;button.textContent='导出粗剪';toast(e.message,true);}
      },900);
    }catch(error){button.disabled=false;button.textContent='导出粗剪';toast(error.message,true);}
  }

  async function exportImage(){
    const button=$q('qtExport');button.disabled=true;button.textContent='正在保存…';
    try{
      const body={...sourceBody(),name:$q('qtName').value.trim(),rotate:qtRotateSteps,crop:cropPayload(),
        brightness:Number($q('qtBrightness').value)||1,contrast:Number($q('qtContrast').value)||1,
        saturation:Number($q('qtSaturation').value)||1,sharpen:Number($q('qtSharpen').value)||0,
        text:$q('qtText').value.trim(),text_size:Number($q('qtTextSize').value)||36,format:''};
      const result=await api('/api/quicktools/image',{method:'POST',body,timeoutMs:60000});
      toast('已保存：'+result.path);$q('qtJobStatus').textContent='已保存 '+result.name;
    }catch(error){toast(error.message,true);}finally{button.disabled=false;button.textContent='保存图片';}
  }

  async function grabFrame(){
    if(!qtInfo||qtMode!=='video')return;
    const at=Number(video().currentTime)||0;
    try{
      toast('正在取当前帧…');
      const result=await api('/api/quicktools/frame',{method:'POST',body:{...sourceBody(),at},timeoutMs:30000});
      qtFramePath=result.path;
      const frameInfo=await api('/api/quicktools/source',{method:'POST',body:{path:result.path},timeoutMs:20000});
      $q('qtFramePreview').hidden=false;$q('qtFramePreview').src=`/api/quicktools/media/${frameInfo.key}?token=${encodeURIComponent(qtToken)}`;
      toast('当前帧已保存到 '+result.folder+'\\'+result.name);
    }catch(error){toast(error.message,true);}
  }

  async function pickAndReplace(){
    await ensureToken();
    try{
      const picked=await api('/api/pick-video',{method:'POST',timeoutMs:120000});
      if(!picked.path)return;
      const result=await api('/api/quicktools/replace',{method:'POST',body:{...sourceBody(),new_path:picked.path,backup:true},timeoutMs:30000});
      toast('已替换原片；备份在 '+result.backup);
      const info=await api('/api/quicktools/source',{method:'POST',body:{path:result.path},timeoutMs:20000});
      qtInfo=info;video().src=`/api/quicktools/media/${info.key}?token=${encodeURIComponent(qtToken)}`;
    }catch(error){toast(error.message,true);}
  }

  async function openExternalEditor(){
    try{
      if(($q('qtExternalPath')?.value.trim()||'')!==(qtSettings.external_editor||''))await saveQuickSettings();
      const result=await api('/api/quicktools/open-editor',{method:'POST',body:sourceBody(),timeoutMs:20000});
      toast(result.message||'已打开外部精修工具');
    }catch(error){toast(error.message,true);}
  }

  function bindOnce(id,fn){const el=$q(id);if(!el||el.dataset.bound==='1')return;el.dataset.bound='1';el.addEventListener('click',e=>{e.preventDefault();Promise.resolve(fn()).catch(err=>toast(err.message,true));});}

  function wire(){
    if($q('quickDialog').dataset.bound==='1')return;
    $q('quickDialog').dataset.bound='1';
    bindOnce('qtClose',closeDialog);
    bindOnce('qtCancel',closeDialog);
    bindOnce('qtExport',()=>qtMode==='video'?exportVideo():exportImage());
    bindOnce('qtInBtn',()=>setMark('in'));
    bindOnce('qtOutBtn',()=>setMark('out'));
    bindOnce('qtAddRange',addRange);
    bindOnce('qtSplit',()=>splitAt(video().currentTime));
    bindOnce('qtDeleteSeg',deleteSelected);
    bindOnce('qtFrame',grabFrame);
    bindOnce('qtAddText',addText);
    bindOnce('qtReplacePick',pickAndReplace);
    bindOnce('qtExternal',openExternalEditor);
    const externalPath=$q('qtExternalPath');if(externalPath)externalPath.addEventListener('change',saveQuickSettings);
    bindOnce('qtPlay',()=>{const v=video();if(v.paused)v.play().catch(()=>{});else v.pause();});
    $q('qtIn').addEventListener('change',()=>{qtMarkIn=clamp(Number($q('qtIn').value)||0,0,qtMarkOut-0.1);updateMarkLabels();});
    $q('qtOut').addEventListener('change',()=>{qtMarkOut=clamp(Number($q('qtOut').value)||0,qtMarkIn+0.1,Number(qtInfo?.duration)||0);updateMarkLabels();});
    $q('qtVolume').addEventListener('input',()=>{$q('qtVolumeLabel').textContent=$q('qtVolume').value+'%';});
    ['qtCropX','qtCropY','qtCropW','qtCropH'].forEach(id=>$q(id).addEventListener('input',applyCrop));
    $q('qtCropOn').addEventListener('change',applyCrop);
    ['qtBrightness','qtContrast','qtSaturation'].forEach(id=>$q(id).addEventListener('input',previewImage));
    bindOnce('qtRotate',()=>{qtRotateSteps=(qtRotateSteps+1)%4;$q('qtRotate').textContent='已转 '+(qtRotateSteps*90)+'° · 再转 90°';previewImage();});
    bindOnce('qtInsertTime',()=>{
      const stamp=defaultName(qtInfo?.name||'片段').split('_').pop();
      const current=$q('qtName').value.trim();
      $q('qtName').value=(current?current.replace(/_\d{8}-\d{6}$/,''):(qtInfo?.name||'片段').replace(/\.[^.]+$/,''))+'_'+stamp;
    });
    $q('qtTextList').addEventListener('click',event=>{const b=event.target.closest('[data-deltext]');if(!b)return;qtTexts.splice(Number(b.dataset.deltext),1);renderTexts();});
    $q('qtTabs').addEventListener('click',event=>{const b=event.target.closest('[data-qt-mode]');if(!b||b.dataset.qtMode===qtMode)return;toast('一次打开只编辑一种素材；请重新拖入另一种文件',true);});
    document.addEventListener('keydown',event=>{
      if(!$q('quickDialog').open)return;
      if(event.target.closest('input,textarea,select'))return;
      const key=event.key.toLowerCase();
      if(event.ctrlKey&&key==='enter'){event.preventDefault();exportVideo();return;}
      if(key===' '){event.preventDefault();bindOnce;const v=video();if(v.paused)v.play().catch(()=>{});else v.pause();return;}
      if(qtMode!=='video')return;
      if(key==='i'){event.preventDefault();setMark('in');}
      else if(key==='o'){event.preventDefault();setMark('out');}
      else if(key==='s'){event.preventDefault();splitAt(video().currentTime);}
      else if(key==='delete'||key==='backspace'){event.preventDefault();deleteSelected();}
      else if(key==='f'){event.preventDefault();grabFrame();}
    });
    window.addEventListener('dragover',event=>{if([...event.dataTransfer.types||[]].includes('Files')){event.preventDefault();$q('qtDrop').hidden=false;}});
    window.addEventListener('dragleave',event=>{if(!event.relatedTarget)$q('qtDrop').hidden=true;});
    window.addEventListener('drop',event=>{
      $q('qtDrop').hidden=true;
      if(!event.dataTransfer.files.length)return;
      event.preventDefault();
      const file=event.dataTransfer.files[0];
      if(file.path){openQuickTool({path:file.path});return;}
      toast('浏览器拖入拿不到本机路径：请点顶栏「快速修改」选择文件；桌面版可直接拖到窗口。',true);
    });
  }

  window.openQuickTool=openQuickTool;
  window.VDQuickDrop=path=>openQuickTool({path:String(path||'')});

  function groupChildren(rows){
    const groups={};
    for(const row of rows||[]){
      const name=(row.name||'process').replace(/\.exe$/i,'');
      groups[name]=groups[name]||{count:0,mb:0};
      groups[name].count++;groups[name].mb+=Number(row.mb)||0;
    }
    return Object.entries(groups).sort((a,b)=>b[1].mb-a[1].mb);
  }

  function renderMemory(data){
    const groups=groupChildren(data.children);
    const browser=groupChildren(data.browser);
    $q('memoryList').innerHTML=`
      <div class="memory-total"><strong>${(data.total_mb||0).toFixed(0)} MB</strong><span>整个工作台进程树（含浏览器）</span></div>
      <p class="mini-note">主程序 ${(data.own_mb||0).toFixed(0)} MB · 闲置标签 ${data.pages||0} 个</p>
      <div class="memory-rows">${[...groups,...browser].map(([name,v])=>`<div class="memory-row"><span>${esc(name)} × ${v.count}</span><b>${v.mb.toFixed(0)} MB</b></div>`).join('')||'<p class="mini-note">当前没有额外子进程占用。</p>'}</div>`;
  }

  async function loadMemory(){
    try{await ensureToken();const data=await api('/api/memory/status',{timeoutMs:20000});renderMemory(data);return data;}
    catch(error){$q('memoryList').textContent='读取失败：'+error.message;throw error;}
  }

  function wireMemory(){
    const dlg=$q('memoryDialog');if(!dlg||dlg.dataset.bound==='1')return;dlg.dataset.bound='1';
    bindOnce('memoryOpen',async()=>{if(!dlg.open)dlg.showModal();$q('memoryList').textContent='正在读取…';await loadMemory();});
    bindOnce('memoryClose',()=>dlg.close());
    bindOnce('memoryRefresh',loadMemory);
    bindOnce('memoryRelease',async()=>{
      await ensureToken();const button=$q('memoryRelease');button.disabled=true;button.textContent='正在释放…';
      try{const result=await api('/api/memory/release',{method:'POST',timeoutMs:30000});toast(result.message);await loadMemory();}
      catch(error){toast(error.message,true);}finally{button.disabled=false;button.textContent='释放闲置内存';}
    });
  }

  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',wire);else wire();
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',wireMemory);else wireMemory();
  document.addEventListener('DOMContentLoaded',()=>{wire();const dlg=$q('quickDialog');if(dlg){dlg.addEventListener('cancel',()=>{if(qtJob){toast('正在导出，完成后会自动保存',true);}else closeDialog();});}});
  bindOnce('quickOpen',async()=>{
    try{await ensureToken();const picked=await api('/api/pick-video',{method:'POST',timeoutMs:120000});if(picked.path)openQuickTool({path:picked.path});}
    catch(error){toast(error.message,true);}
  });
})();

