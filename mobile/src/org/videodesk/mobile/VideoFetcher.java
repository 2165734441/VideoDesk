package org.videodesk.mobile;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.net.Uri;
import android.os.Environment;
import android.provider.MediaStore;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.net.URLEncoder;
import java.net.UnknownHostException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Turn a Douyin / Bilibili share link into a direct media URL and save the
 * video into the phone gallery. Everything runs on the phone; no desktop.
 *
 * Bilibili: public web-interface view + playurl (html5 platform, single durl).
 * Douyin:   public share page -> window._ROUTER_DATA -> play_addr -> play URL.
 */
final class VideoFetcher {
 static final String UA_PC="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
 static final String UA_MOBILE="Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";
 static final String DOUYIN_REFERER="https://www.douyin.com/";
 static final String BILI_REFERER="https://www.bilibili.com/";
 static final String FOLDER="Movies/VideoDesk";

 interface Progress {
  void onProgress(String stage,long bytes,long total)throws Exception;
  boolean cancelled();
 }

 static final class Media {
  String title="视频";
  String platform="video";
  String url="";
  String quality="";
  final Map<String,String> headers=new LinkedHashMap<>();
  long size=0;
 }

 static final class Resp {
  final String url;
  final HttpURLConnection conn;
  Resp(String u,HttpURLConnection c){url=u;conn=c;}
 }

 /** Pull the first http(s) address out of pasted or shared text. */
 static String extractUrl(String text)throws Exception{
  Matcher m=Pattern.compile("https?://[^\\s<>\"，。]+").matcher(text==null?"":text);
  if(!m.find())throw new Exception("请粘贴抖音或 B 站视频链接");
  return m.group().replaceAll("[.,;!）)]+$","");
 }

 static Media resolve(String text)throws Exception{
  String url=extractUrl(text);
  Uri u=Uri.parse(url);
  String host=(u.getHost()==null?"":u.getHost().toLowerCase(Locale.ROOT));
  if(host.equals("b23.tv")||host.equals("bili2233.cn")||host.equals("bilibili.com")||host.endsWith(".bilibili.com"))
   return resolveBilibili(url);
  if(host.equals("douyin.com")||host.endsWith(".douyin.com")||host.equals("iesdouyin.com")||host.endsWith(".iesdouyin.com")||host.equals("snssdk.com"))
   return resolveDouyin(url);
  throw new Exception("目前只支持抖音或 B 站视频链接");
 }

 // ---------- HTTP ----------

 /** GET with manual redirect following; 3xx targets are resolved against the current URL. */
 static Resp open(String url,String ua,String referer,int timeout)throws IOException{
  String cur=url;
  for(int hop=0;hop<8;hop++){
   HttpURLConnection h=(HttpURLConnection)new URL(cur).openConnection();
   h.setInstanceFollowRedirects(false);
   h.setConnectTimeout(15000);
   h.setReadTimeout(timeout);
   h.setRequestProperty("User-Agent",ua==null||ua.isEmpty()?UA_PC:ua);
   if(referer!=null&&!referer.isEmpty())h.setRequestProperty("Referer",referer);
   h.setRequestProperty("Accept-Language","zh-CN,zh;q=0.9,en;q=0.7");
   int code=h.getResponseCode();
   if(code==301||code==302||code==303||code==307||code==308){
    String loc=h.getHeaderField("Location");
    h.disconnect();
    if(loc==null||loc.isEmpty())throw new IOException("链接跳转缺少地址");
    cur=new URL(new URL(cur),loc).toString();
    continue;
   }
   return new Resp(cur,h);
  }
  throw new IOException("链接跳转次数过多");
 }

 static JSONObject getJson(String url,String ua,String referer)throws Exception{
  Resp r=open(url,ua,referer,20000);
  try{
   int code=r.conn.getResponseCode();
   if(code!=200)throw new Exception("平台接口返回 HTTP "+code);
   String body=readAll(r.conn.getInputStream());
   try{return new JSONObject(body);}
   catch(JSONException e){throw new Exception("平台接口返回了无法解析的数据");}
  }finally{r.conn.disconnect();}
 }

 static String readAll(InputStream raw)throws IOException{
  try(InputStream in=raw){
   ByteArrayOutputStream b=new ByteArrayOutputStream();
   byte[] buf=new byte[16384];
   int n;
   while((n=in.read(buf))!=-1){
    b.write(buf,0,n);
    if(b.size()>8*1024*1024)throw new IOException("响应内容过大");
   }
   return new String(b.toByteArray(),"UTF-8");
  }
 }

 // ---------- Bilibili ----------

