package org.videodesk.mobile;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.IBinder;

import java.net.HttpURLConnection;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Downloads Douyin / Bilibili videos straight to the phone gallery, in the
 * foreground so the job survives the user leaving the app.
 */
public class VideoFetchService extends Service {
 static final String ACTION_FETCH="org.videodesk.mobile.action.FETCH";
 static final String ACTION_CANCEL="org.videodesk.mobile.action.CANCEL_FETCH";
 static final String EXTRA_URL="url";
 static final String CHANNEL="downloads";
 static final int NOTIFY_ID=291;

 static final class Task {
  final String id=UUID.randomUUID().toString().replace("-","").substring(0,12);
  final String url;
  volatile String title="";
  volatile String state="queued";
  volatile String message="排队中…";
  volatile long bytes=0,total=0;
  volatile boolean cancelled=false;
  volatile HttpURLConnection conn;
  volatile Uri uri;
  Task(String u){url=u;}
 }

 static final Map<String,Task> tasks=Collections.synchronizedMap(new LinkedHashMap<>());
 static volatile String lastMessage="";

 ExecutorService worker=Executors.newSingleThreadExecutor();
 long lastNotifyAt=0;

 static void start(Context c,String url){
  Intent i=new Intent(c,VideoFetchService.class).setAction(ACTION_FETCH).putExtra(EXTRA_URL,url);
  try{c.startForegroundService(i);}catch(Exception e){c.startService(i);}
 }

 /** One-line status for the app's main screen; empty when there is nothing to say. */
 static String summary(){
  List<Task> copy;
  synchronized(tasks){copy=new ArrayList<>(tasks.values());}
  if(copy.isEmpty())return lastMessage==null?"":lastMessage;
  StringBuilder b=new StringBuilder();
  for(Task t:copy){
   if(b.length()>0)b.append('\n');
   String title=t.title.isEmpty()?"视频":t.title;
   if("downloading".equals(t.state)){
    b.append("正在下载：").append(title).append(" · ").append(t.bytes/1048576).append(" MB");
    if(t.total>0)b.append(" / ").append(t.total/1048576).append(" MB（").append(Math.min(100,t.bytes*100/t.total)).append("%）");
   }else if("resolving".equals(t.state)){
    b.append("正在解析视频链接…");
   }else{
    b.append(t.message==null||t.message.isEmpty()?"等待下载…":t.message);
   }
  }
  return b.toString();
 }

 @Override public void onCreate(){
  super.onCreate();
  NotificationManager nm=getSystemService(NotificationManager.class);
  if(nm!=null&&nm.getNotificationChannel(CHANNEL)==null){
   NotificationChannel ch=new NotificationChannel(CHANNEL,"视频下载",NotificationManager.IMPORTANCE_LOW);
   ch.setDescription("手机直接下载抖音 / B 站视频的进度");
   nm.createNotificationChannel(ch);
  }
 }

 @Override public IBinder onBind(Intent i){return null;}

 @Override public int onStartCommand(Intent intent,int flags,int startId){
  if(intent==null)return START_NOT_STICKY;
  String action=intent.getAction();
  if(ACTION_CANCEL.equals(action)){
   synchronized(tasks){
    for(Task t:tasks.values()){
     t.cancelled=true;
     HttpURLConnection c=t.conn;
     if(c!=null)try{c.disconnect();}catch(Exception ignored){}
    }
   }
   return START_NOT_STICKY;
  }
  if(ACTION_FETCH.equals(action)){
   String url=intent.getStringExtra(EXTRA_URL);
   if(url==null||url.trim().isEmpty())return START_NOT_STICKY;
   Task t=new Task(url.trim());
   synchronized(tasks){tasks.put(t.id,t);}
   lastMessage="";
   startForeground(NOTIFY_ID,progressNotification());
   worker.execute(()->runTask(t));
   return START_NOT_STICKY;
  }
  return START_NOT_STICKY;
 }

