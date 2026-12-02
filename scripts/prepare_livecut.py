#!/usr/bin/env python3
"""现场快剪（style: "livecut"）预处理：测配乐节拍、按拍排段、把每段花絮裁成卡片尺寸的逐帧图，写 plan.json。

由 prepare.py 在 project.json 写了 "style": "livecut" 时调用，不单独运行。
只用标准库、Pillow 和 ffmpeg（节拍检测是纯 Python，不需要 numpy）。
"""

from __future__ import annotations

from array import array
from pathlib import Path
import json
import math
import subprocess

from PIL import Image, ImageOps

from prepare import (  # noqa: E402  同目录脚本
    FPS, H, IMG_EXT, ROOT, W,
    apply_blurs, ffprobe_duration, ffprobe_wh, open_image_rgb, resolve_path, run,
)

EXIT = 8  # 和 LiveCutFilm.tsx 一致：上一段在下一段开头留几帧退场

# 各位置的存图尺寸（比显示尺寸略大，推镜时不糊）
SIZES = {
    'card': (760, 991),    # 显示 690×900
    'open': (400, 500),    # 显示 340×425
    'strips': (770, 220),  # 显示 700×200
    'end': (770, 578),     # 显示 700×525
}


# ---------------- 节拍 ----------------

def detect_beats(music: Path, src: float, scan: float = 40.0) -> tuple[float, float, float]:
    """返回 (bpm, 第一拍相对 src 的秒数, 节拍清晰度 0–1)。纯 Python：能量起音包络 + 自相关定速 + 网格找相位。"""
    sr, hop = 8000, 80  # 10ms 一格
    raw = subprocess.run(
        ['ffmpeg', '-v', 'error', '-ss', f'{src:.3f}', '-t', f'{scan:.1f}', '-i', str(music),
         '-ac', '1', '-ar', str(sr), '-af', 'highpass=f=60', '-f', 's16le', '-'],
        check=True, capture_output=True,
    ).stdout
    pcm = array('h')
    pcm.frombytes(raw[: len(raw) // 2 * 2])
    n_hop = len(pcm) // hop
    if n_hop < 400:
        raise SystemExit(f'配乐太短或读不出声音：{music}')
    loge = []
    for i in range(n_hop):
        seg = pcm[i * hop:(i + 1) * hop]
        e = 0
        for x in seg:
            e += x * x
        loge.append(math.log(e / hop + 100.0))
    onset = [0.0] + [max(0.0, loge[i] - loge[i - 1]) for i in range(1, n_hop)]
    # 去掉慢变化：减 0.5 秒滑动平均
    win = 50
    acc = 0.0
    smooth = []
    for i, v in enumerate(onset):
        acc += v
        if i >= win:
            acc -= onset[i - win]
        smooth.append(acc / min(i + 1, win))
    env = [max(0.0, v - s) for v, s in zip(onset, smooth)]
    mean = sum(env) / len(env)
    o = [v - mean for v in env]
    n = len(o)

    def ac(lag: int) -> float:
        return sum(o[i] * o[i + lag] for i in range(n - lag)) / (n - lag)

    lags = range(int(6000 / 180), int(6000 / 66) + 1)
    scores = {}
    for L in lags:
        bpm = 6000.0 / L
        prior = math.exp(-0.5 * (math.log2(bpm / 120.0) / 0.9) ** 2)
        scores[L] = ac(L) * prior
    best = max(scores, key=scores.get)
    # 抛物线插值求小数周期
    a, b, c = scores.get(best - 1, scores[best]), scores[best], scores.get(best + 1, scores[best])
    den = a - 2 * b + c
    shift = 0.5 * (a - c) / den if den != 0 else 0.0
    period = best + max(-0.5, min(0.5, shift))
    bpm = 6000.0 / period
    # 相位：网格上起音和最大
    best_off, best_sc, total_sc = 0, -1.0, 0.0
    for off in range(int(period)):
        sc = 0.0
        k = 0
        while True:
            idx = int(round(off + k * period))
            if idx >= n:
                break
            sc += env[idx]
            k += 1
        total_sc += sc
        if sc > best_sc:
            best_off, best_sc = off, sc
    clarity = best_sc / (total_sc / max(1, int(period))) - 1.0 if total_sc > 0 else 0.0
    return round(bpm, 2), best_off / 100.0, round(clarity, 2)


# ---------------- 素材 ----------------

def crop_rect(sw: int, sh: int, tw: int, th: int, item: dict) -> tuple[int, int, int, int]:
    """取景：view [x, y, w] 原素材像素（高按目标比例算）；否则 pos [fx, fy] 为取景中心比例、scale 为取景占最大可裁范围的比例。"""
    ar = tw / th
    if item.get('view'):
        x, y, w = (float(v) for v in item['view'][:3])
        h = w / ar
        if x < 0 or y < 0 or x + w > sw + 0.5 or y + h > sh + 0.5:
            raise SystemExit(f"取景框 {item['view']} 超出素材尺寸 {sw}×{sh}（按目标比例推算高度 {h:.0f}）")
        return round(x), round(y), round(w), round(h)
    cw = min(float(sw), sh * ar)
    sc = float(item.get('scale', 1.0))
    cw *= max(0.2, min(1.0, sc))
    ch = cw / ar
    fx, fy = (float(v) for v in item.get('pos', [0.5, 0.5]))
    x = min(max(0.0, fx * sw - cw / 2), sw - cw)
    y = min(max(0.0, fy * sh - ch / 2), sh - ch)
    return round(x), round(y), round(cw), round(ch)


def prep_media(item: dict, slot: str, mid: str, span: int, bases: list[Path], out: Path) -> int:
    """把一段素材裁成 slot 尺寸的逐帧图，写到 assets/lc/<mid>/，返回帧数（照片为 1）。"""
    src_raw = item.get('src')
    if not src_raw:
        raise SystemExit(f'{mid}：缺少 src 素材路径')
    src = resolve_path(src_raw, bases)
    if not src.is_file():
        raise SystemExit(f'找不到素材：{src}')
    tw, th = SIZES[slot]
    d = out / 'assets' / 'lc' / mid
    d.mkdir(parents=True, exist_ok=True)
    blurs = [list(map(int, b)) for b in item.get('blur', [])]
    is_img = src.suffix.lower() in IMG_EXT
    key = json.dumps([str(src), round(src.stat().st_mtime, 2), slot, span, item.get('t', 0), item.get('speed', 1),
                      item.get('view'), item.get('pos'), item.get('scale'), blurs, item.get('autorotate', True)])
    stamp = d / 'key.json'
    if stamp.exists() and stamp.read_text() == key and list(d.glob('f*.jpg')):
        return len(list(d.glob('f*.jpg')))
    for old in d.glob('f*.jpg'):
        old.unlink()

    if is_img:
        im = ImageOps.exif_transpose(open_image_rgb(src, out / 'work', f'lc_{mid}'))
        im = apply_blurs(im, blurs)
        x, y, w, h = crop_rect(im.size[0], im.size[1], tw, th, item)
        im.crop((x, y, x + w, y + h)).resize((tw, th), Image.Resampling.LANCZOS).save(d / 'f00000.jpg', quality=90)
        stamp.write_text(key)
        return 1

    auto_rot = item.get('autorotate', True) is not False
    sw, sh = ffprobe_wh(src, autorotate=auto_rot)
    t0 = float(item.get('t', 0.0))
    sp = float(item.get('speed', 1.0))
    dur = ffprobe_duration(src)
    if t0 >= dur:
        raise SystemExit(f'{src.name}：起点 {t0}s 超过素材时长 {dur:.1f}s')
    x, y, w, h = crop_rect(sw, sh, tw, th, item)
    chain = ['[0:v]null[v0]']
    cur = 'v0'
    for i, (bx0, by0, bx1, by1) in enumerate(blurs):
        bx0, by0 = max(0, min(sw - 2, bx0)), max(0, min(sh - 2, by0))
        bw, bh = max(2, min(sw, bx1) - bx0), max(2, min(sh, by1) - by0)
        chain.append(f'[{cur}]split[a{i}][b{i}];[b{i}]crop={bw}:{bh}:{bx0}:{by0},gblur=sigma=40[c{i}];'
                     f'[a{i}][c{i}]overlay={bx0}:{by0}[v{i + 1}]')
        cur = f'v{i + 1}'
    chain.append(f'[{cur}]crop={w}:{h}:{x}:{y},scale={tw}:{th}:flags=lanczos,setpts=(PTS-STARTPTS)/{sp},fps={FPS}[out]')
    run([
        'ffmpeg', '-v', 'error', '-y', *([] if auto_rot else ['-noautorotate']),
        '-ss', f'{t0:.3f}', '-t', f'{span / FPS * sp + 0.5:.3f}', '-i', str(src),
        '-filter_complex', ';'.join(chain), '-map', '[out]',
        '-frames:v', str(span), '-q:v', '3', '-start_number', '0', str(d / 'f%05d.jpg'),
    ])
    got = len(list(d.glob('f*.jpg')))
    if got == 0:
        raise SystemExit(f'{src.name} 在第 {t0} 秒后抽不出画面')
    if got < span - EXIT:
        print(f'提示：{mid}（{src.name} 第 {t0}s 起）素材不够长，只有 {got / FPS:.1f}s，'
              f'需要 {(span - EXIT) / FPS:.1f}s，后面会定格在最后一帧')
    stamp.write_text(key)
    return got


# ---------------- 主流程 ----------------

def _lines(v) -> list[str]:
    if v is None:
        return []
    return [v] if isinstance(v, str) else [str(x) for x in v]


def run_livecut(proj: dict, bases: list[Path], out: Path, end_sec: float | None) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / 'work').mkdir(exist_ok=True)
    (out / 'frames').mkdir(exist_ok=True)  # 快剪没有口播底片，留空目录给渲染器

    segs_raw = proj.get('segments') or []
    if not segs_raw:
        raise SystemExit('现场快剪需要 segments（开头拼贴、实拍卡、横条、合影收尾）')

    # 配乐与节拍
    mcfg = proj.get('music')
    if isinstance(mcfg, list):
        mcfg = mcfg[0] if mcfg else None
    if not mcfg or not mcfg.get('file'):
        raise SystemExit('现场快剪需要一首配乐：project.json 写 "music": {"file": "xxx.mp3"}')
    mfile = resolve_path(mcfg['file'], bases)
    if not mfile.is_file():
        raise SystemExit(f'找不到配乐：{mfile}')
    msrc = float(mcfg.get('src', 0.0))
    if mcfg.get('bpm'):
        bpm = float(mcfg['bpm'])
        beat0 = float(mcfg.get('beat0', 0.0))
        clarity = None
        print(f'节拍：按 project.json 写的 {bpm} 拍/分，第一拍在配乐第 {msrc + beat0:.2f} 秒')
    else:
        bpm, beat0, clarity = detect_beats(mfile, msrc)
        print(f'节拍：测得 {bpm} 拍/分，第一拍在配乐第 {msrc + beat0:.2f} 秒（清晰度 {clarity}；'
              f'低于 0.5 说明鼓点不明显，建议手动写 bpm）')
        if bpm < 90:
            # 慢歌按两倍速切，画面才有快剪感
            print(f'提示：{bpm} 拍/分偏慢，按每拍再分一半排镜头（{bpm * 2:.1f}）')
            bpm *= 2
    spb = 60.0 / bpm
    music_start = msrc + beat0

    def gf(k: float) -> int:
        return int(round(k * spb * FPS))

    total_beats = 0.0
    for s in segs_raw:
        total_beats += float(s.get('beats') or 0) or _default_beats(s)
    n_full = gf(total_beats)
    n = min(n_full, int(round(end_sec * FPS))) if end_sec else n_full
    mdur = ffprobe_duration(mfile)
    if music_start + n / FPS > mdur + 0.05:
        raise SystemExit(f'配乐从第 {music_start:.1f} 秒起只剩 {mdur - music_start:.1f} 秒，'
                         f'不够 {n / FPS:.1f} 秒：减少段落拍数或换一首更长的')

    segs_out = []
    sfx: list[list] = []
    b = 0.0
    for si, s in enumerate(segs_raw):
        typ = s.get('type', 'card')
        nb = float(s.get('beats') or 0) or _default_beats(s)
        f0, f1 = gf(b), gf(b + nb)
        if f0 >= n:
            break
        f1 = min(f1, n)

        def at_beat(k: float) -> int:
            return min(f1 - 1, gf(b + k))

        seg: dict = {'type': typ, 'f0': f0, 'f1': f1, 'items': []}
        if typ == 'open':
            items = s.get('items', [])[:4]
            every = float(s.get('every', 1))
            for ii, it in enumerate(items):
                at = at_beat(float(it.get('beat', ii * every)))
                seg['items'].append({'_raw': it, 'at': at})
                sfx.append([at, 'thump'])
            tl = _lines(s.get('title'))
            if tl:
                ta = s.get('title_at') or [len(items) * every, len(items) * every + 1]
                seg['title'] = {'lines': tl, 'at': [at_beat(float(x)) for x in ta]}
                sfx.append([seg['title']['at'][-1], 'pop'])
        elif typ == 'card':
            items = s.get('items') or [s]
            k = 0.0
            for it in items:
                seg['items'].append({'_raw': it, 'at': at_beat(k)})
                k += float(it.get('beats', nb / len(items)))
            tl = _lines(s.get('text'))
            if tl:
                ta = s.get('text_at') or [0, 1]
                seg['text'] = {'lines': tl, 'at': [at_beat(float(x)) for x in ta]}
            seg['tag'] = s.get('tag', '现场')
            if s.get('cap'):
                seg['cap'] = s['cap']
            prev_type = segs_raw[si - 1].get('type', 'card') if si else None
            seg['enter'] = s.get('enter') or ('rise' if prev_type in (None, 'open', 'strips') else 'cut')
            if seg['enter'] == 'rise':
                sfx.append([f0, 'whoosh'])
        elif typ == 'strips':
            items = s.get('items', [])[:4]
            every = float(s.get('every', 2))
            for ii, it in enumerate(items):
                at = at_beat(ii * every)
                seg['items'].append({'_raw': it, 'at': at, 'label': it.get('label', ''),
                                     'no': it.get('no', f'{ii + 1:02d}')})
                sfx.append([at, 'pop'])
            tl = _lines(s.get('title'))
            if tl:
                seg['title'] = {'lines': tl, 'at': [f0]}
        elif typ == 'end':
            src_item = s if s.get('src') else (s.get('items') or [{}])[0]
            seg['items'].append({'_raw': src_item, 'at': f0})
            tl = _lines(s.get('title'))
            if tl:
                ta = s.get('title_at') or [1, 2]
                seg['title'] = {'lines': tl, 'at': [at_beat(float(x)) for x in ta]}
                sfx.append([seg['title']['at'][-1], 'ding'])
        else:
            raise SystemExit(f'第 {si + 1} 段 type 写成了 {typ!r}，只支持 open / card / strips / end')
        segs_out.append(seg)
        b += nb

    if segs_out and segs_out[-1]['f1'] < n:
        segs_out[-1]['f1'] = n

    # 抽素材
    for si, seg in enumerate(segs_out):
        items = seg['items']
        for ii, it in enumerate(items):
            mid = f'{si:02d}_{ii:02d}'
            if seg['type'] == 'card' and ii + 1 < len(items):
                f_end = items[ii + 1]['at']
            else:
                f_end = seg['f1']
            span = max(1, min(n, f_end + EXIT) - it['at'])
            raw = it.pop('_raw')
            got = prep_media(raw, seg['type'], mid, span, bases, out)
            it.update({'id': mid, 'n': got, 'f0': it['at']})
        print(f"段 {si + 1} {seg['type']:6s} {seg['f0'] / FPS:5.2f}–{seg['f1'] / FPS:5.2f}s  素材 {len(items)} 条")

    # 无口播：写一段静音当人声轨，混音脚本照常定标
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000',
         '-t', f'{n / FPS:.3f}', '-c:a', 'pcm_s16le', str(out / 'voice.wav')])

    use_sfx = proj.get('sfx', True) is not False
    sfx = sorted(s for s in sfx if 0 <= s[0] < n) if use_sfx else []
    beats = []
    for seg in segs_out:
        beats.append({'kind': seg['type'], 'layout': 'livecut', 'from': seg['f0'], 'to': seg['f1'],
                      'sfx': [s for s in sfx if seg['f0'] <= s[0] < seg['f1']]})

    badge_raw = str(proj.get('badge') or '').strip()
    city_raw = str(proj.get('city') or '').strip()
    badge_text = badge_raw or (f'生财有术线下聚会 · {city_raw}' if city_raw else '')

    plan = {
        'style': 'livecut',
        'fps': FPS,
        'width': W,
        'height': H,
        'duration_frames': n,
        'seriesTitle': proj.get('seriesTitle', ''),
        'badge': badge_text,
        'theme': proj.get('theme', {}),
        'lc': {
            'bpm': round(bpm, 2),
            'grid': [gf(k) for k in range(int(total_beats) + 1) if gf(k) < n],
            'header': proj.get('header', '生财有术 · 线下见'),
            'segs': segs_out,
        },
        'srcw': [0, 0, 1, 1],
        'crop': [],
        'marks': [],
        'beats': beats,
        'music': [{
            'start': 0.0,
            'file': str(mfile),
            'src': round(music_start, 3),
            'exact': True,
            'fade_in': 0.02,
            'credit': mcfg.get('credit', ''),
        }],
        'music_main': True,
        'hold': [],
        'voice_gain': 0.0,
        'files': {
            'frames': str((out / 'frames').resolve()),
            'assets': str((out / 'assets').resolve()),
            'fonts': str((ROOT / 'assets' / 'fonts').resolve()),
        },
        'bc': {'total': n, 'cards': [], 'sharp': [], 'holdFrame': None, 'blocks': [],
               'checks': [], 'tabs': [], 'chips': []},
    }
    (out / 'plan.json').write_text(json.dumps(plan, ensure_ascii=False) + '\n', encoding='utf-8')
    el_out = out.parent / f'{out.name}-el'
    el_out.mkdir(parents=True, exist_ok=True)
    (el_out / 'plan.json').write_text(json.dumps(dict(plan, x_el=True), ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'✓ 现场快剪预处理完成：{n} 帧（{n / FPS:.2f}s），{bpm:.1f} 拍/分，{len(segs_out)} 段，已写入 {out / "plan.json"}')


def _default_beats(s: dict) -> float:
    typ = s.get('type', 'card')
    if typ == 'open':
        k = len(s.get('items', [])[:4])
        return float(k + (2 if s.get('title') else 0)) or 4.0
    if typ == 'card' and s.get('items'):
        return float(sum(float(it.get('beats', 1)) for it in s['items']))
    if typ == 'strips':
        k = len(s.get('items', [])[:4])
        return float(k * float(s.get('every', 2)) + 2)
    if typ == 'end':
        return 8.0
    return 4.0
