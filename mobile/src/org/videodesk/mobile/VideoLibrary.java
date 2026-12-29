package org.videodesk.mobile;
import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import org.json.*;
import java.io.*;
import java.security.*;
import java.util.*;

/** Persistent local receipts; the original stays on the phone unless the verified-delete switch is on. */
final class VideoLibrary {
 static volatile int uploadedVersion=0;
 static File work(Context c){File d=new File(c.getExternalFilesDir(Environment.DIRECTORY_MOVIES),"pending");d.mkdirs();return d;}
 static synchronized JSONArray all(Context c){try{return new JSONArray(new String(java.nio.file.Files.readAllBytes(new File(c.getFilesDir(),"recordings.json").toPath()),java.nio.charset.StandardCharsets.UTF_8));}catch(Exception e){return new JSONArray();}}
 static synchronized void saveAll(Context c,JSONArray a)throws Exception{File dest=new File(c.getFilesDir(),"recordings.json"),tmp=new File(c.getFilesDir(),"recordings.tmp");try(FileOutputStream f=new FileOutputStream(tmp)){f.write(a.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8));f.getFD().sync();}java.nio.file.Files.move(tmp.toPath(),dest.toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);}
 static synchronized void put(Context c,JSONObject value)throws Exception{JSONArray a=all(c);boolean found=false;for(int i=0;i<a.length();i++)if(value.getString("id").equals(a.getJSONObject(i).optString("id"))){a.put(i,value);found=true;break;}if(!found)a.put(value);saveAll(c,a);}
 static synchronized int countAnchor(Context c,String anchorId){JSONArray a=all(c);int n=0;for(int i=0;i<a.length();i++){JSONObject j=a.optJSONObject(i);if(j!=null&&anchorId.equals(j.optString("anchor_id")))n++;}return n;}
 /** True when the phone still has this exact file; deleted gallery items must not block later uploads. */
 static boolean valid(Context c,JSONObject j){
  String uri=j.optString("uri");if(uri.isEmpty())return false;
  try(ParcelFileDescriptor f=c.getContentResolver().openFileDescriptor(Uri.parse(uri),"r")){
   long size=f==null?-1:f.getStatSize(),declared=j.optLong("size",0);
   return size>0&&(declared<=0||size==declared);
  }catch(Exception e){return false;}
 }
 /** Drop receipts whose phone file was already deleted or is incomplete. */
 static synchronized int cleanup(Context c){
  JSONArray a=all(c),keep=new JSONArray();int removed=0;
  for(int i=0;i<a.length();i++){
   JSONObject j=a.optJSONObject(i);if(j==null){removed++;continue;}
   if(j.optBoolean("deleted")||!valid(c,j)){removed++;continue;}
   keep.put(j);
  }
  if(removed>0)try{saveAll(c,keep);}catch(Exception ignored){}
  return removed;
 }
 /** Delete every local replay of one anchor (phone gallery + metadata + interrupted raw files). */
 static synchronized int deleteAnchor(Context c,String anchorId){
  JSONArray a=all(c),keep=new JSONArray();int removed=0;
  for(int i=0;i<a.length();i++){
   JSONObject j=a.optJSONObject(i);if(j==null)continue;
   if(!anchorId.equals(j.optString("anchor_id"))){keep.put(j);continue;}
   String uri=j.optString("uri");
   if(!uri.isEmpty())try{c.getContentResolver().delete(Uri.parse(uri),null,null);}catch(Exception ignored){}
   removed++;
  }
  try{saveAll(c,keep);}catch(Exception ignored){}
  if(!StreamService.captures.containsKey(anchorId)){
   File[] pending=work(c).listFiles((d,n)->n.endsWith(".json"));
   if(pending!=null)for(File f:pending)try{
    JSONObject m=new JSONObject(new String(java.nio.file.Files.readAllBytes(f.toPath()),java.nio.charset.StandardCharsets.UTF_8));
    if(anchorId.equals(m.optString("anchor_id"))){
     new File(f.getParentFile(),m.getString("id")+".flv").delete();f.delete();
    }
   }catch(Exception ignored){}
  }
  return removed;
 }
 static void skip(InputStream in,long n)throws IOException{while(n>0){long got=in.skip(n);if(got>0){n-=got;continue;}if(in.read()<0)throw new EOFException("文件长度不足");n--;}}
 static String hash(Context c,Uri uri)throws Exception{MessageDigest digest=MessageDigest.getInstance("SHA-256");try(InputStream in=c.getContentResolver().openInputStream(uri)){if(in==null)throw new IOException("无法读取手机视频");byte[] b=new byte[262144];int n;while((n=in.read(b))!=-1)digest.update(b,0,n);}StringBuilder out=new StringBuilder();for(byte v:digest.digest())out.append(String.format(Locale.ROOT,"%02x",v&255));return out.toString();}
 static void register(Context c,Uri uri,String name,String anchor,long duration)throws Exception{register(c,uri,name,anchor,duration,0,"screen");}
 static void register(Context c,Uri uri,String name,String anchor,long duration,int fps,String quality)throws Exception{try(ParcelFileDescriptor f=c.getContentResolver().openFileDescriptor(uri,"r")){JSONObject j=new JSONObject().put("id",UUID.randomUUID().toString().replace("-","")).put("uri",uri.toString()).put("name",name).put("anchor_id",anchor).put("size",f==null?0:f.getStatSize()).put("duration_ms",duration).put("sha256",hash(c,uri)).put("fps",fps).put("quality",quality).put("uploaded",false);put(c,j);}}
 /** Add recordings already in Movies/VideoDesk that predate the receipt file (or came from an older build). */
 static int reconcile(Context c){
  Set<String> known=new HashSet<>();JSONArray existing=all(c);
  for(int i=0;i<existing.length();i++){JSONObject j=existing.optJSONObject(i);if(j!=null)known.add(j.optString("uri"));}
  int added=0;
  try(Cursor cur=c.getContentResolver().query(MediaStore.Video.Media.EXTERNAL_CONTENT_URI,
      new String[]{MediaStore.Video.Media._ID,MediaStore.Video.Media.SIZE,MediaStore.Video.Media.DURATION},
      MediaStore.Video.Media.RELATIVE_PATH+" LIKE ? AND "+MediaStore.Video.Media.DISPLAY_NAME+" LIKE ?",
      new String[]{"Movies/VideoDesk%","VideoDesk-%.mp4"},MediaStore.Video.Media.DATE_ADDED+" ASC")){
   if(cur!=null)while(cur.moveToNext()){
    Uri uri=ContentUris.withAppendedId(MediaStore.Video.Media.EXTERNAL_CONTENT_URI,cur.getLong(0));
    if(known.contains(uri.toString()))continue;
    long size=cur.getLong(1),duration=cur.getLong(2);if(size<=1024)continue;
    try{
     // Store a receipt so the normal upload loop can verify and transfer this file.
     JSONObject j=new JSONObject().put("id",UUID.randomUUID().toString().replace("-","")).put("uri",uri.toString())
       .put("name","手机录播").put("anchor_id","").put("size",size).put("duration_ms",duration)
       .put("sha256",hash(c,uri)).put("fps",0).put("quality","origin").put("uploaded",false);
     put(c,j);known.add(uri.toString());added++;
    }catch(Exception e){Detector.log("整理手机视频失败 "+uri+"："+e);}
   }
  }catch(Exception e){Detector.log("查询手机视频失败："+e);}
  if(added>0)Detector.log("整理手机视频：新增 "+added+" 段待传");
  return added;
 }
 static void finish(Context c,File raw,JSONObject meta)throws Exception{
  ContentValues v=new ContentValues();String file="VideoDesk-"+new java.text.SimpleDateFormat("yyyyMMdd-HHmmss",Locale.ROOT).format(new Date())+"-"+meta.getString("id").substring(0,8)+".mp4";
  v.put(MediaStore.Video.Media.DISPLAY_NAME,file);v.put(MediaStore.Video.Media.MIME_TYPE,"video/mp4");v.put(MediaStore.Video.Media.RELATIVE_PATH,"Movies/VideoDesk");v.put(MediaStore.Video.Media.IS_PENDING,1);
  Uri uri=c.getContentResolver().insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI,v);if(uri==null)throw new IOException("无法创建手机回放");boolean valid=false;
  try{long duration;try(ParcelFileDescriptor f=c.getContentResolver().openFileDescriptor(uri,"rw")){duration=FlvMp4.convert(raw,f.getFileDescriptor());}
   v.clear();v.put(MediaStore.Video.Media.IS_PENDING,0);v.put(MediaStore.Video.Media.DURATION,duration);c.getContentResolver().update(uri,v,null,null);
   register(c,uri,meta.optString("name","主播"),meta.optString("anchor_id"),duration,
    c.getSharedPreferences("desk",0).getInt("record_fps",0),
    c.getSharedPreferences("desk",0).getString("record_quality","standard"));valid=true;c.getSharedPreferences("desk",0).edit().putString("last_video",uri.toString()).apply();
  }finally{if(!valid)c.getContentResolver().delete(uri,null,null);}
  java.nio.file.Files.deleteIfExists(raw.toPath());java.nio.file.Files.deleteIfExists(new File(raw.getParentFile(),meta.getString("id")+".json").toPath());
 }
 static void recover(Context c){File[] files=work(c).listFiles((d,n)->n.endsWith(".json"));if(files==null)return;for(File f:files)try{JSONObject m=new JSONObject(new String(java.nio.file.Files.readAllBytes(f.toPath()),java.nio.charset.StandardCharsets.UTF_8));File raw=new File(f.getParentFile(),m.getString("id")+".flv");if(!StreamService.rawIds.contains(m.getString("id"))&&raw.isFile()&&raw.length()>1024)finish(c,raw,m);}catch(Exception ignored){/* Retain interrupted originals for later recovery. */}}
 static void resetUploads(Context c){cleanup(c);JSONArray a=all(c);for(int i=0;i<a.length();i++)try{JSONObject j=a.getJSONObject(i);j.put("uploaded",false);j.remove("delete_prompted");j.remove("uploaded_at");j.remove("computer_job");}catch(Exception ignored){}try{saveAll(c,a);}catch(Exception ignored){}}
 /** True while at least one existing phone file still needs uploading. */
 static boolean hasPendingUploads(Context c){
  JSONArray a=all(c);
  for(int i=0;i<a.length();i++){
   JSONObject j=a.optJSONObject(i);if(j==null)continue;
   if(!j.optBoolean("uploaded")&&!j.optBoolean("deleted")&&valid(c,j))return true;
  }
  return false;
 }
 /** Uploaded files still on the phone that the user has not answered keep/delete for. */
 static JSONArray uploadsAwaitingDecision(Context c){
  JSONArray a=all(c),out=new JSONArray();
  for(int i=0;i<a.length();i++){
   JSONObject j=a.optJSONObject(i);if(j==null)continue;
   if(!j.optBoolean("uploaded")||j.optBoolean("deleted")||j.optBoolean("delete_prompted"))continue;
   if(!valid(c,j))continue;
   out.put(j);
  }
  return out;
 }
 static synchronized void markPrompted(Context c,Collection<String> ids){
  if(ids==null||ids.isEmpty())return;
  JSONArray a=all(c);
  for(int i=0;i<a.length();i++)try{JSONObject j=a.getJSONObject(i);if(ids.contains(j.optString("id")))j.put("delete_prompted",true);}catch(Exception ignored){}
  try{saveAll(c,a);}catch(Exception ignored){}
 }
 /** Delete only the files whose upload+verification the user explicitly confirmed. */
 static synchronized int deleteUploaded(Context c,Collection<String> ids){
  if(ids==null||ids.isEmpty())return 0;
  JSONArray a=all(c),keep=new JSONArray();int deleted=0;
  for(int i=0;i<a.length();i++){
   JSONObject j=a.optJSONObject(i);if(j==null)continue;
   if(!ids.contains(j.optString("id"))){keep.put(j);continue;}
   String uri=j.optString("uri");boolean ok=!valid(c,j);
   if(!ok&&!uri.isEmpty())try{ok=c.getContentResolver().delete(Uri.parse(uri),null,null)>0;}catch(Exception ignored){}
   if(!ok&&!valid(c,j))ok=true;
   if(ok)deleted++;else{try{j.put("delete_error",true);}catch(Exception ignored){}keep.put(j);}
  }
  try{saveAll(c,keep);}catch(Exception ignored){}
  return deleted;
 }
 /** Remove one broken receipt so it can never block later files in the queue. */
 static synchronized void drop(Context c,String id){
  JSONArray a=all(c),keep=new JSONArray();
  for(int i=0;i<a.length();i++){JSONObject j=a.optJSONObject(i);if(j!=null&&!id.equals(j.optString("id")))keep.put(j);}
  try{saveAll(c,keep);}catch(Exception ignored){}
 }
 static String transfer(Context c)throws Exception{
  cleanup(c);
  JSONArray a=all(c);int waiting=0,uploadedNow=0,removed=0,skipped=0;
  boolean remove=c.getSharedPreferences("desk",0).getBoolean("delete_uploaded",false);
  for(int i=0;i<a.length();i++){
   JSONObject j=a.getJSONObject(i);
   if(j.optBoolean("uploaded")||j.optBoolean("deleted"))continue;
   if(!valid(c,j)){drop(c,j.getString("id"));skipped++;continue;}
   waiting++;
   String id=j.getString("id");
   try{
    JSONObject receipt=Bridge.call(c,"/v1/recordings/begin",j);
    if(!receipt.optBoolean("done")){
     long offset=receipt.getLong("offset"),size=j.getLong("size");
     if(offset<0||offset>size)throw new IOException("电脑返回的续传位置无效");
     try(InputStream in=c.getContentResolver().openInputStream(Uri.parse(j.getString("uri")))){
      if(in==null)throw new FileNotFoundException("手机原文件不存在");
      skip(in,offset);byte[] b=new byte[4*1024*1024];
      while(offset<size){
       int n=0,wanted=(int)Math.min(b.length,size-offset);
       while(n<wanted){int count=in.read(b,n,wanted-n);if(count<0)throw new EOFException("手机原文件不完整");n+=count;}
       offset=Bridge.chunk(c,id,offset,b,n).getLong("offset");
       StreamService.transferMessage="正在传到电脑："+(offset/1024/1024)+" / "+(size/1024/1024)+" MB";
      }
     }
     receipt=Bridge.call(c,"/v1/recordings/complete",new JSONObject().put("id",id));
    }
    if(receipt.optBoolean("done")){
     j.put("uploaded",true).put("computer_job",receipt.optString("job")).put("uploaded_at",System.currentTimeMillis());
     if(remove){
      boolean ok=false;
      try{ok=c.getContentResolver().delete(Uri.parse(j.getString("uri")),null,null)>0;}catch(Exception ignored){}
      if(ok||!valid(c,j)){j.put("deleted",true).put("uri","");removed++;}else j.put("delete_error",true);
     }
     put(c,j);uploadedNow++;uploadedVersion++;
    }
   }catch(FileNotFoundException|SecurityException missing){
    // A missing local file cannot ever succeed: drop its receipt and move on.
    drop(c,id);skipped++;
   }catch(EOFException incomplete){
    // The gallery file changed underneath us; leave it for the user, do not stall the queue.
    drop(c,id);skipped++;
   }
  }
  if(uploadedNow>0)return "传输完成：已把 "+uploadedNow+" 段视频传到电脑"+(removed>0?"并删除手机原片":"");
  if(skipped>0&&waiting==0)return "已清理手机失效记录，没有待传视频";
  int pendingDecision=uploadsAwaitingDecision(c).length();
  if(pendingDecision>0)return "传输完成：已传到电脑，等待确认是否删除手机原片";
  return "回放同步完成";
 }
}