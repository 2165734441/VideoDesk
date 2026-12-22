"""Watch-list schedules for collection jobs.

The scheduler is intentionally a plain daemon thread with a one-minute tick.
It never runs two browser reads at once, and it never starts while the master
switch in 流水线规则 is off.  Plans are stored as plain JSON so a restart does
not lose them.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from . import batch_pipeline, collect, discovery


def _int_value(value, default, low, high, label):
    if value in (None, ''):
        value = default
    if isinstance(value, bool):
        raise ValueError(f'{label}必须是整数')
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{label}必须是整数') from exc
    if not low <= number <= high:
        raise ValueError(f'{label}必须在 {low} 到 {high} 之间')
    return number


class FollowupManager:
    def __init__(self, a, pipeline):
        self.a = a
        self.pipeline = pipeline
        self.path = Path(a.DATA) / 'followup.json'
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = None
        self.running = set()

    def plans(self):
        try:
            value = json.loads(self.path.read_text('utf-8'))
            plans = value.get('plans') if isinstance(value, dict) else value
            return [item for item in plans if isinstance(item, dict)] if isinstance(plans, list) else []
        except (OSError, ValueError, TypeError):
            return []

    def save(self, plans):
        self.a.atomic_json(self.path, {'plans': plans[-200:], 'updated': time.time()})

    def add(self, body):
        with self.lock:
            return self._add_unlocked(body)

    def _add_unlocked(self, body):
        plans = self.plans()
        plan_id = str(body.get('id') or '').strip()
        old = next((item for item in plans if item.get('id') == plan_id), {})
        rules = discovery.rules(self.a)
        source = str(body.get('source') or 'keyword')
        if source not in ('keyword', 'creator', 'fav'):
            raise ValueError('追更来源只能是关键词、博主主页或收藏夹')
        platform = str(body.get('platform') or 'dy')
        if platform not in ('dy', 'bili'):
            raise ValueError('请选择抖音或 B 站')
        target = str(body.get('target') or '').strip()
        if not target:
            raise ValueError('请填写关键词、主页地址或收藏夹地址')
        mode = str(body.get('mode') or ('package' if rules.get('after_collect_ai') else 'video'))
        if mode not in ('package', 'video'):
            raise ValueError('追更处理方式只能是 AI 包或直接下载')
        interval = _int_value(body.get('interval'), rules.get('followup_default_minutes') or 60,
                              10, 10080, '追更间隔（分钟）')
        item = dict(old or {})
        item.update({
            'id': old.get('id') if old else uuid.uuid4().hex[:10],
            'name': str(body.get('name') or target)[:80],
            'platform': platform, 'source': source, 'target': target,
            'folder': str(body.get('folder') or '')[:200],
            'interval': interval,
            'limit': _int_value(body.get('limit'), 20, 1, 100, '每次读取上限'),
            'pages': _int_value(body.get('pages'), 1, 1, 10, '读取页数'),
            'sort': str(body.get('sort') or ''), 'publish': str(body.get('publish') or ''),
            'mode': mode, 'keep_video': bool(body.get('keep_video', rules.get('followup_keep_video', True))),
            'output': str(body.get('output') or ''),
            'enabled': bool(body.get('enabled', True)),
            'created': old.get('created') if old else time.time(),
            'last_run': old.get('last_run', 0), 'last_result': old.get('last_result', ''),
            'running': old.get('running', ''),
        })
        plans = [p for p in plans if p.get('id') != item['id']] + [item]
        self.save(plans)
        return item

    def delete(self, plan_id):
        with self.lock:
            self.save([item for item in self.plans() if item.get('id') != plan_id])
        self.running.discard(plan_id)

    def due(self, plan):
        if not plan.get('enabled'):
            return False
        if plan.get('running'):
            return False
        try:
            interval = int(plan.get('interval') or 60)
        except (TypeError, ValueError):
            interval = 60
        try:
            last_run = float(plan.get('last_run') or 0)
        except (TypeError, ValueError):
            last_run = 0
        return time.time() - last_run >= max(10, interval) * 60

    def mark(self, plan_id, **values):
        with self.lock:
            plans = self.plans()
            for item in plans:
                if item.get('id') == plan_id:
                    item.update(values)
                    break
            self.save(plans)

    def launch(self, plan_id):
        plan = next((item for item in self.plans() if item.get('id') == plan_id), None)
        if not plan:
            raise ValueError('追更计划不存在')
        if plan_id in self.running or plan.get('running'):
            raise ValueError('这个计划正在运行')
        if not (self.a.BROWSER and getattr(self.a.BROWSER, 'available', True)):
            raise ValueError('专用浏览器尚未启动，请先打开登录浏览器')
        label = {'keyword': '关键词', 'creator': '博主主页', 'fav': '收藏夹'}.get(plan.get('source'), '采集')
        job = self.a.new_job('followup', '追更 · %s · %s' % (label, plan.get('name') or plan.get('target')),
                             plan.get('output') or '', options={'plan_id': plan_id})
        self.running.add(plan_id)
        self.mark(plan_id, running=job['id'])
        self.a.change(job['id'], message='等待读取 %s；到点后只处理新增内容' % (plan.get('target') or ''))

        def task():
            try:
                result = self.run_plan(job['id'], plan)
                self.mark(plan_id, last_run=time.time(), last_result=str(result)[:500], running='')
                return result
            except Exception as exc:
                self.mark(plan_id, last_run=time.time(), last_result='失败：' + str(exc)[:300], running='')
                raise
            finally:
                self.running.discard(plan_id)

        executor = getattr(self.a, 'CRAWLERS', None) or self.a.WORKERS

        def run():
            try:
                self.a.guarded(job['id'], task)
            finally:
                if plan_id in self.running:
                    self.running.discard(plan_id)
                    try:
                        self.mark(plan_id, running='')
                    except Exception:
                        pass

        executor.submit(run)
        return job

    def run_plan(self, jid, plan):
        rules = discovery.rules(self.a)
        mode = plan.get('mode') or ('package' if rules.get('after_collect_ai') else 'video')
        if plan.get('source') == 'keyword':
            req = collect.AutoSearchRequest(
                platform=plan['platform'], keyword=plan['target'], limit=int(plan.get('limit') or 20),
                pages=int(plan.get('pages') or 1), sort=plan.get('sort') or '',
                publish=plan.get('publish') or '', mode=mode, incremental=True,
                keep_video=bool(plan.get('keep_video', True)), output=plan.get('output') or '')
            return collect.auto_search(self.a, self.pipeline, jid, req)
        url = collect.listing_url(plan['platform'], plan['source'], plan['target'],
                                  sort=plan.get('sort') or '', page=1,
                                  publish=plan.get('publish') or '', folder=plan.get('folder') or '')
        self.a.change(jid, message='读取 %s 的公开清单' % (plan.get('name') or '追更来源'), progress=15)
        result = collect.scan(self.a.BROWSER, url, int(plan.get('limit') or 20),
                              folder=plan.get('folder') or '', platform=plan['platform'],
                              wait_seconds=collect.VERIFY_JOB_SECONDS)
        items = [item for item in result.get('items', []) if item.get('url') and item.get('kind') != 'note']
        if not items:
            return '这次没有读到公开视频；可能没有新增，或页面需要登录/验证'
        scope = 'follow|%s|%s|%s|%s' % (plan['platform'], plan['source'], plan['target'], plan.get('folder') or '')
        snapshots = self.a.load_json(Path(self.a.DATA) / 'follow-snapshots.json', {})
        previous = snapshots.get(scope) or {}
        previous_urls = set(previous.get('urls') or [])
        canonical = lambda item: collect._auto_canonical(item) or str(item.get('id') or '')
        all_urls = [canonical(item) for item in items]
        new_items = [item for item in items if canonical(item) not in previous_urls]
        snapshots[scope] = {'urls': all_urls, 'updated': time.time(),
                            'items': [{'url': item.get('url'), 'title': item.get('title') or ''} for item in items]}
        self.a.atomic_json(Path(self.a.DATA) / 'follow-snapshots.json', snapshots)
        base = Path(self.a.job_by_id(jid)['directory'])
        self.a.atomic_json(base / '追更清单.json', {'plan': plan, 'items': items,
                                                     'new_items': new_items,
                                                     'first_snapshot': not previous,
                                                     'updated': time.time()})
        (base / '新增视频.txt').write_text(
            '\n'.join('%s\t%s' % (item.get('title') or '(无标题)', item.get('url') or '') for item in new_items)
            or '本次没有新增视频。', encoding='utf-8')
        if previous and not new_items:
            return '本次没有新增视频；快照已记录 %d 条' % len(all_urls)
        picked = new_items if previous else items
        if mode == 'video':
            frames = self.a.FrameOptions().model_dump() if rules.get('after_collect_frames') else None
            ids = collect.queue_direct_videos(
                self.a, [collect.Picked(url=item['url'], title=item.get('title') or '',
                                        kind=item.get('kind') or 'video') for item in picked],
                plan.get('output') or '', extract=bool(frames), frames=frames)
            return '本次新增 %d 条，已建立 %d 个视频下载任务%s' % (
                len(new_items), len(ids), '并自动抽帧' if frames else '')
        sources = [batch_pipeline.OnlineSource(
            input=item['url'], episode=index + 1,
            episode_title=(item.get('title') or ('%s · 第%03d条' % (plan.get('name') or '追更', index + 1)))[:120])
            for index, item in enumerate(picked)]
        body = batch_pipeline.BatchRequest(
            sources=['online'], online_sources=sources, kind='board', workflow='board',
            performance='auto', output=plan.get('output') or '',
            outputs=batch_pipeline.Outputs(puzzles=True, transcript=True, ai=True,
                                           video=bool(plan.get('keep_video', True))),
            analysis=collect.DAILY_ANALYSIS,
            ai_package=batch_pipeline.AIPackage(**collect.daily_package()),
            request_id='followup-' + uuid.uuid4().hex)
        parent = self.pipeline.create(body)
        self.a.change(jid, batch_job=parent['id'])
        return '本次新增 %d 条，已建立 %d 期 AI 资料包任务；批量任务 %s' % (len(new_items), len(sources), parent['id'])

    def tick(self):
        rules = discovery.rules(self.a)
        if not rules.get('enabled'):
            return
        for plan in self.plans():
            try:
                if self.due(plan):
                    self.launch(plan['id'])
            except Exception as exc:
                # 单个坏计划不能拖停整轮调度，也不能像以前那样完全静默。
                try:
                    self.mark(plan.get('id') or '', last_result='调度失败：' + str(exc)[:300])
                except Exception:
                    pass

    def loop(self):
        while not self.stop.wait(60):
            try:
                self.tick()
            except Exception:
                pass

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self.loop, name='followup-scheduler', daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()


def install(app, a, pipeline):
    manager = FollowupManager(a, pipeline)
    a.FOLLOWUP = manager
    manager.start()
    from fastapi import HTTPException

    @app.get('/api/followup/plans')
    def followup_plans():
        rules = discovery.rules(a)
        return {'plans': sorted(manager.plans(), key=lambda item: item.get('created') or 0, reverse=True),
                'enabled': bool(rules.get('enabled')), 'directory': str(manager.path)}

    @app.post('/api/followup/plans')
    def followup_save(req: dict):
        try:
            return manager.add(req)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post('/api/followup/delete')
    def followup_delete(req: dict):
        manager.delete(str(req.get('id') or ''))
        return {'ok': True}

    @app.post('/api/followup/run')
    def followup_run(req: dict):
        try:
            job = manager.launch(str(req.get('id') or ''))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {'id': job['id'], 'title': job['title']}

    @app.post('/api/followup/tick')
    def followup_tick():
        manager.tick()
        return {'ok': True}

    return manager