 static Media resolveBilibili(String url)throws Exception{
  String finalUrl=url;
  String host=hostOf(url);
  if(host.equals("b23.tv")||host.equals("bili2233.cn")){
   Resp r=open(url,UA_PC,BILI_REFERER,20000);
   try{finalUrl=r.url;}finally{r.conn.disconnect();}
  }
  String bvid="",aid="";
  Matcher bv=Pattern.compile("(BV[0-9A-Za-z]{10})").matcher(finalUrl);
  if(bv.find())bvid=bv.group(1);
  Matcher av=Pattern.compile("/video/av(\\d{1,15})",Pattern.CASE_INSENSITIVE).matcher(finalUrl);
  if(av.find())aid=av.group(1);
  if(bvid.isEmpty()&&aid.isEmpty())throw new Exception("没有从链接里找到 B 站视频编号");
  int page=1;
  Matcher pm=Pattern.compile("[?&]p=(\\d{1,3})").matcher(finalUrl);
  if(pm.find())try{page=Math.max(1,Integer.parseInt(pm.group(1)));}catch(Exception ignored){}
  String viewUrl="https://api.bilibili.com/x/web-interface/view?"+(bvid.isEmpty()?"aid="+aid:"bvid="+bvid);
  JSONObject view=getJson(viewUrl,UA_PC,BILI_REFERER);
  if(view.optInt("code",-1)!=0)throw new Exception("B 站接口返回错误："+view.optString("message","无法读取视频信息"));
  JSONObject data=view.optJSONObject("data");
  if(data==null)throw new Exception("B 站没有返回视频信息");
  String title=data.optString("title","B站视频");
  String cid=data.optString("cid","");
  String aidStr=data.optString("aid","");
  JSONArray pages=data.optJSONArray("pages");
  if(pages!=null&&pages.length()>1){
   if(page>pages.length())page=1;
   JSONObject p=pages.optJSONObject(page-1);
   if(p!=null){
    cid=p.optString("cid",cid);
    String part=p.optString("part","");
    if(!part.isEmpty())title=title+" P"+page+" "+part;
   }
  }
  if(cid.isEmpty())throw new Exception("B 站没有返回视频分段编号");
  String pageUrl="https://www.bilibili.com/video/"+(bvid.isEmpty()?"av"+aidStr:bvid);
  String playUrl="https://api.bilibili.com/x/player/playurl?"+(bvid.isEmpty()?"aid="+aidStr:"bvid="+bvid)
   +"&cid="+cid+"&qn=64&fnval=1&fnver=0&fourk=0&platform=html5&high_quality=1";
  JSONObject play=getJson(playUrl,UA_PC,pageUrl);
  if(play.optInt("code",-1)!=0)throw new Exception("B 站取流失败："+play.optString("message","接口错误"));
  JSONObject pd=play.optJSONObject("data");
  JSONArray durl=pd==null?null:pd.optJSONArray("durl");
  if(durl==null||durl.length()==0)throw new Exception("B 站没有返回可下载的视频（可能需要登录或视频受限）");
  if(durl.length()>1)throw new Exception("这条 B 站视频分成 "+durl.length()+" 段，手机端暂不合并，请点“发送到电脑”下载");
  JSONObject part=durl.optJSONObject(0);
  String direct=part==null?"":part.optString("url","");
  if(!direct.startsWith("http"))throw new Exception("B 站返回的视频地址无效");
  Media m=new Media();
  m.platform="bilibili";
  m.title=cleanTitle(title);
  m.url=direct;
  m.size=part.optLong("size",0);
  m.headers.put("User-Agent",UA_PC);
  m.headers.put("Referer",pageUrl+"/");
  int q=pd.optInt("quality",0);
  m.quality=q>=80?"1080P":q>=64?"720P":q>=32?"480P":"360P";
  return m;
 }

 // ---------- Douyin ----------