 void runTask(Task t){
  boolean ok=false;
  String error="";
  try{
   t.state="resolving";
   t.message="正在解析视频链接…";
   showProgress();
   VideoFetcher.Media m=VideoFetcher.resolve(t.url);
   if(t.cancelled)throw new Exception("已取消");
   t.title=m.title;
   t.total=m.size;
   t.state="downloading";
   t.message="正在下载…";
   showProgress();
   Uri uri=VideoFetcher.download(this,m,new VideoFetcher.Progress(){
    public void onProgress(String stage,long bytes,long total){
     if(bytes>0)t.bytes=bytes;
     if(total>0)t.total=total;
     long now=System.currentTimeMillis();
     if(now-lastNotifyAt>500){lastNotifyAt=now;showProgress();}
    }
    public boolean cancelled(){return t.cancelled;}
   });
   t.uri=uri;
   t.state="done";
   long size=t.bytes>0?t.bytes:t.total;
   DownloadStore.add(this,t.title,uri.toString(),size,m.platform,t.url);
   lastMessage="已保存到手机相册："+(t.title.isEmpty()?"视频":t.title);
   ok=true;
  }catch(Exception e){
   t.state="failed";
   error=t.cancelled?"已取消":VideoFetcher.friendly(e);
   lastMessage="下载失败："+error;
  }
  finishTask(t,ok,error);
 }

 /** Drops the task; when the queue is empty, turns the progress notification into a result. */
 void finishTask(Task t,boolean ok,String error){
  boolean empty;
  synchronized(tasks){tasks.remove(t.id);empty=tasks.isEmpty();}
  if(!empty){showProgress();return;}
  NotificationManager nm=getSystemService(NotificationManager.class);
  Intent open;
  if(ok&&t.uri!=null){
   open=new Intent(Intent.ACTION_VIEW).setDataAndType(t.uri,"video/mp4")
    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_ACTIVITY_NEW_TASK);
  }else{
   open=new Intent(this,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP|Intent.FLAG_ACTIVITY_CLEAR_TOP);
  }
  PendingIntent tap=PendingIntent.getActivity(this,3,open,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  Notification.Builder b=new Notification.Builder(this,CHANNEL).setContentIntent(tap).setAutoCancel(true).setOngoing(false);
  if(ok){
   String title=t.title.isEmpty()?"视频":t.title;
   b.setSmallIcon(android.R.drawable.stat_sys_download_done)
    .setContentTitle("已保存到手机相册").setContentText(title+" · "+VideoFetcher.FOLDER);
  }else{
   b.setSmallIcon(android.R.drawable.stat_notify_error)
    .setContentTitle("下载失败").setContentText(error);
  }
  stopForeground(STOP_FOREGROUND_DETACH);
  if(nm!=null)nm.notify(NOTIFY_ID,b.build());
  stopSelf();
 }

 void showProgress(){
  NotificationManager nm=getSystemService(NotificationManager.class);
  if(nm!=null)nm.notify(NOTIFY_ID,progressNotification());
 }

 Notification progressNotification(){
  Task cur=null;
  int queued=0;
  synchronized(tasks){
   queued=tasks.size();
   for(Task t:tasks.values()){cur=t;break;}
  }
  Intent open=new Intent(this,MainActivity.class).setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP|Intent.FLAG_ACTIVITY_CLEAR_TOP);
  PendingIntent tap=PendingIntent.getActivity(this,1,open,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  PendingIntent cancel=PendingIntent.getService(this,2,new Intent(this,VideoFetchService.class).setAction(ACTION_CANCEL),PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  Notification.Builder b=new Notification.Builder(this,CHANNEL)
   .setSmallIcon(android.R.drawable.stat_sys_download)
   .setContentTitle("映格：下载视频到手机")
   .setContentIntent(tap).setOngoing(true)
   .addAction(new Notification.Action.Builder(null,"取消下载",cancel).build());
  if(cur==null){
   b.setContentText("准备下载…");
   return b.build();
  }
  String title=cur.title.isEmpty()?"视频":cur.title;
  if("downloading".equals(cur.state)){
   b.setContentText(title+" · "+cur.bytes/1048576+" MB"+(cur.total>0?" / "+(cur.total/1048576)+" MB":""));
   if(cur.total>0)b.setProgress(100,(int)Math.min(100,cur.bytes*100/cur.total),false);
   else b.setProgress(0,0,true);
  }else if("resolving".equals(cur.state)){
   b.setContentText("正在解析视频链接…");
   b.setProgress(0,0,true);
  }else{
   b.setContentText(cur.message==null||cur.message.isEmpty()?"排队中…":cur.message);
  }
  if(queued>1)b.setSubText("共 "+queued+" 个任务");
  return b.build();
 }

 @Override public void onDestroy(){
  worker.shutdownNow();
  super.onDestroy();
 }
}