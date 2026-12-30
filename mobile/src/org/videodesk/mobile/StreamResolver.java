package org.videodesk.mobile;
import android.webkit.*;
import org.json.*;
import java.util.*;

/** Resolve each requested anchor independently; never use the displayed neighbour room. */
final class StreamResolver {
 final MainActivity owner;final WebView view;final ArrayDeque<JSONObject> queue=new ArrayDeque<>();JSONObject current;int generation=0;long deadline,started;String script,mobileAgent;
 StreamResolver(MainActivity a,WebView v)throws Exception{owner=a;view=v;mobileAgent=v.getSettings().getUserAgentString();try(java.io.InputStream in=a.getAssets().open("live-resolver.js")){java.io.ByteArrayOutputStream b=new java.io.ByteArrayOutputStream();byte[] bytes=new byte[8192];int n;while((n=in.read(bytes))!=-1)b.write(bytes,0,n);script=b.toString("UTF-8");}WebSettings s=v.getSettings();s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);s.setAllowFileAccess(false);s.setAllowContentAccess(false);s.setMediaPlaybackRequiresUserGesture(true);v.setWebViewClient(new WebViewClient(){public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r){String scheme=r.getUrl().getScheme();return !"https".equals(scheme)&&!"http".equals(scheme);}});}
 void add(JSONObject a){String id=a.optString("id");if(StreamService.captures.containsKey(id)){owner.status.setText("这位主播已经在录制");return;}if(current!=null&&current.optString("id").equals(id))return;for(JSONObject q:queue)if(q.optString("id").equals(id))return;if(queue.size()+StreamService.captures.size()+(current==null?0:1)>=StreamService.limit){owner.status.setText("手机最多同时录制 "+StreamService.limit+" 位主播，请先停止一路或提高上限");return;}queue.add(a);next();}
 /** Resolve the same public room for audio-only listening; never starts a second recording. */
 void listen(JSONObject a){
  try{
   // Listening is an explicit user action: do not sit behind automatic
   // offline checks (each can hold the shared WebView for up to 30 s).
   if(current!=null&&!StreamService.captures.containsKey(current.optString("id"))){generation++;current=null;view.stopLoading();}
   queue.removeIf(q->!q.optBoolean("_listen"));
   JSONObject copy=new JSONObject(a.toString());copy.put("_listen",true);queue.addFirst(copy);next();
  }
  catch(Exception e){owner.status.setText("无法读取这一路的音频地址："+e.getMessage());}
 }
 void cancel(String id){queue.removeIf(a->id.equals(a.optString("id")));if(current!=null&&id.equals(current.optString("id"))){generation++;current=null;view.stopLoading();next();}StreamService.stop(id);}
 void cancelAll(){queue.clear();generation++;current=null;view.stopLoading();StreamService.resolverMessage="";StreamService.stopAll();}
 void next(){
  if(current!=null)return;
  if(queue.isEmpty()){started=0;return;}
  final JSONObject anchor=current=queue.removeFirst();
  deadline=System.currentTimeMillis()+30000;
  started=System.currentTimeMillis();
  final int gen=++generation;
  final String url=anchor.optString("url");
  view.getSettings().setUserAgentString((url.contains("/user/")||url.contains("live.douyin.com")||url.contains("webcast.amemv.com"))?LiveHttpResolver.UA:mobileAgent);
  view.loadUrl(url);
  StreamService.resolverMessage=(anchor.optBoolean("_listen")?"读取 ":"正在开始 ")+label(anchor)+(anchor.optBoolean("_listen")?" 的音频流":" 的独立视频流");
  owner.status.setText(StreamService.resolverMessage);
  owner.handler.postDelayed(()->poll(gen),2500);
  // Race a fast native HTTP reader against the WebView. This both shortens the
  // normal start time and recovers when the WebView is stuck on a stale share
  // page after a live room reconnects with a new room id.
  final String quality=owner.getSharedPreferences("desk",0).getString("record_quality","standard");
  final String cookie=CookieManager.getInstance().getCookie("https://live.douyin.com");
  final String cookieHeader=cookie==null?"":cookie;
  Thread reader=new Thread(()->{
   final JSONObject found=LiveHttpResolver.resolve(url,quality,cookieHeader);
   if(found==null)return;
   owner.handler.post(()->{
    if(gen!=generation||current!=anchor)return;
    acceptNative(anchor,found,cookieHeader);
   });
  },"LiveHttpResolve");
  reader.setDaemon(true);
  reader.start();
 }
 /** Consume a fast native HTTP hit; unknown/offline pages stay with the WebView resolver. */
 void acceptNative(JSONObject anchor,JSONObject found,String fallbackCookie){
  String stream=found.optString("stream_url"),hls=found.optString("hls_url"),page=found.optString("page_url");
  String cookie=CookieManager.getInstance().getCookie(page.isEmpty()?view.getUrl():page);
  if(cookie==null||cookie.isEmpty())cookie=fallbackCookie;
  if(anchor.optBoolean("_listen")){
   String play=hls.isEmpty()?stream:hls;
   if(play.isEmpty())return;
   generation++;current=null;view.stopLoading();StreamService.markDetectOk();
   owner.startListening(anchor,play,cookie,LiveHttpResolver.UA,!hls.isEmpty(),stream);
   StreamService.resolverMessage="";next();return;
  }
  if(stream.isEmpty())return;
  generation++;current=null;view.stopLoading();StreamService.markDetectOk();
  StreamService.record(owner,anchor,stream,cookie,LiveHttpResolver.UA);
  StreamService.resolverMessage="";owner.status.setText("已开始手机录制："+anchor.optString("name")+"；可继续选择其他主播");
  next();
 }
 void poll(int gen){if(current==null||gen!=generation)return;if(System.currentTimeMillis()>deadline){fail("未取得可录制的视频流，请检查手机网络／登录状态，或使用屏幕录制");return;}
  // Keep the clock running even when a page never calls back; otherwise one
  // stuck load would freeze every later check for the whole session.
  owner.handler.postDelayed(()->poll(gen),2000);
  JSONObject anchor=current;String expected=anchor.optString("url");String quality=owner.getSharedPreferences("desk",0).getString("record_quality","standard");view.evaluateJavascript(script.replace("__EXPECTED__",JSONObject.quote(expected)).replace("__QUALITY__",JSONObject.quote(quality)),raw->{if(gen!=generation||current!=anchor)return;try{Object parsed=new JSONTokener(raw).nextValue();if(parsed instanceof String){JSONObject r=new JSONObject((String)parsed);String url=r.optString("stream_url");if("offline".equals(r.optString("state"))){StreamService.markDetectOk();fail("这位主播当前未开播");return;}
     String cookie=CookieManager.getInstance().getCookie(view.getUrl());
     if(anchor.optBoolean("_listen")){
      String hls=r.optString("hls_url");String play=hls.isEmpty()?url:hls;
      if(play.isEmpty()){fail("这一路没有可用的音频地址");return;}
      owner.startListening(anchor,play,cookie,view.getSettings().getUserAgentString(),!hls.isEmpty(),url);StreamService.resolverMessage="";current=null;next();return;
     }
     if(!url.isEmpty()){
     StreamService.markDetectOk();
     StreamService.record(owner,anchor,url,cookie,view.getSettings().getUserAgentString());StreamService.resolverMessage="";owner.status.setText("已开始手机录制："+anchor.optString("name")+"；可继续选择其他主播");current=null;next();return;}
    String room=r.optString("room_url");if(!room.isEmpty()&&!room.equals(view.getUrl())){view.getSettings().setUserAgentString(mobileAgent);view.loadUrl(room);}
   }}catch(Exception ignored){}});}
 static String label(JSONObject a){String n=a.optString("name").trim();return n.isEmpty()?"主播":n;}
 void fail(String message){StreamService.resolverMessage=label(current)+"："+message;owner.status.setText(StreamService.resolverMessage);current=null;next();}
 /** Drop whatever is stuck and move on, so one bad page cannot stall every later check. */
 void forceNext(){generation++;current=null;view.stopLoading();next();}
 void destroy(){generation++;current=null;queue.clear();StreamService.resolverMessage="";view.destroy();}
}