 static Media resolveDouyin(String url)throws Exception{
  String expanded=url;
  Resp r=open(url,UA_MOBILE,DOUYIN_REFERER,20000);
  try{expanded=r.url;}finally{r.conn.disconnect();}
  String kind="",id="";
  Matcher mm=Pattern.compile("/(?:share/)?(video|note)/(\\d{5,30})").matcher(expanded);
  if(mm.find()){kind=mm.group(1);id=mm.group(2);}
  if(id.isEmpty()){
   Matcher dm=Pattern.compile("[?&](?:modal_id|vid|aweme_id)=(\\d{5,30})").matcher(expanded);
   if(dm.find()){kind="video";id=dm.group(1);}
  }
  if(id.isEmpty())throw new Exception("这条分享链接不是抖音视频（可能是主播主页、直播或店铺）");
  if("note".equals(kind))throw new Exception("这条是抖音图文作品，没有视频可下载");
  String share="https://www.iesdouyin.com/share/video/"+id+"/";
  Resp page=open(share,UA_MOBILE,"https://www.iesdouyin.com/",20000);
  String html;
  try{
   int code=page.conn.getResponseCode();
   if(code!=200)throw new Exception("抖音分享页返回 HTTP "+code);
   html=readAll(page.conn.getInputStream());
  }finally{page.conn.disconnect();}
  JSONObject data=findRouterData(html);
  JSONObject item=findVideoItem(data);
  if(item==null)throw new Exception("抖音没有返回这条视频的数据（可能已删除、仅自己可见或需要验证）");
  JSONObject video=item.optJSONObject("video");
  if(video==null)throw new Exception("这条作品没有视频");
  JSONObject play=video.optJSONObject("play_addr");
  if(play==null)throw new Exception("抖音没有返回视频播放地址");
  String uri=play.optString("uri","");
  String direct="";
  JSONArray urls=play.optJSONArray("url_list");
  if(urls!=null)for(int i=0;i<urls.length();i++){
   String u=urls.optString(i,"");
   if(u.startsWith("http")){direct=u;break;}
  }
  if(!direct.isEmpty())direct=direct.replace("/playwm/","/play/");
  if(!direct.startsWith("http")&&!uri.isEmpty())
   direct="https://aweme.snssdk.com/aweme/v1/play/?video_id="+URLEncoder.encode(uri,"UTF-8")+"&ratio=1080p&line=0";
  if(!direct.startsWith("http"))throw new Exception("抖音没有返回可下载的视频地址");
  Media m=new Media();
  m.platform="douyin";
  m.title=cleanTitle(item.optString("desc","抖音视频"));
  m.url=direct;
  m.size=play.optLong("data_size",0);
  m.headers.put("User-Agent",UA_MOBILE);
  m.headers.put("Referer",DOUYIN_REFERER);
  return m;
 }

 /** Extract the JSON object assigned to window._ROUTER_DATA by brace matching. */
 static JSONObject findRouterData(String html)throws Exception{
  int key=html.indexOf("_ROUTER_DATA");
  if(key<0)throw new Exception("抖音分享页没有内嵌视频数据（可能需要验证）");
  int start=html.indexOf('{',key);
  if(start<0)throw new Exception("抖音分享页数据格式异常");
  int depth=0,end=-1;
  boolean inStr=false,esc=false;
  for(int i=start;i<html.length();i++){
   char ch=html.charAt(i);
   if(inStr){
    if(esc)esc=false;
    else if(ch=='\\')esc=true;
    else if(ch=='"')inStr=false;
   }else{
    if(ch=='"')inStr=true;
    else if(ch=='{')depth++;
    else if(ch=='}'){depth--;if(depth==0){end=i+1;break;}}
   }
  }
  if(end<0)throw new Exception("抖音分享页数据不完整");
  try{return new JSONObject(html.substring(start,end));}
  catch(JSONException e){throw new Exception("抖音分享页数据无法解析");}
 }

 static JSONObject findVideoItem(JSONObject data){
  if(data==null)return null;
  JSONObject loader=data.optJSONObject("loaderData");
  if(loader!=null){
   Iterator<String> keys=loader.keys();
   while(keys.hasNext()){
    JSONObject page=loader.optJSONObject(keys.next());
    if(page==null)continue;
    JSONObject item=firstItem(page.optJSONObject("videoInfoRes"));
    if(item!=null&&item.optJSONObject("video")!=null)return item;
   }
  }
  return deepFind(data,0);
 }

 static JSONObject firstItem(JSONObject res){
  if(res==null)return null;
  JSONArray list=res.optJSONArray("item_list");
  return list!=null&&list.length()>0?list.optJSONObject(0):null;
 }

 static JSONObject deepFind(Object value,int depth){
  if(value==null||depth>8)return null;
  if(value instanceof JSONObject){
   JSONObject o=(JSONObject)value;
   if(o.has("videoInfoRes")||o.has("item_list")){
    JSONObject res=o.has("videoInfoRes")?o.optJSONObject("videoInfoRes"):o;
    JSONObject item=firstItem(res);
    if(item!=null&&item.optJSONObject("video")!=null)return item;
   }
   Iterator<String> it=o.keys();
   while(it.hasNext()){JSONObject found=deepFind(o.opt(it.next()),depth+1);if(found!=null)return found;}
  }else if(value instanceof JSONArray){
   JSONArray a=(JSONArray)value;
   for(int i=0;i<a.length();i++){JSONObject found=deepFind(a.opt(i),depth+1);if(found!=null)return found;}
  }
  return null;
 }

 // ---------- download ----------

