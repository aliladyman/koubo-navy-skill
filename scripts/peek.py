#!/usr/bin/env python3
"""素材总览：用户只给一个文件夹时，先把里面的口播、字幕、花絮视频和照片认出来，
并给每条花絮视频出一张带秒数的接触表，方便 AI 看画面挑片段、定起止秒。

用法：
    python3 scripts/peek.py <素材文件夹> [--out <输出文件夹>] [--frames 8]

输出：
    <输出文件夹>/素材总览.md        文件清单＋角色猜测（口播 / 字幕 / 花絮 / 照片）
    <输出文件夹>/sheets/*.jpg       每条视频一张接触表，照片合成一张缩略图总表
只读素材，不改动原文件。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT / 'assets' / 'fonts' / 'NotoSansCJKsc-Bold.otf'
VIDEO_EXT = {'.mp4', '.mov', '.m4v', '.mkv', '.avi', '.webm'}
IMG_EXT = {'.jpg', '.jpeg', '.png', '.webp', '.heic'}
SKIP_DIRS = {'outputs', 'work', 'node_modules', '素材总览'}
THUMB_H = 300  # 接触表里每格的高度


def font(size: int):
    try:
        return ImageFont.truetype(str(FONT), size)
    except OSError:
        return ImageFont.load_default()


def probe(p: Path) -> dict:
    """读时长、画面尺寸、有没有声音；读不到时返回空字段，不让整份总览失败。"""
    try:
        out = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_entries',
             'format=duration:stream=codec_type,width,height:stream_side_data=rotation:stream_tags=rotate',
             '-of', 'json', str(p)],
            capture_output=True, text=True, check=True,
        ).stdout
        data = json.loads(out)
    except (subprocess.CalledProcessError, json.JSONDecodeError, FileNotFoundError):
        return {'dur': 0.0, 'audio': False, 'w': 0, 'h': 0, 'rot': 0}
    streams = data.get('streams', [])
    v = next((s for s in streams if s.get('codec_type') == 'video'), {})
    rot = 0
    for sd in v.get('side_data_list') or []:
        if 'rotation' in sd:
            rot = int(float(sd['rotation']))
    if not rot and (v.get('tags') or {}).get('rotate'):
        rot = int(float(v['tags']['rotate']))
    w, h = int(v.get('width') or 0), int(v.get('height') or 0)
    if rot % 180 != 0:
        w, h = h, w  # 和 ffmpeg 抽帧一样按旋转标记转正
    return {
        'dur': float(data.get('format', {}).get('duration') or 0.0),
        'audio': any(s.get('codec_type') == 'audio' for s in streams),
        'w': w, 'h': h, 'rot': rot,
    }


def grab(p: Path, t: float) -> Image.Image | None:
    """抽一帧（ffmpeg 会按手机拍摄方向自动转正）。"""
    try:
        raw = subprocess.run(
            ['ffmpeg', '-v', 'error', '-ss', f'{t:.2f}', '-i', str(p), '-frames:v', '1',
             '-vf', f'scale=-2:{THUMB_H}', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-'],
            capture_output=True, check=True,
        ).stdout
    except subprocess.CalledProcessError:
        return None
    if not raw:
        return None
    return Image.open(BytesIO(raw)).convert('RGB')


def label(im: Image.Image, text: str, size: int = 22) -> None:
    d = ImageDraw.Draw(im)
    f = font(size)
    box = d.textbbox((0, 0), text, font=f)
    d.rectangle((0, 0, box[2] + 14, box[3] + 10), fill=(0, 0, 0))
    d.text((7, 4), text, font=f, fill=(255, 212, 0))


def grid(tiles: list[Image.Image], cols: int, title: str) -> Image.Image:
    tw = max(t.width for t in tiles)
    th = max(t.height for t in tiles)
    rows = (len(tiles) + cols - 1) // cols
    head = 48
    sheet = Image.new('RGB', (cols * tw + (cols + 1) * 6, head + rows * th + (rows + 1) * 6), (20, 22, 30))
    ImageDraw.Draw(sheet).text((10, 8), title, font=font(26), fill=(255, 255, 255))
    for i, t in enumerate(tiles):
        r, c = divmod(i, cols)
        sheet.paste(t, (6 + c * (tw + 6), head + 6 + r * (th + 6)))
    return sheet


def video_sheet(p: Path, info: dict, n: int, out: Path) -> tuple[Path | None, str]:
    dur = info['dur']
    if dur <= 0:
        return None, '读不到时长'
    times = [dur * (i + 0.5) / n for i in range(n)]
    tiles = []
    for t in times:
        im = grab(p, t)
        if im is None:
            continue
        label(im, f'{t:.1f}s')
        tiles.append(im)
    if not tiles:
        return None, '抽不出画面'
    orient = '竖' if tiles[0].height > tiles[0].width else '横'
    cols = 4 if orient == '横' else min(n, 8)
    sheet = grid(tiles, cols, f'{p.name}  ·  {dur:.1f} 秒  ·  {orient}屏')
    sheet.save(out, quality=85)
    return out, orient


def open_photo(p: Path, cache: Path) -> Image.Image:
    """HEIC 在 Mac 上用系统自带的 sips 转一份 JPG 再读，和 prepare.py 的做法一致。"""
    if p.suffix.lower() == '.heic':
        if sys.platform != 'darwin':
            raise OSError('非 Mac 打不开 HEIC')
        cache.mkdir(parents=True, exist_ok=True)
        jpg = cache / f'{p.stem}.jpg'
        if not jpg.exists():
            subprocess.run(['sips', '-s', 'format', 'jpeg', str(p), '--out', str(jpg)],
                           capture_output=True, check=True)
        p = jpg
    return ImageOps.exif_transpose(Image.open(p)).convert('RGB')


def photo_sheet(photos: list[Path], out: Path) -> list[str]:
    tiles, bad = [], []
    for i, p in enumerate(photos, 1):
        try:
            im = open_photo(p, out.parent / '_heic')
        except Exception:  # noqa: BLE001  打不开的格式单独列出，不让整份总览失败
            bad.append(p.name)
            continue
        im.thumbnail((THUMB_H * 2, THUMB_H))
        label(im, f'P{i} {p.name}', 18)
        tiles.append(im)
    if tiles:
        grid(tiles, 4, f'照片 {len(tiles)} 张').save(out, quality=85)
    return bad


def main() -> None:
    ap = argparse.ArgumentParser(description='素材总览：认出口播、字幕、花絮，并给每条视频出接触表')
    ap.add_argument('folder', help='素材文件夹')
    ap.add_argument('--out', help='输出文件夹（默认 outputs/素材总览-<文件夹名>）')
    ap.add_argument('--frames', type=int, default=8, help='每条视频抽几帧（默认 8）')
    args = ap.parse_args()

    src = Path(args.folder).expanduser().resolve()
    if not src.is_dir():
        sys.exit(f'找不到文件夹：{src}')
    out = Path(args.out).expanduser().resolve() if args.out else ROOT / 'outputs' / f'素材总览-{src.name}'
    sheets = out / 'sheets'
    sheets.mkdir(parents=True, exist_ok=True)

    files = sorted(
        p for p in src.rglob('*')
        if p.is_file() and not p.name.startswith('.')
        and not any(part in SKIP_DIRS or part.startswith('.') for part in p.relative_to(src).parts[:-1])
    )
    videos = [p for p in files if p.suffix.lower() in VIDEO_EXT]
    photos = [p for p in files if p.suffix.lower() in IMG_EXT]
    subs = [p for p in files if p.suffix.lower() == '.srt' or p.name.endswith('cut_words.json')]

    infos = {p: probe(p) for p in videos}
    # 口播猜测：和字幕同名的视频优先；没有就取带声音、最长的那条
    sub_stems = {s.name[:-len('cut_words.json')].rstrip('._-') if s.name.endswith('cut_words.json') else s.stem
                 for s in subs}
    talk = next((v for v in videos if v.stem in sub_stems), None)
    if talk is None:
        voiced = [v for v in videos if infos[v]['audio']]
        talk = max(voiced, key=lambda v: infos[v]['dur'], default=None)

    rel = lambda p: str(p.relative_to(src))  # noqa: E731
    lines = [f'# 素材总览 · {src.name}', '', f'素材文件夹：`{src}`', '']
    lines += ['## 猜测（请和用户确认）', '']
    lines.append(f'- 口播视频：{"`" + rel(talk) + "`" if talk else "没认出来，问用户"}')
    lines.append(f'- 字幕／词级时间：{"、".join("`" + rel(s) + "`" for s in subs) if subs else "没有，只能按秒数写锚点"}')
    lines.append(f'- 花絮视频：{len([v for v in videos if v != talk])} 条；照片：{len(photos)} 张')
    lines += ['', '## 视频', '', '| 文件 | 时长 | 尺寸 | 有声音 | 接触表 |', '|---|---|---|---|---|']
    for v in videos:
        info = infos[v]
        tag = '（口播）' if v == talk else ''
        if v == talk:
            sheet_txt = '口播不出接触表，横屏时看 prepare.py 生成的 work/track_sheet.jpg'
        else:
            sp, why = video_sheet(v, info, args.frames, sheets / f'{v.stem}.jpg')
            sheet_txt = f'`sheets/{sp.name}`' if sp else why
        if info['rot'] % 180 != 0 and v != talk:
            sheet_txt += f'；带 {info["rot"]}° 旋转标记，接触表里画面若横躺，卡片写 `"autorotate": false`'
        lines.append(f'| `{rel(v)}`{tag} | {info["dur"]:.1f} 秒 | {info["w"]}×{info["h"]} | '
                     f'{"有" if info["audio"] else "无"} | {sheet_txt} |')
    if photos:
        bad = photo_sheet(photos, sheets / '照片总表.jpg')
        lines += ['', '## 照片', '', '缩略图总表：`sheets/照片总表.jpg`（P1、P2… 和下表序号对应）', '']
        lines += [f'- P{i} `{rel(p)}`' for i, p in enumerate(photos, 1)]
        if bad:
            lines += ['', f'打不开的照片（非 Mac 上的 HEIC 或文件损坏，请让用户导出成 JPG）：{"、".join(bad)}']
    others = [p for p in files if p not in videos and p not in photos and p not in subs]
    if others:
        lines += ['', '## 其他文件（没有用到）', ''] + [f'- `{rel(p)}`' for p in others[:30]]
    lines += ['', '接触表左上角的黄字是这一帧在原视频里的秒数，挑片段时把起点写进 `cards[].t`。', '']

    md = out / '素材总览.md'
    md.write_text('\n'.join(lines), encoding='utf-8')
    print('\n'.join(lines))
    print(f'已写出：{md}')


if __name__ == '__main__':
    main()
