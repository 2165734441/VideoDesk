"""映格桌面版的缓存与垃圾清理。

这里只允许清理映格自己的、可再生的缓存目录和临时残留：
- QtWebEngine 网页缓存（不碰 Cookie / 登录资料 / 站点设置）
- 剪辑页缩略图、裁切预览缓存
- 网页视频预览缓存
- 画质页运行日志（可选）
- 已经轮转的桌面旧日志（不删当前日志）
- 24 小时前的 aiq_* / vdsub-* 等临时目录

不清理 jobs.json、settings.json、library-index.sqlite、credentials、
output 目录、工程文件或任何用户素材。所有目标都是固定路径，不接受
外部传入的任意路径。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

# 默认自动清理项：只包含可再生的缓存和临时残留。
DEFAULT_TARGET_KEYS = (
    "webview_cache",
    "editor_cache",
    "webm_cache",
    "temp_leftovers",
)

TEMP_PATTERNS = (
    "aiq_*",
    "vdsub-*",
    "vd_qanalyze_*",
    "vd_editor-*",
    "vd_quality_*",
)


@dataclass(frozen=True)
class CleanupTarget:
    key: str
    label: str
    description: str
    path: Path
    kind: str                      # dir / file / globs
    patterns: tuple[str, ...] = ()
    match: str = "any"             # globs 只收 dir / file；any 表示两者都收
    default: bool = False
    use_keep_days: bool = False    # 是否遵守“至少保留 N 天”
    min_age_days: float = 0.0      # 至少保留多少天，避免删正在用的临时目录


def default_log_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "VideoDesk"


def default_temp_dir() -> Path:
    return Path(tempfile.gettempdir())


def build_targets(data_dir: Path, log_dir: Path | None = None,
                  temp_dir: Path | None = None) -> list[CleanupTarget]:
    """返回当前安装/便携版的固定清理目标。"""
    data_dir = Path(data_dir)
    log_dir = Path(log_dir or default_log_dir())
    temp_dir = Path(temp_dir or default_temp_dir())

    return [
        CleanupTarget(
            key="webview_cache",
            label="网页缓存（QtWebEngine）",
            description="网页落盘缓存；不删除 Cookie、登录资料和站点设置。",
            path=data_dir / "webview-cache",
            kind="dir",
            default=True,
        ),
        CleanupTarget(
            key="editor_cache",
            label="剪辑缩略图缓存",
            description="剪辑页缩略图和裁切预览；下次打开会自动重建。",
            path=data_dir / "editor-cache",
            kind="dir",
            default=True,
        ),
        CleanupTarget(
            key="ocr_cache",
            label="画面文字 OCR 缓存",
            description="OCR 结果按画面内容缓存；删除后下次识别会重新计算，结果不变。",
            path=data_dir / "ocr-cache-v1",
            kind="dir",
            default=False,
        ),
        CleanupTarget(
            key="thumb_cache",
            label="素材缩略图缓存",
            description="素材对话框的小图缓存；打开时会自动重建。",
            path=data_dir / "thumb-cache",
            kind="dir",
            default=True,
        ),
        CleanupTarget(
            key="webm_cache",
            label="网页视频预览缓存",
            description="网页端 WebM 预览副本；下次播放会重新生成。",
            path=data_dir / "webm-preview-cache",
            kind="dir",
            default=True,
        ),
        CleanupTarget(
            key="quality_log",
            label="画质运行日志",
            description="画质页 run.log；只在开启“写日志到文件”时存在。",
            path=data_dir / "quality-studio" / "run.log",
            kind="file",
            default=False,
        ),
        CleanupTarget(
            key="desktop_console_log",
            label="桌面控制台日志",
            description="studio-desktop-console.log；打包版把控制台输出追加到这里，超过 20 MB 会在下次启动时轮转。",
            path=log_dir / "studio-desktop-console.log",
            kind="file",
            default=False,
        ),
        CleanupTarget(
            key="desktop_old_logs",
            label="桌面旧日志",
            description="只清理已经轮转的旧日志，不删除当前 studio-desktop.log。",
            path=log_dir,
            kind="globs",
            patterns=("studio-desktop.log.*", "*.old.log"),
            match="file",
            default=False,
            use_keep_days=True,
        ),
        CleanupTarget(
            key="temp_leftovers",
            label="任务临时残留",
            description="超过保留天数的 aiq_* / vdsub-* / vd_qanalyze_* 等临时目录；不碰其他软件。",
            path=temp_dir,
            kind="globs",
            patterns=TEMP_PATTERNS,
            match="any",
            default=True,
            use_keep_days=True,
            min_age_days=1.0,
        ),
    ]


def normalize_keys(value) -> list[str]:
    """把配置里的清理项收敛到当前版本真实存在的 key。"""
    valid = {t.key for t in build_targets(Path("."))}
    if value is None:
        return list(DEFAULT_TARGET_KEYS)
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return list(DEFAULT_TARGET_KEYS)
    return [str(k) for k in value if str(k) in valid]


def target_path_text(target: CleanupTarget) -> str:
    if target.kind == "globs":
        return str(target.path) + "  /  " + "、".join(target.patterns)
    return str(target.path)


def human_bytes(size: int | float) -> str:
    size = max(0, float(size))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _is_symlink(path: Path) -> bool:
    try:
        return path.is_symlink()
    except Exception:
        return True


def _file_bytes(path: Path) -> int:
    try:
        return path.stat().st_size
    except Exception:
        return 0


def _path_bytes(path: Path) -> int:
    if not path.exists() or _is_symlink(path):
        return 0
    if path.is_file():
        return _file_bytes(path)
    if not path.is_dir():
        return 0
    total = 0
    try:
        for item in path.rglob("*"):
            if _is_symlink(item):
                continue
            if item.is_file():
                total += _file_bytes(item)
    except Exception:
        pass
    return total


def _resolve_items(target: CleanupTarget) -> list[Path]:
    if target.kind == "dir":
        if target.path.is_dir() and not _is_symlink(target.path):
            return [target.path]
        return []
    if target.kind == "file":
        if target.path.is_file() and not _is_symlink(target.path):
            return [target.path]
        return []
    if target.kind != "globs":
        return []

    found: list[Path] = []
    seen: set[str] = set()
    base = target.path
    if not base.is_dir():
        return []
    for pattern in target.patterns:
        try:
            candidates = base.glob(pattern)
        except Exception:
            continue
        for item in candidates:
            if _is_symlink(item):
                continue
            if target.match == "dir" and not item.is_dir():
                continue
            if target.match == "file" and not item.is_file():
                continue
            key = str(item.resolve())
            if key in seen:
                continue
            seen.add(key)
            found.append(item)
    return found


def scan_targets(targets: list[CleanupTarget]) -> list[dict]:
    rows = []
    for target in targets:
        items = _resolve_items(target)
        total = sum(_path_bytes(item) for item in items)
        rows.append({
            "key": target.key,
            "label": target.label,
            "description": target.description,
            "path": target_path_text(target),
            "items": len(items),
            "bytes": total,
            "bytes_text": human_bytes(total),
            "exists": bool(items),
        })
    return rows


def _clean_target(target: CleanupTarget, keep_days: float) -> dict:
    items = _resolve_items(target)
    age_days = max(0.0, float(keep_days)) if target.use_keep_days else 0.0
    age_days = max(age_days, float(target.min_age_days))
    cutoff = time.time() - age_days * 86400 if age_days > 0 else None

    deleted_items = 0
    deleted_bytes = 0
    skipped = 0
    errors: list[str] = []
    for item in items:
        try:
            if cutoff is not None:
                try:
                    if item.stat().st_mtime > cutoff:
                        skipped += 1
                        continue
                except Exception:
                    skipped += 1
                    continue
            size = _path_bytes(item)
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
            deleted_items += 1
            deleted_bytes += size
        except Exception as exc:
            errors.append(f"{item.name}: {exc}")

    return {
        "key": target.key,
        "label": target.label,
        "deleted_items": deleted_items,
        "deleted_bytes": deleted_bytes,
        "deleted_text": human_bytes(deleted_bytes),
        "skipped": skipped,
        "errors": errors,
    }


def clean_targets(targets: list[CleanupTarget], keys: list[str],
                  keep_days: float = 7) -> list[dict]:
    by_key = {t.key: t for t in targets}
    results = []
    for key in keys:
        target = by_key.get(str(key))
        if target is None:
            continue
        results.append(_clean_target(target, keep_days))
    return results


def summarize_results(results: list[dict]) -> str:
    if not results:
        return "没有选中可清理的项。"
    deleted_items = sum(int(r.get("deleted_items") or 0) for r in results)
    deleted_bytes = sum(int(r.get("deleted_bytes") or 0) for r in results)
    errors = [e for r in results for e in (r.get("errors") or [])]
    text = f"已清理 {deleted_items} 项，释放 {human_bytes(deleted_bytes)}。"
    if errors:
        text += f" {len(errors)} 项未能删除（可能正在使用，关闭占用后重试即可）。"
    return text
