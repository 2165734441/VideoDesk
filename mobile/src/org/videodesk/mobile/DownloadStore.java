package org.videodesk.mobile;

import android.content.Context;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.util.UUID;

/** Receipt list of videos fetched straight to the phone (newest first, max 50). */
final class DownloadStore {
 static synchronized JSONArray all(Context c){
  try{
   byte[] raw=Files.readAllBytes(new File(c.getFilesDir(),"downloads.json").toPath());
   return new JSONArray(new String(raw,StandardCharsets.UTF_8));
  }catch(Exception e){return new JSONArray();}
 }

 static synchronized void add(Context c,String title,String uri,long size,String platform,String source){
  try{
   JSONArray previous=all(c);
   JSONObject item=new JSONObject()
    .put("id",UUID.randomUUID().toString().replace("-",""))
    .put("title",title==null||title.isEmpty()?"视频":title)
    .put("uri",uri).put("size",size)
    .put("platform",platform==null?"":platform)
    .put("source",source==null?"":source)
    .put("time",System.currentTimeMillis());
   JSONArray next=new JSONArray();
   next.put(item);
   for(int i=0;i<previous.length()&&next.length()<50;i++)next.put(previous.get(i));
   File dest=new File(c.getFilesDir(),"downloads.json"),tmp=new File(c.getFilesDir(),"downloads.tmp");
   try(FileOutputStream out=new FileOutputStream(tmp)){
    out.write(next.toString().getBytes(StandardCharsets.UTF_8));
    out.getFD().sync();
   }
   Files.move(tmp.toPath(),dest.toPath(),StandardCopyOption.REPLACE_EXISTING);
  }catch(Exception ignored){}
 }
}