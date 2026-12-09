"""Read startup capability metadata without loading any optional native engine."""
import json
import os
import sys
from pathlib import Path


class _DisabledWmi:
    """Make platform's optional WMI prober fail with OSError, never AttributeError.

    Some Python builds call ``_wmi.exec_query`` without first checking whether
    ``_wmi`` is None. Assigning None would therefore crash platform.system()/
    machine()/win32_ver() instead of taking CPython's native fallback path.
    """
    @staticmethod
    def exec_query(*args, **kwargs):
        raise OSError('WMI disabled')


def configure_platform():
    """Use CPython's native Windows fallback for optional machine metadata.

    WMI can hang indefinitely inside platform.machine()/win32_ver(), including
    when imported by NumPy, SciPy and Playwright. CPython already falls back to
    Windows APIs, the registry and PROCESSOR_* when this backend is unavailable.
    This only disables that optional backend in this process; encoder/CUDA
    capability probes and Windows services are unchanged.
    https://github.com/python/cpython/issues/112278
    """
    if os.name == 'nt':
        import platform
        if hasattr(platform, '_wmi'):
            platform._wmi = _DisabledWmi()


LABELS = {'base':'基础工作台','media':'音视频处理','ocr':'画面文字识别', 'asr':'本地语音识别', 'dedup':'相似图片去重',
          'node':'分镜与 YouTube 脚本', 'crawler':'MediaCrawler 平台采集',
          'download':'链接下载', 'browser':'登录浏览器'}


def available(name):
    return name not in set(os.environ.get('VIDEO_DESK_DISABLED_COMPONENTS','').split(','))


def require(name):
    if not available(name):
        raise ValueError(LABELS.get(name,name)+'组件暂不可用，请从系统托盘打开“检测并修复”；账号和素材会保留')


def status():
    components=[]
    path=os.environ.get('VIDEO_DESK_RUNTIME_REPORT','')
    if path:
        try:
            report=json.loads(Path(path).read_text('utf-8-sig'))
            components=[{'id':v['id'],'name':v['name'],'ready':bool(v['ready']),
                         'message':v.get('message','')} for v in report.get('components',[])]
        except (OSError,ValueError,KeyError,TypeError):pass
    known={v['id'] for v in components}
    for name,label in LABELS.items():
        if not available(name) and name not in known:
            components.append({'id':name,'name':label,'ready':False,'message':'组件暂不可用，请检测并修复'})
    managed = os.environ.get('VIDEO_DESK_LAUNCHER') == '1'
    packaged = bool(getattr(sys, 'frozen', False))
    mode = 'launcher' if managed else ('portable' if packaged else 'source')
    hint = ('从系统托盘打开“检测并修复”。修复保留账号、设置和素材。'
            if managed else
            ('便携版未附带启动器，无法自动修复；组件缺失时请重新解压完整包。'
             if packaged else
             '源码模式在使用时检查组件；重新运行 setup.ps1 可补齐依赖。'))
    return {'managed': managed, 'packaged': packaged, 'mode': mode,
            'degraded': any(not v['ready'] for v in components), 'components': components,
            'repair_hint': hint}
