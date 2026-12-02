#!/usr/bin/env python3
"""下载并校验两款 SIL OFL 1.1 开源字体（得意黑、思源黑体 Bold）。

SkillHub 包内单文件不能超过 2 MB，所以字体不随包附带。本脚本只从固定提交
（不是 main 分支）下载，下载后逐个核对 SHA-256，不一致就删掉并报错。
只用 Python 标准库，macOS / Windows / Linux 通用。

用法：python3 scripts/fetch_fonts.py
"""
from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / 'assets' / 'fonts'

# 固定到 GitHub 仓库 aliladyman/koubo-navy-skill 的 v0.1.0 发布提交
PINNED_COMMIT = '03d766b5aaf4651ba9cc295d29591f1d26a9401f'
BASE_URL = f'https://raw.githubusercontent.com/aliladyman/koubo-navy-skill/{PINNED_COMMIT}/assets/fonts'

FONTS = {
    'SmileySans-Oblique.otf': '139b5dcbe70d6d52de85a62d148784c6af4bd161e38fdb62ba0c1e7e5065fca6',
    'NotoSansCJKsc-Bold.otf': 'b5f0d1a190a7f9b43c310a8850630af12553df32c4c050543f9059732d9b4c0a',
}


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def fetch(name: str, expected: str) -> bool:
    target = FONT_DIR / name
    if target.is_file() and sha256_of(target) == expected:
        print(f'[OK]   {name} 已存在，校验通过')
        return True

    url = f'{BASE_URL}/{name}'
    tmp = target.with_suffix(target.suffix + '.part')
    print(f'[下载] {name} ← {url}')
    try:
        with urllib.request.urlopen(url, timeout=120) as resp, tmp.open('wb') as out:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
    except Exception as exc:  # 网络失败、超时、404 都走这里
        if tmp.exists():
            tmp.unlink()
        print(f'[FAIL] {name} 下载失败：{exc}')
        return False

    actual = sha256_of(tmp)
    if actual != expected:
        tmp.unlink()
        print(f'[FAIL] {name} 校验不一致，已删除下载文件（期望 {expected}，实际 {actual}）')
        return False

    tmp.replace(target)
    print(f'[OK]   {name} 下载完成，SHA-256 校验通过')
    return True


def main() -> int:
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    results = [fetch(name, digest) for name, digest in FONTS.items()]
    if all(results):
        print('字体已就绪，可以运行 python3 scripts/doctor.py')
        return 0
    print('有字体没装好。网络不通时，可到 '
          'https://github.com/aliladyman/koubo-navy-skill/releases/tag/v0.1.0 '
          '下载含字体的完整包，把两个 .otf 放进 assets/fonts/ 后重新运行本脚本校验。')
    return 1


if __name__ == '__main__':
    sys.exit(main())
