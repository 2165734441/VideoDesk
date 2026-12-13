"""Pause platform requests for an explicit, human-completed verification.

The engine talks to the platform over an HTTP client, so a risk-control reply
often exists only in that response while the visible page still looks normal.
A person cannot solve a check that is never shown: this module therefore makes
sure the browser is parked on a page that really displays the platform
challenge before it asks anyone to act, and it lets the page clear the pause by
itself once the challenge disappears.

It never reads, fills or bypasses a captcha.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

try:
    from .verify_window import raise_window
except ImportError:  # loaded as a top-level module by mediacrawler_bridge
    from verify_window import raise_window


WAIT_LIMIT_SECONDS = 900          # a forgotten window must not hang a job forever
CHALLENGE_TITLE = ('验证码', '中间页', '安全验证', 'captcha')
CHALLENGE_TEXT = ('请完成验证', '请完成下列验证', '请完成下方验证', '拖动滑块',
                  '人机验证', 'captcha')
CHALLENGE_URL = ('captcha', 'verify')


class VerificationUnavailable(RuntimeError):
    """The platform refused a request and no solvable page could be shown."""


def needs_verification(exc):
    """Whether an exception is the platform asking for a human check.

    Deliberately excludes bare HTTP 403/412: those are ordinary refusals for a
    single media URL and must not park the whole crawl on a page with nothing
    to solve.
    """
    nested = getattr(exc, 'last_attempt', None)
    if nested:
        try:
            exc = nested.exception() or exc
        except Exception:
            pass
    text = str(exc).lower()
    return any(marker in text for marker in (
        'captcha', '验证码', '人机', '安全验证', '风控', 'argussecurity',
        '访问频繁', '请求过于频繁', 'risk control', '-352', 'account blocked'))


async def _snapshot(page):
    state = {'url': '', 'title': '', 'text': '', 'captcha': False}
    try:
        state['url'] = page.url or ''
    except Exception:
        pass
    try:
        state['title'] = await page.title() or ''
    except Exception:
        pass
    try:
        state['text'] = await page.evaluate(
            "() => (document.body && document.body.innerText || '').slice(0, 4000)")
    except Exception:
        pass
    try:
        state['captcha'] = bool(await page.evaluate(
            "() => !!document.querySelector('#captcha_container, .captcha_verify_container,"
            " [class*=\"captcha\"], [id*=\"captcha\"]')"))
    except Exception:
        pass
    return state


def _challenge(state) -> str:
    title = state.get('title') or ''
    url = (state.get('url') or '').lower()
    text = state.get('text') or ''
    if any(marker in title for marker in CHALLENGE_TITLE):
        return 'title'
    if any(marker in url for marker in CHALLENGE_URL):
        return 'url'
    if state.get('captcha'):
        return 'dom'
    if any(marker in text for marker in CHALLENGE_TEXT):
        return 'text'
    return ''


def _write_control(control: Path, payload: dict):
    temp = control.with_suffix('.tmp')
    temp.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    temp.replace(control)


def attach_manual_gate(client, context, page, control_path,
                       profile: str = '', challenge_urls=(), home_url: str = ''):
    """Wrap the engine's HTTP get/post with a human verification pause."""
    control = Path(control_path)
    resume = control.with_suffix('.resume')
    serial = asyncio.Lock()
    home = home_url or 'https://www.douyin.com/'
    urls = [url for url in challenge_urls if url]

    async def bring_forward(title: str):
        try:
            await page.bring_to_front()
        except Exception:
            pass
        try:
            await asyncio.to_thread(raise_window, title, profile)
        except Exception:
            pass

    async def park_on_challenge(reason: str) -> bool:
        """Show a real challenge page if one can be produced; True if shown."""
        state = await _snapshot(page)
        kind = _challenge(state)
        if not kind:
            await bring_forward(state['title'])
            for url in urls[:2]:
                try:
                    await page.goto(url, wait_until='domcontentloaded', timeout=20000)
                except Exception:
                    pass
                await asyncio.sleep(1.5)
                state = await _snapshot(page)
                kind = _challenge(state)
                if kind:
                    break
        payload = {'waiting': True, 'reason': reason[:400], 'title': state['title'][:200],
                   'url': state['url'][:500], 'challenge': kind, 'at': time.time()}
        try:
            _write_control(control, payload)
        except OSError:
            pass
        await bring_forward(state['title'])
        started = time.time()
        quiet = 0
        try:
            while True:
                if resume.exists():
                    resume.unlink(missing_ok=True)
                    break
                if page.is_closed():
                    raise RuntimeError('采集浏览器已关闭，请重新创建任务')
                if time.time() - started > WAIT_LIMIT_SECONDS:
                    raise VerificationUnavailable(
                        '等待人工验证超过 15 分钟，已停止本次采集；浏览器窗口保留，'
                        '完成验证后可重新创建任务')
                if kind:
                    state = await _snapshot(page)
                    if _challenge(state):
                        quiet = 0
                    else:
                        quiet += 1
                        if quiet >= 2 and time.time() - started > 2:
                            break
                await asyncio.sleep(0.4)
        finally:
            try:
                control.unlink(missing_ok=True)
            except OSError:
                pass
        # Return the page to the site root before the engine computes its next
        # signed request: challenge hosts may not expose the page globals that
        # the a_bogus helper needs.
        try:
            if home and home not in (page.url or ''):
                await page.goto(home, wait_until='domcontentloaded', timeout=20000)
                await asyncio.sleep(0.6)
        except Exception:
            pass
        try:
            await client.update_cookies(context)
        except Exception:
            pass
        return bool(kind)

    for method_name in ('get', 'post'):
        original = getattr(client, method_name, None)
        if not original:
            continue

        def wrapper(method):
            async def guarded(*args, **kwargs):
                async with serial:
                    for attempt in range(4):
                        try:
                            result = await method(*args, **kwargs)
                            if isinstance(result, dict) and (
                                    result.get('verify_info') or result.get('verify_data')
                                    or result.get('captcha')):
                                raise RuntimeError('平台要求人工验证码')
                            return result
                        except Exception as exc:
                            if attempt == 3 or not needs_verification(exc):
                                raise
                            # No challenge page is not a reason to fail: the
                            # window is still put in front so the user can log
                            # in or open the target themselves, and the job
                            # waits for "我已完成验证，继续".
                            await park_on_challenge(str(exc))
                            # Some upstream methods pass a copy of their headers
                            # and cookie-derived parameters. Refresh only those.
                            headers = kwargs.get('headers')
                            if headers is None and len(args) > 2 and isinstance(args[2], dict):
                                headers = args[2]
                            if isinstance(headers, dict) and 'Cookie' in getattr(client, 'headers', {}):
                                headers['Cookie'] = client.headers['Cookie']
                            params = kwargs.get('params')
                            if params is None and len(args) > 1 and isinstance(args[1], dict):
                                params = args[1]
                            if isinstance(params, dict):
                                for signature in ('a_bogus', 'X-Bogus', 'w_rid', 'wts'):
                                    params.pop(signature, None)
                                cookies = getattr(client, 'cookie_dict', {})
                                if 'uifid' in params:
                                    params['uifid'] = cookies.get('UIFID') or cookies.get('UIFID_TEMP', '')
                                for name in ('verifyFp', 'fp'):
                                    if name in params:
                                        params[name] = cookies.get('s_v_web_id', '')
            return guarded
        setattr(client, method_name, wrapper(original))
