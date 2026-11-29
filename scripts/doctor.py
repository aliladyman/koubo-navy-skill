#!/usr/bin/env python3
"""环境体检脚本：检查 Python、Pillow、FFmpeg、Node.js、Chrome/Edge 及内置资源是否齐备。"""

from __future__ import annotations

from pathlib import Path
import os
import platform
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

if sys.platform == 'darwin':
    for p in ('/opt/homebrew/bin', '/usr/local/bin'):
        if Path(p).is_dir() and p not in os.environ.get('PATH', '').split(os.pathsep):
            os.environ['PATH'] = p + os.pathsep + os.environ.get('PATH', '')


def find_browser() -> str | None:
    env_b = os.environ.get('KOUBO_BROWSER')
    if env_b and Path(env_b).exists():
        return env_b
    if sys.platform == 'darwin':
        mac_c = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
        if mac_c.exists():
            return str(mac_c)
    elif sys.platform == 'win32':
        bases = [
            os.environ.get('PROGRAMFILES', ''),
            os.environ.get('PROGRAMFILES(X86)', ''),
            os.environ.get('LOCALAPPDATA', ''),
        ]
        for b in bases:
            if not b:
                continue
            for rel in (
                'Google\\Chrome\\Application\\chrome.exe',
                'Microsoft\\Edge\\Application\\msedge.exe',
            ):
                p = Path(b) / rel
                if p.exists():
                    return str(p)
    else:
        for name in ('chromium', 'chromium-browser', 'google-chrome'):
            w = shutil.which(name)
            if w:
                return w
    return None


def main() -> int:
    ok_all = True
    checks: list[tuple[bool, str, str]] = []

    py_ok = sys.version_info >= (3, 9)
    checks.append((
        py_ok,
        f'Python {platform.python_version()} ({sys.executable})',
        '请安装 Python 3.9 及以上版本',
    ))

    try:
        import PIL
        pil_ok = True
        pil_msg = f'Pillow {PIL.__version__}'
    except Exception:
        pil_ok = False
        pil_msg = '未安装 Pillow (PIL)'
    checks.append((pil_ok, pil_msg, '运行: pip install -r requirements.txt'))

    for tool, hint in (
        ('ffmpeg', 'macOS: brew install ffmpeg | Windows: winget install Gyan.FFmpeg'),
        ('ffprobe', '通常随 ffmpeg 一起安装，请确认已加入 PATH'),
    ):
        found = shutil.which(tool)
        checks.append((bool(found), f'{tool}: {found or "未找到"}', hint))

    node_bin = shutil.which('node')
    node_ok = False
    node_msg = 'node: 未找到'
    if node_bin:
        try:
            ver = subprocess.check_output([node_bin, '-v'], text=True).strip()
            m = re.match(r'v?(\d+)', ver)
            major = int(m.group(1)) if m else 0
            node_ok = major >= 18
            node_msg = f'Node.js {ver} ({node_bin})'
        except Exception:
            node_ok = False
    checks.append((node_ok, node_msg, '请安装 Node.js 18 及以上版本（推荐 LTS）'))

    npm_bin = shutil.which('npm')
    checks.append((bool(npm_bin), f'npm: {npm_bin or "未找到"}', '随 Node.js 一起安装'))

    browser = find_browser()
    checks.append((
        bool(browser),
        f'浏览器: {browser or "未找到 Chrome / Edge"}',
        '请安装 Google Chrome 或 Microsoft Edge，或设置 KOUBO_BROWSER',
    ))

    nm_ok = (ROOT / 'node_modules' / 'remotion').is_dir()
    checks.append((nm_ok, 'Node 依赖 (remotion)', '在仓库根目录运行: npm install'))

    fonts = ['SmileySans-Oblique.otf', 'NotoSansCJKsc-Bold.otf']
    fonts_ok = all((ROOT / 'assets/fonts' / f).is_file() for f in fonts)
    checks.append((fonts_ok, '内置开源字体 (得意黑 + 思源黑体)', '检查 assets/fonts/ 是否完整'))

    sfx_files = [
        'freesound-a1adfd7d-pop.mp3',
        'freesound-46760035-thump.mp3',
        'freesound-adb6e260-ding.mp3',
        'freesound-06ccba27-whoosh.mp3',
        'freesound-d343ce9e-whoosh_soft.mp3',
    ]
    sfx_ok = all((ROOT / 'assets/sfx' / f).is_file() for f in sfx_files)
    checks.append((sfx_ok, '内置 5 条 CC0 音效', '检查 assets/sfx/ 是否完整'))

    print('=== 环境体检结果 ===')
    for ok, msg, hint in checks:
        tag = '[OK]  ' if ok else '[FAIL]'
        print(f'{tag} {msg}')
        if not ok:
            print(f'       修复建议: {hint}')
            ok_all = False

    # 可选项：不影响出片，只决定能不能用「跟脸裁竖屏」
    sys.path.insert(0, str(ROOT / 'scripts'))
    try:
        import face_track
        libs, why = face_track.load()
    except Exception as e:  # 体检本身不能因为可选项崩掉
        libs, why = None, str(e)
    if libs:
        print(f'[可选] 跟脸裁竖屏：可用（OpenCV {libs[0].__version__}）')
    else:
        print(f'[可选] 跟脸裁竖屏：未启用（{why}）；不影响出片，横屏粗剪会按居中裁切')

    if ok_all:
        print('\n全部通过，可以直接开始准备和渲染视频。')
        return 0
    print('\n存在未通过项，请按上面的修复建议处理后再试。')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
