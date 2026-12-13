"""Persistent manual-login browser; reads only the requested ordinary player."""
import concurrent.futures
import os
from pathlib import Path
import threading
import time
from urllib.parse import urlparse

from .verify_window import raise_window
from .video_sources import douyin_video_id


def bring_page_to_front(page, profile=''):
    """Raise the browser tab and, on Windows, its top-level window.

    Playwright's ``bring_to_front`` activates the tab inside Chromium.  On a
    desktop where the app window is larger than the browser, that alone can
    leave the verification page behind it, so the native window is restored
    and foregrounded too.  This is presentation only; it never reads or
    answers a captcha.
    """
    try:
        page.bring_to_front()
    except Exception:
        pass
    if os.name != 'nt':
        return
    try:
        title = str(page.title() or '').strip()
    except Exception:
        title = ''
    try:
        raise_window(title_hint=title, profile_hint=profile)
    except Exception:
        pass


def detail_media(payload, video_id):
    detail = payload.get('aweme_detail') or {}
    if str(detail.get('aweme_id', '')) != video_id:
        return None
    video = detail.get('video') or {}
    address = video.get('play_addr') or {}
    urls = address.get('url_list') or []
    url = next((v for v in urls if isinstance(v,str) and urlparse(v).scheme in ('http','https')), None)
    if not url:
        return None
    author = detail.get('author') or {}
    if not isinstance(author, dict): author = {}
    return {'url':url,'title':detail.get('desc') or '抖音视频',
            'duration':video.get('duration',0)/1000 or None,
            'width':video.get('width'),'height':video.get('height'),'video_id':video_id,
            'sec_uid':str(author.get('sec_uid') or '')[:200],
            'nickname':str(author.get('nickname') or '')[:100]}


