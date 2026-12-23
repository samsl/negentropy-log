#!/usr/bin/env python3
"""Daily Xiaohongshu creator-center export automation (macOS + Chrome).

Requires Chrome logged in to creator.xiaohongshu.com and
View -> Developer -> Allow JavaScript from Apple Events enabled.
"""

from __future__ import annotations

import fcntl
import os
import pwd
import shlex
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_settings
from app.db import SessionLocal
from app.services.xiaohongshu_import import import_xiaohongshu

HOME = Path(pwd.getpwuid(os.getuid()).pw_dir)
LOG_PATH = ROOT / "data" / "xiaohongshu" / "automation.log"
LOCK_PATH = ROOT / "data" / "xiaohongshu" / "automation.lock"
DOWNLOAD_TMP = Path("/tmp/negentropy_xhs_dl")
CHROME_JS_HELP = "Chrome 菜单：查看 -> 开发者 -> 允许 Apple 事件中的 JavaScript"
CREATOR_DATA = "https://creator.xiaohongshu.com/statistics/data-analysis"

EXPORT_JS = r"""
(function(){
  var all = Array.from(document.querySelectorAll("button, [role=button], div, span"));
  for (var i = 0; i < all.length; i++) {
    var t = (all[i].innerText || "").trim();
    if (t === "\u5bfc\u51fa\u6570\u636e") {
      all[i].click();
      return "clicked:" + all.length;
    }
  }
  return "export btn not found, elements:" + all.length;
})();
"""


class AutomationError(RuntimeError):
    pass