 static Uri download(Context c,Media m,Progress p)throws Exception{
  ContentResolver resolver=c.getContentResolver();
  String name=fileName(m);
  if(c.getExternalFilesDir(Environment.DIRECTORY_MOVIES)==null)throw new Exception("手机存储暂不可用");
  long free=c.getExternalFilesDir(Environment.DIRECTORY_MOVIES).getUsableSpace();
  if(m.size>0&&free>0&&free<m.size+256L*1024*1024)
   throw new Exception("手机空间不足：还需要约 "+((m.size+256L*1024*1024)/1048576)+" MB");
  ContentValues values=new ContentValues();
  values.put(MediaStore.Video.Media.DISPLAY_NAME,name);
  values.put(MediaStore.Video.Media.MIME_TYPE,"video/mp4");
  values.put(MediaStore.Video.Media.RELATIVE_PATH,FOLDER);
  values.put(MediaStore.Video.Media.IS_PENDING,1);
  Uri uri=resolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI,values);
  if(uri==null)throw new Exception("无法在手机相册创建文件");
  boolean ok=false;
  try{
   Exception last=null;
   for(int attempt=0;attempt<2&&!ok;attempt++){
    if(p.cancelled())throw new Exception("已取消");
    HttpURLConnection conn=null;
    try{
     Resp r=open(m.url,m.headers.get("User-Agent"),m.headers.get("Referer"),30000);
     conn=r.conn;
     int code=conn.getResponseCode();
     if(code!=200)throw new IOException("视频服务器返回 HTTP "+code);
     String ct=conn.getContentType();
     if(ct!=null&&ct.toLowerCase(Locale.ROOT).startsWith("text/"))throw new IOException("视频地址返回的不是视频文件");
     long total=conn.getContentLengthLong();
     if(total<=0)total=m.size;
     byte[] buf=new byte[262144];
     long sum=0,lastTick=0;
     int n;
     try(InputStream in=conn.getInputStream();OutputStream out=resolver.openOutputStream(uri)){
      if(out==null)throw new IOException("无法写入手机相册");
      while((n=in.read(buf))!=-1){
       if(p.cancelled())throw new IOException("已取消");
       out.write(buf,0,n);
       sum+=n;
       long now=System.currentTimeMillis();
       if(now-lastTick>400){lastTick=now;p.onProgress("downloading",sum,total);}
      }
      out.flush();
     }
     if(sum<=0)throw new IOException("视频文件为空");
     if(total>0&&sum<total*95/100)throw new IOException("视频没有下载完整（"+sum+"/"+total+" 字节）");
     values.clear();
     values.put(MediaStore.Video.Media.IS_PENDING,0);
     resolver.update(uri,values,null,null);
     p.onProgress("done",sum,total>0?total:sum);
     ok=true;
    }catch(Exception e){
     last=e;
     if(p.cancelled())break;
     if(attempt==0)try{Thread.sleep(800);}catch(InterruptedException ignored){}
    }finally{if(conn!=null)conn.disconnect();}
   }
   if(!ok)throw last==null?new Exception("下载失败"):new Exception(friendly(last),last);
   return uri;
  }finally{
   if(!ok)try{resolver.delete(uri,null,null);}catch(Exception ignored){}
  }
 }

 static String friendly(Exception e){
  Throwable t=e;
  while(t.getCause()!=null&&t.getCause()!=t)t=t.getCause();
  if(t instanceof UnknownHostException)return "网络不可用，请检查手机网络";
  if(t instanceof SocketTimeoutException)return "网络超时，请重试";
  String msg=t.getMessage();
  return msg==null||msg.trim().isEmpty()?"网络或服务器异常":msg;
 }

 static String hostOf(String url){
  try{
   String h=Uri.parse(url).getHost();
   return h==null?"":h.toLowerCase(Locale.ROOT);
  }catch(Exception e){return "";}
 }

 static String cleanTitle(String raw){
  String t=raw==null?"":raw;
  t=t.replaceAll("\\p{Cntrl}"," ");
  t=t.replaceAll("\\s+"," ").trim();
  if(t.length()>60)t=t.substring(0,60).trim();
  return t;
 }

 static String fileName(Media m){
  String t=cleanTitle(m.title);
  t=t.replaceAll("[\\\\/:*?\"<>|]"," ").replace('#',' ').replaceAll("\\s+"," ").trim();
  if(t.length()>40)t=t.substring(0,40).trim();
  if(t.isEmpty())t="视频";
  return "VideoDesk-"+(m.platform==null?"video":m.platform)+"-"
   +new SimpleDateFormat("yyyyMMdd-HHmmss",Locale.ROOT).format(new Date())+"-"+t+".mp4";
 }
}