class LoginBrowser:
    def __init__(self, data):
        self.data=Path(data)
        self.profile=str(self.data/'browser-profile')
        self.last_title=''
        # One worker is not a tuning choice: Playwright's sync API and the
        # persistent context belong to the thread that created them. Every
        # caller therefore shares a queue, and the queue depth has to be
        # visible so a waiter knows how long its own turn is away.
        self.pool=concurrent.futures.ThreadPoolExecutor(max_workers=1,thread_name_prefix='login')
        self.context=None
        self.engine=None
        self.details={}
        self.observed=set()
        # Tabs this module opened for live checks. They are recycled through
        # about:blank instead of being left on a Douyin page, which otherwise
        # keeps several hundred MB alive per anchor for as long as the app runs.
        self.scratch=set()
        # When a tab was parked on about:blank, so idle ones can be closed
        # without touching a tab that is about to be reused.
        self.parked={}
        self.queue_lock=threading.Lock()
        self.queued=0
        self.busy=False
        self.login_pending=False
        # Background live checks use a hidden context so app startup does not
        # pop an empty Edge window.  A user action (login or collection) asks
        # for a visible context and the hidden one is closed/reopened.
        self.headless=None

    def submit(self, fn):
        """Queue work and expose how much of it is still waiting."""
        with self.queue_lock: self.queued += 1
        def wrapped():
            # The moment this runs the job has left the queue; the waiter only
            # needs to know what is still ahead of it.
            with self.queue_lock: self.queued = max(0, self.queued - 1); self.busy=True
            try:
                return fn()
            finally:
                with self.queue_lock: self.busy=False
        return self.pool.submit(wrapped)

    def depth(self):
        with self.queue_lock: return self.queued

    def remember_title(self, title):
        """Remember the visible tab title for a non-queued window raise."""
        self.last_title = str(title or '')[:200]

    def observe(self,page):
        if page in self.observed:return
        self.observed.add(page)
        def response(value):
            # These are normal responses to the user's browser navigation.
            # Do not construct signed API requests or solve challenges.
            if value.status != 200:return
            from . import following
            if '/user/profile/self/' in value.url or following.is_following_response(value.url):
                # Bind responses to the current cookie session; a delayed response
                # from the previous account must not repopulate its cleared cache.
                from http.cookies import SimpleCookie
                marker=following.session_fingerprint(self.context.cookies(['https://www.douyin.com']))
                jar=SimpleCookie();jar.load(value.request.header_value('cookie') or '')
                requested=following.session_fingerprint([{'name':k,'value':v.value} for k,v in jar.items()])
                following.set_session(self,marker)
                if requested!=marker:return
            if '/user/profile/self/' in value.url:
                try:
                    payload=value.json();user=payload.get('user') or (payload.get('data') or {}).get('user') or {}
                    following.set_profile(self,user)
                except Exception:pass
            if following.is_following_response(value.url):
                try:
                    from .live_browser import following_data
                    payload=value.json()
                    following.observe(self,value.url,payload,following_data)
                except Exception:pass
                return
            if '/aweme/v1/web/aweme/detail/' not in value.url:return
            try:
                payload=value.json();detail=payload.get('aweme_detail') or {}
                vid=str(detail.get('aweme_id',''));media=detail_media(payload,vid)
                if media:self.details[(page,vid)]=media
            except Exception:pass
        page.on('response',response)

    def ensure(self, headless=None):
        from .runtime_support import require
        require('browser')
        if self.context:
            try:
                self.context.cookies()
                if headless is None or headless == self.headless or headless:
                    return self.context
                # A hidden live-check browser becomes visible when the user
                # clicks login or asks the collection page to read a profile.
                try: self.context.close()
                except Exception: pass
                self.context=None
            except Exception:
                self.context=None
        from playwright.sync_api import sync_playwright
        if not self.engine:self.engine=sync_playwright().start()
        bundled=os.environ.get('VIDEO_DESK_BROWSER_EXE')
        choices=[{'executable_path':bundled}] if bundled else []
        choices += [{'channel':c} for c in ('msedge','chrome')]
        for options in choices:
            try:
                self.context=self.engine.chromium.launch_persistent_context(
                    self.profile,**options,headless=bool(headless),viewport=None,accept_downloads=False,
                    args=['--disable-session-crashed-bubble','--hide-crash-restore-bubble','--no-first-run'])
                self.headless=bool(headless)
                self.details.clear();self.observed.clear()
                for page in self.context.pages:self.observe(page)
                self.context.on('page',self.observe)
                return self.context
            except Exception:pass
        raise RuntimeError('登录浏览器未能打开。请关闭上次LumaDesk的登录窗口后重试，或安装 Edge / Chrome。')

    def page_for(self,url,navigate=False,headless=None):
        context=self.ensure(headless=headless);vid=douyin_video_id(url)
        pages=[p for p in context.pages if not p.is_closed()]
        page=next((p for p in reversed(pages) if
                   (douyin_video_id(p.url)==vid if vid else p.url==url)),None)
        if page is None:
            # Reuse a recycled check tab before opening another one. Leftover
            # tabs are the reason a long run climbed to several GB.
            page=next((p for p in pages if p.url=='about:blank' and p in self.scratch),None)
            if page is None:
                page=context.new_page();self.scratch.add(page);self.observe(page)
            self.parked.pop(page,None)
            if navigate:
                try:page.goto(url,wait_until='domcontentloaded',timeout=30000)
                except Exception:pass
        return page

    def release(self,page,keep=False):
        """Close a check tab so its renderer (and video buffers) are freed.

        keep=True parks the tab on about:blank and leaves it in scratch. One
        warm renderer makes every later navigation much faster than building a
        fresh one, and about:blank still drops the player and its buffers.
        """
        if page is None or page not in self.scratch:return
        if keep and not page.is_closed():
            try:
                page.goto('about:blank',wait_until='domcontentloaded',timeout=5000)
                try:page.evaluate('() => { try { window.__vd_seen = null } catch (e) {} }')
                except Exception:pass
                for key in [k for k in self.details if k[0] is page]:self.details.pop(key,None)
                self.parked[page]=time.time()
                return
            except Exception:pass
        try:
            if not page.is_closed():page.close()
        except Exception:
            # Leave it in scratch: recycle() retries instead of leaking the tab.
            try:
                if not page.is_closed():page.goto('about:blank',wait_until='domcontentloaded',timeout=5000)
            except Exception:pass
            return
        self.scratch.discard(page);self.observed.discard(page)
        self.parked.pop(page,None)
        for key in [k for k in self.details if k[0] is page]:self.details.pop(key,None)

    def trim_idle(self, idle_seconds=600, force=False, keep_warm=True):
        """Close check tabs that have sat on about:blank doing nothing.

        Memory is held by live renderers, not by their tab handles: an idle
        about:blank renderer still costs ~60-100MB. Closing one that has been
        unused for ``idle_seconds`` gives that memory back without touching a
        run in progress, and the next check simply opens a fresh tab. A single
        warm tab is kept unless ``force`` is set (the explicit “释放内存”
        action closes every idle tab).
        """
        now=time.time()
        closed=0
        warm_kept=False
        for page in list(self.scratch):
            try:
                if page.is_closed():
                    self.scratch.discard(page);self.observed.discard(page)
                    self.parked.pop(page,None)
                    continue
                parked_for=now-self.parked.get(page,now)
                if not force and parked_for < max(30,int(idle_seconds)):
                    continue
                if not force and keep_warm and not warm_kept and page.url=='about:blank':
                    warm_kept=True
                    continue
            except Exception:
                pass
            try:
                self.release(page)
                closed += 1
            except Exception:
                pass
        return closed

    def recycle(self):
        """Close every check tab this module opened; used before a new sweep.

        A single blank tab is kept: with one worker there is never a second
        check running, so that tab is the warm renderer the next check reuses.
        """
        warm=None
        for page in list(self.scratch):
            try:
                if warm is None and not page.is_closed() and page.url=='about:blank':
                    warm=page;continue
            except Exception:pass
            self.release(page)
        return warm

    def open(self,url):
        def action():
            page=self.page_for(url,navigate=False,headless=False)
            bring_page_to_front(page, self.profile)
            # Show the window immediately and wait only for the navigation
            # commit.  Waiting for the whole Douyin/Bilibili page (and its
            # challenge scripts) made the login button look stuck for 30s.
            try:
                if page.url != url:
                    page.goto(url,wait_until='commit',timeout=15000)
            except Exception:
                # A dead network must not leave a pure blank window.  Put a
                # readable retry page in the same tab instead of pretending
                # the login page has loaded.
                try:
                    escaped=(url.replace('&','&amp;').replace('<','&lt;')
                             .replace('>','&gt;').replace('"','&quot;'))
                    page.set_content(
                        '<meta charset="utf-8"><title>LumaDesk登录窗口</title>'
                        '<body style="font:15px/1.7 system-ui;padding:36px;color:#233">'
                        '<h2>登录页没有加载出来</h2>'
                        '<p>请检查网络后关闭这个窗口，回到工作台再点一次登录。</p>'
                        '<p><a href="%s" target="_blank">重新打开登录页</a></p></body>' % escaped,
                        wait_until='domcontentloaded', timeout=10000)
                except Exception:
                    pass
            return {'message':'登录窗口已打开。请在窗口里扫码或完成验证；如果页面一直空白，请检查网络后重新点一次。'}
        with self.queue_lock:
            already=self.login_pending
            if not already:self.login_pending=True
        if already:
            done=concurrent.futures.Future()
            done.set_result({'message':'登录窗口正在打开，请不要重复点击；若 15 秒后仍未出现，再点一次。'})
            return done
        def wrapped():
            try:return action()
            finally:
                with self.queue_lock:self.login_pending=False
        # Never hold the HTTP request open for Playwright navigation.  The
        # window opens in the single background browser worker; the button
        # shows a short message instead of spinning for 15–30 seconds.
        self.submit(wrapped)
        done=concurrent.futures.Future()
        done.set_result({'message':'登录窗口正在打开（约 3–15 秒）。若没有出现，请检查网络后再点一次。'})
        return done

    def focus(self):
        """Bring the visible browser window to the front without navigating.

        The list scanner calls this from its own worker when it detects a
        captcha; the HTTP fallback uses it too when the user asks to reopen the
        verification window.  While a scan is waiting for verification the
        single browser worker is busy, so that case raises the window directly
        by its profile instead of queueing behind the scan.
        """
        if self.busy:
            try:
                if raise_window(title_hint=self.last_title, profile_hint=self.profile):
                    return {'message': '已把验证窗口切到前台；完成验证后会继续，若没有自动继续请点“我已完成验证，继续”。'}
            except Exception:
                pass
            # The single browser worker is reading/holding the challenge page.
            # Queueing behind it can only time out, so answer at once and tell
            # the user where the window is instead of spinning for 20 seconds.
            return {'message': '采集浏览器正在等待验证，窗口可能被其他窗口挡住；请在任务栏找到标题含“抖音”或“验证”的 Edge 窗口，完成滑块后点“我已完成验证，继续”。'}
        def action():
            context = self.ensure(headless=False)
            pages = [p for p in context.pages if not p.is_closed()]
            page = next((p for p in reversed(pages) if p.url != 'about:blank'), None)
            if page is None:
                page = context.new_page()
                self.scratch.add(page)
                self.observe(page)
            bring_page_to_front(page, self.profile)
            return {'message': '已把验证窗口切到前台；请完成平台验证后回到工作台，点“我已完成验证，继续”。'}
        return self.submit(action).result(timeout=20)

    def cookies(self,url):
        # Reopen the saved profile after service restart, instead of returning
        # an empty jar simply because this process has not opened a page yet.
        # 首次冷启动 Edge 在部分机器上要 50-70 秒，45 秒会把整次解析判死。
        try:
            return self.submit(lambda:self.ensure().cookies([url])).result(timeout=90)
        except TimeoutError as exc:
            raise RuntimeError('登录浏览器启动超时（90 秒）。请先在设置里打开登录浏览器完成登录，再重试解析。') from exc

    def close(self):
        def action():
            if self.context:self.context.close();self.context=None
            if self.engine:self.engine.stop();self.engine=None
        try:self.submit(action).result(timeout=15)
        except RuntimeError:
            # FastAPI/thread-pool teardown may race interpreter shutdown.
            try: action()
            except Exception: pass
        finally:
            try:self.pool.shutdown(wait=False)
            except RuntimeError:pass

    def playable_media(self,url):
        if not douyin_video_id(url):return None
        def action():
            vid=douyin_video_id(url);page=self.page_for(url,navigate=True)
            deadline=time.monotonic()+40
            while time.monotonic()<deadline:
                if page.is_closed():return None
                # Navigation to a different video must never export it under
                # the requested video's id.
                if douyin_video_id(page.url)!=vid:return None
                exact=self.details.get((page,vid))
                if exact:return {**exact,'user_agent':page.evaluate('navigator.userAgent')}
                media=page.evaluate("""() => {
                    const videos=[...document.querySelectorAll('video')].filter(v=>{
                        const r=v.getBoundingClientRect();const s=getComputedStyle(v);
                        return r.width>80&&r.height>80&&r.bottom>0&&r.top<innerHeight&&
                            s.visibility!=='hidden'&&s.display!=='none'&&v.readyState>=2;
                    }).sort((a,b)=>Number(a.paused)-Number(b.paused)||
                        b.getBoundingClientRect().width*b.getBoundingClientRect().height-
                        a.getBoundingClientRect().width*a.getBoundingClientRect().height);
                    const v=videos[0];if(!v)return null;
                    return {url:v.currentSrc||v.src,duration:Number.isFinite(v.duration)?v.duration:null,
                        width:v.videoWidth,height:v.videoHeight,title:document.title,user_agent:navigator.userAgent};
                }""")
                if media and urlparse(media.get('url','')).scheme in ('http','https'):return media
                page.wait_for_timeout(400)
            page.bring_to_front()
            return None
        return self.submit(action).result(timeout=80)