def log(message: str) -> None:
    line = f"[{datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')}] {message}"
    print(line, flush=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


def _osascript(script: str, timeout: int = 45) -> str:
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AutomationError("osascript 超时") from exc
    if result.returncode != 0:
        error = (result.stderr or result.stdout).strip()
        if "JavaScript" in error or "JavaScript" in result.stdout:
            error = f"{error}\n{CHROME_JS_HELP}"
        raise AutomationError(error or "osascript 执行失败")
    return result.stdout.strip()


def _write_js(name: str, script: str) -> Path:
    path = Path("/tmp") / f"negentropy-xhs-{os.getpid()}-{name}.js"
    path.write_text(script, encoding="utf-8")
    return path


def _open_window() -> int:
    return int(
        _osascript(
            'tell application "Google Chrome" to set w to make new window\n'
            'tell application "Google Chrome" to return id of w',
            timeout=60,
        )
    )


def _close_window(window_id: int) -> None:
    try:
        _osascript(
            f'tell application "Google Chrome" to close (window id {window_id})',
            timeout=15,
        )
    except Exception as exc:  # noqa: BLE001
        log(f"关闭自动化窗口失败: {exc}")


def _bring_front(window_id: int) -> None:
    _osascript(
        'tell application "Google Chrome" to activate\n'
        f'tell application "Google Chrome" to set index of window id {window_id} to 1',
        timeout=15,
    )


def _navigate(window_id: int, url: str) -> None:
    _bring_front(window_id)
    _osascript(
        f'tell application "Google Chrome" to set URL of active tab of window id {window_id} to "{url}"',
        timeout=20,
    )


def _execute_js(window_id: int, js_path: Path, timeout: int = 40) -> str:
    _bring_front(window_id)
    script = (
        'tell application "Google Chrome"\n'
        f'  set js to read POSIX file "{js_path}"\n'
        f"  execute active tab of window id {window_id} javascript js\n"
        "end tell"
    )
    return _osascript(script, timeout=timeout)


def _check_js(window_id: int) -> None:
    path = _write_js("check", "1+1")
    result = _execute_js(window_id, path, timeout=20)
    if result.strip() != "2":
        raise AutomationError(f"Chrome JavaScript 检查失败: {result!r}")


def _click_export(window_id: int) -> bool:
    path = _write_js("export", EXPORT_JS)
    for attempt in range(20):
        time.sleep(2)
        result = _execute_js(window_id, path, timeout=25)
        log(f"点击导出（第 {attempt + 1} 次）: {result}")
        if result.startswith("clicked:"):
            return True
    return False


def _copy_latest_xlsx(before_ts: float) -> Path | None:
    DOWNLOAD_TMP.mkdir(parents=True, exist_ok=True)
    shell = f"""#!/bin/bash
set -u
SRC={shlex.quote(str(HOME / 'Downloads'))}
DST={shlex.quote(str(DOWNLOAD_TMP))}
BEFORE={int(before_ts)}
newest=""
newest_mtime=0
for f in "$SRC"/笔记列表明细表*.xlsx "$SRC"/笔记列表明细表*.XLSX; do
  [ -e "$f" ] || continue
  mtime=$(stat -f %m "$f" 2>/dev/null) || continue
  if [ "$mtime" -gt "$BEFORE" ] && [ "$mtime" -gt "$newest_mtime" ]; then
    newest="$f"
    newest_mtime="$mtime"
  fi
done
if [ -n "$newest" ]; then
  base=$(basename "$newest")
  dst="$DST/$base"
  cp -p "$newest" "$dst" && echo "$dst"
fi
"""
    shell_path = Path("/tmp/negentropy-xhs-copy-xlsx.sh")
    shell_path.write_text(shell, encoding="utf-8")
    shell_path.chmod(0o755)
    try:
        output = subprocess.run(
            ["osascript", "-e", f'do shell script "{shell_path}"'],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    if output.returncode != 0:
        log(f"下载文件搬运失败: {(output.stderr or output.stdout).strip()}")
        return None
    candidate = output.stdout.strip()
    if not candidate or not Path(candidate).is_file():
        return None
    try:
        if Path(candidate).read_bytes()[:2] != b"PK":
            log(f"下载文件不是有效 xlsx，跳过: {candidate}")
            return None
    except OSError:
        return None
    return Path(candidate)


def _wait_for_download(before_ts: float, timeout: int = 45) -> Path | None:
    for _ in range(timeout):
        candidate = _copy_latest_xlsx(before_ts)
        if candidate is not None:
            return candidate
        time.sleep(1)
    return None


def main() -> int:
    settings = get_settings()
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_handle = LOCK_PATH.open("w", encoding="utf-8")
    try:
        try:
            fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("已有小红书自动化进程在运行，跳过本次")
            return 0

        log("开始小红书创作者中心自动同步")
        window_id: int | None = None
        try:
            window_id = _open_window()
            log(f"已创建自动化窗口 id={window_id}")
            _navigate(window_id, CREATOR_DATA)
            time.sleep(20)
            _check_js(window_id)
            before_ts = time.time() - 1
            if not _click_export(window_id):
                raise AutomationError(
                    "等待「导出数据」按钮超时；请确认 Chrome 已登录小红书创作服务平台且具备数据权限"
                )
            xlsx_path = _wait_for_download(before_ts)
            if xlsx_path is None:
                log("首次下载超时，重试点击导出")
                if _click_export(window_id):
                    xlsx_path = _wait_for_download(before_ts)
            if xlsx_path is None:
                raise AutomationError(
                    "未检测到下载文件；请确认 Chrome 已登录且下载未弹窗"
                )
            log(f"已下载笔记列表: {xlsx_path}")

            with SessionLocal() as session:
                outcome = import_xiaohongshu(
                    session,
                    path=xlsx_path,
                    triggered_by="automation",
                    timezone_name=settings.timezone,
                    settings=settings,
                )
                log(
                    "作品导入完成: "
                    f"events={outcome.counts.get('events_upserted')} "
                    f"raw_new={outcome.counts.get('raw_new')}"
                )
        finally:
            if window_id is not None:
                _close_window(window_id)
        log("小红书自动同步完成")
        return 0
    except Exception as exc:  # noqa: BLE001
        log(f"小红书自动同步失败: {exc}")
        return 1
    finally:
        lock_handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
