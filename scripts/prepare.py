#!/usr/bin/env python3
"""预处理脚本：读入 project.json，抽帧、人声定标、裁切现场素材、解析口播锚点，生成 plan.json 与 -el 体检计划。"""

from __future__ import annotations

from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import face_track  # noqa: E402  跟脸取景（OpenCV 可选，没装时自动退回居中）

if sys.platform == 'darwin':
    for p in ('/opt/homebrew/bin', '/usr/local/bin'):
        if Path(p).is_dir() and p not in os.environ.get('PATH', '').split(os.pathsep):
            os.environ['PATH'] = p + os.pathsep + os.environ.get('PATH', '')

FPS = 30
W, H = 1080, 1920
RW, RH = 770, 604
AR = RW / RH
IMG_EXT = {'.jpg', '.jpeg', '.png', '.webp', '.heic'}
ROT_SEQ = [2.0, -2.5, 2.0, -2.0, 2.5, -2.0]


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def video_rotation(stream: dict) -> int:
    """读视频流里的旋转标记（手机拍摄常见 ±90°），没有就返回 0。"""
    for sd in stream.get('side_data_list') or []:
        if 'rotation' in sd:
            return int(float(sd['rotation']))
    rot = (stream.get('tags') or {}).get('rotate')
    return int(float(rot)) if rot else 0


def ffprobe_wh(p: Path, autorotate: bool = True) -> tuple[int, int]:
    """返回 ffmpeg 抽帧后实际得到的画面尺寸。
    手机竖拍视频常存成 1920×1080 再带一个 ±90° 旋转标记，ffmpeg 抽帧时会自动转正，
    所以这里按旋转标记交换宽高，裁切窗才和抽出来的帧对得上。autorotate=False 时按原始方向。"""
    info = json.loads(run([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height:stream_side_data=rotation:stream_tags=rotate',
        '-of', 'json', str(p),
    ]).stdout or '{}')
    streams = info.get('streams') or []
    if not streams or not streams[0].get('width') or not streams[0].get('height'):
        raise SystemExit(f'读不到视频画面尺寸：{p}')
    w, h = int(streams[0]['width']), int(streams[0]['height'])
    if autorotate and video_rotation(streams[0]) % 180 != 0:
        w, h = h, w
    return w, h


def ffprobe_duration(p: Path) -> float:
    out = run([
        'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
        '-of', 'csv=p=0', str(p),
    ]).stdout.strip()
    return float(out)


def has_audio_stream(p: Path) -> bool:
    out = run([
        'ffprobe', '-v', 'error', '-select_streams', 'a:0',
        '-show_entries', 'stream=index', '-of', 'csv=p=0', str(p),
    ]).stdout.strip()
    return bool(out)


def parse_srt_time(s: str) -> float:
    s = s.strip().replace(',', '.')
    hh, mm, ss = s.split(':')
    return int(hh) * 3600 + int(mm) * 60 + float(ss)


def parse_srt(srt_path: Path) -> tuple[list[dict], list[dict]]:
    """解析标准 .srt 文件为词级时间列表与原始分句列表。"""
    raw = srt_path.read_text(encoding='utf-8-sig')
    blocks = re.split(r'\r?\n\s*\r?\n', raw.strip())
    words: list[dict] = []
    cues: list[dict] = []
    for idx, blk in enumerate(blocks):
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines:
            continue
        t_idx = next((i for i, ln in enumerate(lines) if '-->' in ln), -1)
        if t_idx < 0:
            continue
        m = re.match(
            r'(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})',
            lines[t_idx],
        )
        if not m:
            continue
        t0 = parse_srt_time(m.group(1))
        t1 = max(t0 + 0.05, parse_srt_time(m.group(2)))
        body = ' '.join(lines[t_idx + 1 :])
        body = re.sub(r'<[^>]+>', '', body).strip()
        if not body:
            continue
        cues.append({'start': round(t0, 3), 'end': round(t1, 3), 'text': body, 'seg': idx})
        # 按字符/英文词拆分，把整句时间平滑映射到字词上
        tokens = re.findall(r'[A-Za-z0-9_.-]+|[^\s]', body)
        if not tokens:
            continue
        weights = [max(1.0, len(tok) * 0.65) if tok.isascii() else 1.0 for tok in tokens]
        total_w = sum(weights)
        cur_t = t0
        span = t1 - t0
        for tok, wt in zip(tokens, weights):
            dt = span * (wt / total_w)
            words.append({
                'text': tok,
                'start': round(cur_t, 4),
                'end': round(cur_t + dt, 4),
                'seg': idx,
            })
            cur_t += dt
    return words, cues


def load_words(words_path: Path | None) -> tuple[list[dict], list[dict] | None]:
    if not words_path:
        return [], None
    if words_path.suffix.lower() == '.srt':
        return parse_srt(words_path)
    data = json.loads(words_path.read_text(encoding='utf-8'))
    if isinstance(data, dict) and 'words' in data:
        return data['words'], data.get('cues')
    raise SystemExit(f'不支持的转录文件格式（需要 cut_words.json 或 .srt）：{words_path}')


class AnchorClock:
    """将秒数、{"sec": x}、{"frame": n} 或口播短语锚点统一换算成整数帧号。"""

    def __init__(self, words: list[dict], fps: int = FPS):
        self.fps = fps
        self.text = ''
        self.fi: list[int] = []
        for w in words:
            t = str(w.get('text', ''))
            st = round(float(w.get('start', 0)) * fps)
            self.text += t
            self.fi.extend([st] * len(t))

    def resolve(self, v, after: int = 0, total_frames: int | None = None) -> int:
        if isinstance(v, bool):
            raise SystemExit(f'锚点不能是布尔值：{v}')
        if isinstance(v, (int, float)):
            return max(0, round(float(v) * self.fps))
        if isinstance(v, dict):
            if 'frame' in v:
                return max(0, int(v['frame']))
            if 'sec' in v:
                return max(0, round(float(v['sec']) * self.fps))
        if isinstance(v, str):
            if v == '@end' and total_frames is not None:
                return total_frames
            if not self.text:
                raise SystemExit(f'项目未配置口播字幕/转录文件，无法使用文字锚点「{v}」，请改用秒数')
            start_idx = next((i for i, f in enumerate(self.fi) if f >= after), len(self.fi))
            k = self.text.find(v, start_idx)
            if k < 0:
                raise SystemExit(f'在 {after} 帧之后找不到口播短语「{v}」，可用 --words 查看原文')
            return self.fi[k]
        raise SystemExit(f'无法识别的锚点格式：{v!r}')


def resolve_path(raw_p: str, bases: list[Path]) -> Path:
    p = Path(raw_p).expanduser()
    if p.is_absolute():
        return p
    for b in bases:
        cand = (b / p).resolve()
        if cand.exists():
            return cand
    return (bases[0] / p).resolve()


def ease_io(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def rect_from_view(v, sw: int, sh: int) -> list[float]:
    if v is None:
        cw = min(float(sw), float(sh) * AR)
        ch = cw / AR
        return [(sw - cw) / 2, (sh - ch) / 2, cw, ch]
    x, y, w = float(v[0]), float(v[1]), float(v[2])
    h = w / AR
    if w <= 0 or x < 0 or y < 0 or x + w > sw + 0.5 or y + h > sh + 0.5:
        raise SystemExit(
            f'取景框 {v} 超出素材尺寸 {sw}×{sh}（按 770:604 推算高度为 {h:.0f}）'
        )
    return [x, y, w, h]


def open_image_rgb(src: Path, cache_dir: Path, name_stem: str) -> Image.Image:
    if src.suffix.lower() == '.heic':
        if sys.platform != 'darwin':
            raise SystemExit(f'非 macOS 系统请先将 HEIC 转为 JPG/PNG：{src}')
        tmp_jpg = cache_dir / f'{name_stem}_heic.jpg'
        if not tmp_jpg.exists():
            run(['sips', '-s', 'format', 'jpeg', str(src), '--out', str(tmp_jpg)])
        return Image.open(tmp_jpg).convert('RGB')
    return Image.open(src).convert('RGB')


def apply_blurs(im: Image.Image, blurs: list[list[int]]) -> Image.Image:
    if not blurs:
        return im
    out = im.copy()
    sw, sh = out.size
    for b in blurs:
        x0 = max(0, min(sw, int(b[0])))
        y0 = max(0, min(sh, int(b[1])))
        x1 = max(x0, min(sw, int(b[2])))
        y1 = max(y0, min(sh, int(b[3])))
        if x1 > x0 and y1 > y0:
            patch = out.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(18))
            out.paste(patch, (x0, y0))
    return out


def extract_base_frames(cut: Path, out: Path, n: int, warm: bool, crop_x: float = 0.5,
                        x_expr: str | None = None) -> None:
    d = out / 'frames'
    d.mkdir(parents=True, exist_ok=True)
    stamp = out / 'work' / 'frames_key.json'
    stamp.parent.mkdir(parents=True, exist_ok=True)
    sig = json.dumps({
        'cut': str(cut.resolve()),
        'mtime': round(cut.stat().st_mtime, 2),
        'n': n,
        'warm': bool(warm),
        'crop_x': round(float(crop_x), 4),
        'track': hashlib.sha1(x_expr.encode()).hexdigest()[:16] if x_expr else None,
    }, sort_keys=True)
    existing = list(d.glob('f*.jpg'))
    if stamp.exists() and stamp.read_text() == sig and len(existing) == n:
        return
    for p in existing:
        p.unlink()
    cw, ch = ffprobe_wh(cut)
    if cw == W and ch == H:
        scale_vf = f'fps={FPS}'
    elif abs((cw / ch) - (W / H)) < 0.02:
        scale_vf = f'fps={FPS},scale={W}:{H}:flags=lanczos'
    elif (cw / ch) > (W / H) + 0.02:
        crop_w = min(cw, round(ch * W / H))
        if x_expr:
            print(f'提示：粗剪为横屏 {cw}×{ch}，按取景计划（跟脸／演示重点）裁成竖屏 {W}×{H}')
            scale_vf = f"fps={FPS},crop={crop_w}:{ch}:'{x_expr}':0,scale={W}:{H}:flags=lanczos"
        else:
            cx = round(cw * min(1.0, max(0.0, float(crop_x))))
            x0 = max(0, min(cw - crop_w, cx - crop_w // 2))
            print(f'提示：粗剪为横屏 {cw}×{ch}，已按 cut_crop_x={crop_x:.2f} 裁切为竖屏 {W}×{H}')
            scale_vf = f'fps={FPS},crop={crop_w}:{ch}:{x0}:0,scale={W}:{H}:flags=lanczos'
    else:
        scale_vf = f'fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}'
    if warm:
        scale_vf += ',colortemperature=temperature=6000:mix=1,eq=saturation=1.04'
    run([
        'ffmpeg', '-v', 'error', '-y', '-i', str(cut),
        '-vf', scale_vf, '-frames:v', str(n), '-q:v', '2',
        '-start_number', '0', str(d / 'f%05d.jpg'),
    ])
    stamp.write_text(sig)


def extract_voice(cut: Path, out: Path, n: int) -> float:
    dur = n / FPS
    dst = out / 'voice.wav'
    if not has_audio_stream(cut):
        run([
            'ffmpeg', '-v', 'error', '-y', '-f', 'lavfi',
            '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000',
            '-t', f'{dur:.4f}', '-c:a', 'pcm_s24le', str(dst),
        ])
        return 0.0

    err = run([
        'ffmpeg', '-hide_banner', '-i', str(cut), '-t', f'{dur:.4f}',
        '-af', 'ebur128=peak=true:framelog=quiet', '-f', 'null', '-',
    ]).stderr
    i_matches = re.findall(r'I:\s+(-?[\d.]+) LUFS', err)
    tp_matches = re.findall(r'Peak:\s+(-?[\d.]+) dBFS', err)
    in_i = float(i_matches[-1]) if i_matches else -70.0
    tp0 = float(tp_matches[-1]) if tp_matches else -70.0
    if in_i <= -65.0:
        gain = 0.0
        af = 'aresample=48000'
    else:
        gain = round(min(-16.0 - in_i, -1.5 - tp0), 2)
        af = f'volume={gain}dB,aresample=48000'
    run([
        'ffmpeg', '-v', 'error', '-y', '-i', str(cut), '-t', f'{dur:.4f}',
        '-vn', '-af', af, '-ac', '2', '-c:a', 'pcm_s24le', str(dst),
    ])
    return gain


def parse_face_crop(raw) -> list[int]:
    if isinstance(raw, list) and len(raw) == 3:
        x, y, s = [int(round(v)) for v in raw]
        return [x, y, s, s]
    if isinstance(raw, list) and len(raw) == 4:
        x, y, w, h = [int(round(v)) for v in raw]
        s = min(w, h)
        return [x, y, s, s]
    return [120, 480, 840, 840]


def main() -> None:
    ap = argparse.ArgumentParser(description='准备深蓝橙口播包装所需素材与 plan.json')
    ap.add_argument('--project', required=True, help='project.json 路径')
    ap.add_argument('--end', type=float, default=None, help='截断秒数（默认使用粗剪全长）')
    ap.add_argument('--out', default=None, help='输出目录（例如 outputs/my_video）')
    ap.add_argument('--words', action='store_true', help='仅打印口播词级时间表，方便挑文字锚点')
    args = ap.parse_args()

    proj_path = Path(args.project).resolve()
    if not proj_path.is_file():
        raise SystemExit(f'找不到项目文件：{proj_path}')
    proj = json.loads(proj_path.read_text(encoding='utf-8'))

    bases = [proj_path.parent]
    if proj.get('folder'):
        f_dir = Path(str(proj['folder'])).expanduser()
        if not f_dir.is_absolute():
            f_dir = (proj_path.parent / f_dir).resolve()
        bases.insert(0, f_dir)
    bases.append(ROOT)

    # 现场快剪（无口播、跟配乐卡点）走单独的预处理
    if str(proj.get('style', '')).strip().lower() == 'livecut':
        if args.words:
            print('现场快剪没有口播，不需要词级时间表；镜头起点看 peek.py 的接触表定')
            return
        if not args.out:
            raise SystemExit('请指定 --out <输出目录>')
        import prepare_livecut
        prepare_livecut.run_livecut(proj, bases, Path(args.out).resolve(), args.end)
        return

    words_raw = proj.get('words')
    words_path = resolve_path(words_raw, bases) if words_raw else None
    if words_path and not words_path.exists():
        raise SystemExit(f'找不到字幕/转录文件：{words_path}')
    words, raw_cues = load_words(words_path)
    clock = AnchorClock(words, FPS)

    if args.words:
        if not words:
            print('（当前项目未配置 words 转录/字幕文件，请在 project.json 中使用数字秒数作为锚点）')
            return
        line = ''
        t0 = None
        for w in words:
            if t0 is None:
                t0 = w['start']
            line += w['text']
            if len(line) >= 24:
                print(f'{t0:7.2f}s  帧{round(t0 * FPS):5d}  {line}')
                line = ''
                t0 = None
        if line and t0 is not None:
            print(f'{t0:7.2f}s  帧{round(t0 * FPS):5d}  {line}')
        return

    if not args.out:
        raise SystemExit('请指定 --out <输出目录>')
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = out / 'work'
    work.mkdir(parents=True, exist_ok=True)

    if words_path:
        (work / 'words.json').write_text(
            json.dumps({'words': words, 'cues': raw_cues}, ensure_ascii=False, indent=1),
            encoding='utf-8',
        )

    cut_raw = proj.get('cut')
    if not cut_raw:
        raise SystemExit('project.json 缺少 cut（粗剪视频路径）')
    cut = resolve_path(cut_raw, bases)
    if not cut.is_file():
        raise SystemExit(f'找不到粗剪视频：{cut}')

    total_sec = ffprobe_duration(cut)
    use_sec = min(total_sec, args.end) if args.end is not None else total_sec
    n = max(1, round(use_sec * FPS))

    print(f'粗剪：{cut.name}（总时长 {total_sec:.2f}s，本次准备 {use_sec:.2f}s = {n} 帧）')
    # 横屏裁竖屏：cut_crop_x 写数字是固定位置；写 "auto" 就跟着说话的人走（需要 OpenCV，没装时退回居中）
    crop_cfg = proj.get('cut_crop_x', 0.5)
    face_cfg = proj.get('face_crop')
    track_auto = isinstance(crop_cfg, str) and crop_cfg.strip().lower() == 'auto'
    crop_x = 0.5 if track_auto else float(crop_cfg)
    x_expr = None
    auto_face = None
    cw0, ch0 = ffprobe_wh(cut)
    is_wide = (cw0 / ch0) > (W / H) + 0.02
    want_face_auto = (isinstance(face_cfg, str) and face_cfg.strip().lower() == 'auto') or (face_cfg is None and track_auto)
    # 演示重点：举手机、指屏幕这类镜头，按分镜表把裁切窗固定到画面里的重点位置（不需要 OpenCV）
    focus: list[dict] = []
    for item in proj.get('focus', []):
        fa = clock.resolve(item['at'], 0, n)
        fb = clock.resolve(item['to'], fa + 1, n)
        fx_raw = item.get('x', 0.5)
        fx = 0.5 if isinstance(fx_raw, str) and fx_raw.strip().lower() == 'center' else float(fx_raw)
        if fa < n and fb > fa:
            focus.append({'t0': round(fa / FPS, 3), 't1': round(min(n, fb) / FPS, 3), 'cx': min(1.0, max(0.0, fx))})
    focus.sort(key=lambda f: f['t0'])
    for a_, b_ in zip(focus, focus[1:]):
        if b_['t0'] < a_['t1']:
            raise SystemExit(f"focus 时间段重叠：{a_['t0']}–{a_['t1']}s 和 {b_['t0']}–{b_['t1']}s")
    if focus and not is_wide:
        print('提示：粗剪已是竖屏，focus（演示重点）只对横屏裁竖屏生效，本次忽略')
    plan_t = None
    if track_auto and is_wide:
        plan_t, why = face_track.track_cut(cut, use_sec, cw0, ch0, W, H, crop_x, focus)
        if plan_t is None:
            print(f'提示：跟脸裁切没有启用（{why}），按居中裁切')
        else:
            auto_face = plan_t['face_crop']
            print(f"跟脸裁切：取样 {plan_t['samples']} 次、{plan_t['with_face']} 次找到人脸，"
                  f"镜头硬切 {plan_t['cuts']} 处，裁切窗移动 {len(plan_t['keys']) - 1} 次（明细见 work/face_track.json）")
    elif track_auto:
        print('提示：粗剪已是竖屏，不需要跟脸裁切')
    if plan_t is None and focus and is_wide:
        plan_t = face_track.static_plan(cw0, ch0, W, H, crop_x, focus)
    if plan_t is not None:
        x_expr = plan_t['expr']
        if focus:
            plan_t['focus'] = focus
            print('演示重点：' + '；'.join(f"{f['t0']:.1f}–{f['t1']:.1f}s 对准画面横向 {f['cx']:.0%} 处" for f in focus))
        (work / 'face_track.json').write_text(json.dumps(plan_t, ensure_ascii=False, indent=1), encoding='utf-8')
        sheet = face_track.track_sheet(cut, use_sec, cw0, ch0, plan_t['crop_w'], plan_t['keys'], focus,
                                       work / 'track_sheet.jpg')
        print(f'取景总览图：{sheet}（橙框＝裁切窗，蓝框＝演示重点段；交分镜表时一起给用户看）')
    if want_face_auto and auto_face is None and not is_wide:
        auto_face, why = face_track.face_crop_vertical(cut, use_sec, cw0, ch0, W, H)
        if auto_face is None:
            print(f'提示：橙圈人像自动取景没有启用（{why}），用默认位置')
    extract_base_frames(cut, out, n, bool(proj.get('warm', False)), crop_x, x_expr)
    voice_gain = extract_voice(cut, out, n)
    if want_face_auto and auto_face:
        srcw = parse_face_crop(auto_face)
        print(f'橙圈人像自动取景：face_crop = {auto_face}')
    else:
        srcw = parse_face_crop(face_cfg)

    # 解析人物清晰满屏区间
    sharp_ranges: list[list[int]] = []
    for pair in proj.get('sharp_ranges', []):
        a = clock.resolve(pair[0], 0, n)
        b = clock.resolve(pair[1], a + 1, n)
        if a < n and b > a:
            sharp_ranges.append([a, min(n, b)])
    b_start = {0} | {b for _, b in sharp_ranges}
    b_end = {a for a, _ in sharp_ranges}

    # 处理卡片与现场素材
    rec_dir = out / 'assets' / 'rec'
    rec_dir.mkdir(parents=True, exist_ok=True)
    crop_track: list[list[float] | None] = [None] * n
    marks: list[dict] = []
    cards_out: list[dict] = []

    raw_cards = proj.get('cards', [])
    for idx, c in enumerate(raw_cards):
        kind = c.get('kind', 'media')
        f0 = clock.resolve(c.get('at', 0), 0, n) if idx > 0 or c.get('at', 0) != 0 else 0
        if f0 >= n:
            continue
        if c.get('to') is not None:
            f1 = min(n, clock.resolve(c['to'], f0 + 1, n))
        elif idx + 1 < len(raw_cards):
            f1 = min(n, clock.resolve(raw_cards[idx + 1].get('at', 0), f0 + 1, n))
        else:
            f1 = n
        if f1 <= f0:
            continue

        default_rot = -1.5 if kind == 'note' else ROT_SEQ[idx % len(ROT_SEQ)]
        rot = float(c.get('rot', default_rot))
        enter = c.get('enter') or ('none' if f0 == 0 else 'rise' if (f0 in b_start or kind == 'note') else 'stack')
        exit_mode = c.get('exit') or ('drop' if (f1 in b_end or (kind == 'note' and f1 < n)) else None)

        if kind == 'note':
            ticks = [clock.resolve(t, f0, n) for t in c.get('ticks', [])]
            stamp = clock.resolve(c['stamp'], f0, n) if c.get('stamp') is not None else f1 - 12
            card_obj = {
                'f0': f0, 'f1': f1, 'rot': rot, 'enter': enter,
                'kind': 'note',
                'head': c.get('head', '核心总结'),
                'rows': c.get('rows', []),
                'ticks': ticks,
                'stamp': stamp,
                'stampText': c.get('stampText', '稳'),
            }
            if enter == 'rise':
                card_obj['at'] = clock.resolve(c['rise_at'], f0, n) if c.get('rise_at') is not None else f0 + 6
            if exit_mode:
                card_obj['exit'] = exit_mode
            cards_out.append(card_obj)
            continue

        # 媒体卡片（照片或录屏/实拍视频）
        src_raw = c.get('src')
        if not src_raw:
            raise SystemExit(f'第 {idx + 1} 张媒体卡片缺少 src 路径')
        src_path = resolve_path(src_raw, bases)
        if not src_path.is_file():
            raise SystemExit(f'找不到卡片素材：{src_path}')

        tail = int(c.get('tail', 10 if exit_mode == 'drop' else 0))
        f2 = min(n, f1 + tail)
        seg_len = f2 - f0
        blurs = [list(map(int, b)) for b in c.get('blur', [])]

        is_img = src_path.suffix.lower() in IMG_EXT
        auto_rot = True
        if is_img:
            base_im = apply_blurs(open_image_rgb(src_path, work, f'card_{idx}'), blurs)
            sw, sh = base_im.size
            got_frames = None
        else:
            # 手机横着拍、却带了竖屏旋转标记的视频，转正后反而横躺；卡片写 "autorotate": false 按原始方向抽帧
            auto_rot = c.get('autorotate', True) is not False
            sw, sh = ffprobe_wh(src_path, autorotate=auto_rot)
            t_start = float(c.get('t', 0.0))
            sp = float(c.get('speed', 1.0))
            seg_dir = work / f'card_seg_{idx}'
            seg_dir.mkdir(parents=True, exist_ok=True)
            seg_key = json.dumps([str(src_path), round(src_path.stat().st_mtime, 2), t_start, sp, seg_len]
                                 + ([] if auto_rot else ['noautorotate']))
            seg_stamp = seg_dir / 'key.json'
            if not seg_stamp.exists() or seg_stamp.read_text() != seg_key or not list(seg_dir.glob('s*.jpg')):
                for old in seg_dir.glob('s*.jpg'):
                    old.unlink()
                run([
                    'ffmpeg', '-v', 'error', '-y', *([] if auto_rot else ['-noautorotate']),
                    '-ss', f'{t_start:.3f}',
                    '-i', str(src_path), '-t', f'{seg_len / FPS * sp + 0.5:.3f}',
                    '-vf', f'setpts=PTS/{sp},fps={FPS}', '-frames:v', str(seg_len),
                    '-q:v', '2', '-start_number', '0', str(seg_dir / 's%05d.jpg'),
                ])
                seg_stamp.write_text(seg_key)
            got_frames = sorted(seg_dir.glob('s*.jpg'))
            if not got_frames:
                raise SystemExit(f'视频素材 {src_path.name} 在第 {t_start} 秒后未能抽出画面')

        view_cfg = c.get('view')
        if isinstance(view_cfg, str) and view_cfg.strip().lower() == 'auto' and not is_img and not auto_rot:
            print(f'提示：第 {idx + 1} 张卡片写了 autorotate: false，自动取景不支持，按居中取景')
            view_cfg = None
        if isinstance(view_cfg, str) and view_cfg.strip().lower() == 'auto':
            span = 0.0 if is_img else seg_len / FPS * float(c.get('speed', 1.0))
            t_src = 0.0 if is_img else float(c.get('t', 0.0))
            view_cfg, why = face_track.auto_card_view(src_path, is_img, base_im if is_img else None,
                                                      t_src, span, sw, sh, AR)
            if view_cfg is None:
                print(f'提示：第 {idx + 1} 张卡片自动取景没有启用（{why}），按居中取景')
            else:
                print(f'第 {idx + 1} 张卡片自动取景：view = {view_cfg}（可直接抄进 project.json 再微调）')
        v0 = rect_from_view(view_cfg, sw, sh)
        zooms_spec = []
        for z in c.get('zooms', []):
            za = clock.resolve(z['at'], f0, n)
            zv = rect_from_view(z['view'], sw, sh)
            zd = max(1, round(float(z.get('dur', 0.8)) * FPS))
            zooms_spec.append((za, zv, zd))

        # 静态照片默认加轻微推镜，避免静止检测误报超过 4 秒死画面
        kb = c.get('ken_burns', 'in' if is_img and not zooms_spec else 'none')
        if is_img and not zooms_spec and kb in ('in', 'out') and seg_len > 10:
            x, y, w, h = v0
            dw, dh = w * 0.06, h * 0.06
            inner = [x + dw / 2, y + dh / 2, w - dw, h - dh]
            if kb == 'in':
                zooms_spec.append((f0, inner, max(1, seg_len - 1)))
            else:
                v0, inner = inner, v0
                zooms_spec.append((f0, inner, max(1, seg_len - 1)))

        for f in range(f0, f2):
            r = list(v0)
            for za, zv, zd in zooms_spec:
                if f >= za:
                    k = ease_io((f - za) / zd)
                    r = [p + (q - p) * k for p, q in zip(r, zv)]
            crop_track[f] = [round(v, 1) for v in r]
            if got_frames is None:
                im = base_im
            else:
                src_im = Image.open(got_frames[min(f - f0, len(got_frames) - 1)]).convert('RGB')
                im = apply_blurs(src_im, blurs)
            rx, ry, rw, rh = r
            cropped = im.crop((round(rx), round(ry), round(rx + rw), round(ry + rh)))
            cropped.resize((RW, RH), Image.Resampling.LANCZOS).save(rec_dir / f'f{f:05d}.jpg', quality=92)

        for m in c.get('marks', []):
            mf0 = clock.resolve(m['at'], f0, n)
            mf1 = min(f2, clock.resolve(m['to'], mf0 + 1, n)) if m.get('to') is not None else f1
            if mf1 > mf0:
                marks.append({'k': 'ring', 'f0': mf0, 'f1': mf1, 'b': m['box']})

        card_obj = {
            'f0': f0, 'f1': f1, 'rot': rot, 'enter': enter,
            'kind': 'media',
        }
        if enter == 'rise':
            card_obj['at'] = clock.resolve(c['rise_at'], f0, n) if c.get('rise_at') is not None else f0 + 6
        if exit_mode:
            card_obj['exit'] = exit_mode
        if c.get('cap') is not None:
            card_obj['cap'] = c['cap']
        if c.get('push'):
            p0 = clock.resolve(c['push'][0], f0, n)
            p1 = clock.resolve(c['push'][1], p0 + 1, n)
            card_obj['push'] = [p0, p1]
        cards_out.append(card_obj)

    for m in proj.get('marks', []):
        mf0 = clock.resolve(m['at'], 0, n)
        mf1 = min(n, clock.resolve(m['to'], mf0 + 1, n)) if m.get('to') is not None else n
        if mf1 > mf0:
            marks.append({'k': 'ring', 'f0': mf0, 'f1': mf1, 'b': m['box']})

    # 大数字块 / 标题块
    raw_blocks = proj.get('blocks', [])
    blocks_out = []
    for idx, b in enumerate(raw_blocks):
        f0 = clock.resolve(b.get('at', 0), 0, n) if idx > 0 or b.get('at', 0) != 0 else 0
        if f0 >= n:
            continue
        if b.get('to') is not None:
            f1 = min(n, clock.resolve(b['to'], f0 + 1, n))
        elif idx + 1 < len(raw_blocks):
            f1 = min(n, clock.resolve(raw_blocks[idx + 1].get('at', 0), f0 + 1, n))
        else:
            f1 = n
        if f1 <= f0:
            continue
        bo = {
            'f0': f0,
            'f1': f1,
            'kind': b.get('kind', 'number'),
            'title': b.get('title', ''),
        }
        for opt in ('num', 'size', 'sub', 'over', 'static'):
            if opt in b:
                bo[opt] = b[opt]
        if b.get('accent') is not None:
            bo['accent'] = clock.resolve(b['accent'], f0, n)
        blocks_out.append(bo)

    # 右侧预热清单
    checks_out = []
    for ck in proj.get('checklists', []):
        f0 = clock.resolve(ck['at'], 0, n)
        f1 = min(n, clock.resolve(ck['to'], f0 + 1, n))
        if f1 > f0:
            checks_out.append({'f0': f0, 'f1': f1, 'items': ck.get('items', [])})

    # 满屏页签
    tabs_out = []
    for tb in proj.get('tabs', []):
        items = [[clock.resolve(at, 0, n), txt] for at, txt in tb.get('items', [])]
        if not items:
            continue
        f1 = min(n, clock.resolve(tb['to'], items[0][0] + 1, n))
        labels = [[clock.resolve(at, items[0][0], n), txt] for at, txt in tb.get('labels', [])]
        hi = [[clock.resolve(at, items[0][0], n), int(idx)] for at, idx in tb.get('hi', [])]
        tabs_out.append({
            'f1': f1,
            'sq': int(tb.get('sq', 130)),
            'fs': int(tb.get('fs', 80)),
            'items': items,
            'labels': labels,
            'hi': hi,
        })

    # 顶栏阶段标签
    chips_out = [[clock.resolve(at, 0, n), txt] for at, txt in proj.get('chips', [[0, '开场']])]
    chips_out = sorted([c for c in chips_out if c[0] < n], key=lambda x: x[0]) or [[0, '开场']]

    # 音效与分段 Beats
    sfx_raw = [[clock.resolve(at, 0, n), kind] for at, kind in proj.get('sfx', [])]
    sfx_raw = [s for s in sfx_raw if 0 <= s[0] < n]

    cuts = sorted({0, n, *[x for r in sharp_ranges for x in r]})
    cuts = [c for c in cuts if c <= n]
    beats = []
    for p, q in zip(cuts, cuts[1:]):
        if q <= p:
            continue
        k = 'face' if any(a == p for a, _ in sharp_ranges) else 'page'
        beats.append({
            'kind': k,
            'layout': k,
            'from': p,
            'to': q,
            'sfx': sorted([s for s in sfx_raw if p <= s[0] < q]),
        })

    hold_ranges = []
    for pair in proj.get('hold', []):
        a = clock.resolve(pair[0], 0, n)
        b = min(n, clock.resolve(pair[1], a + 1, n))
        if b > a:
            hold_ranges.append([a, b])

    hold_frame = None
    if proj.get('hold_frame') is not None:
        hold_frame = min(n - 1, clock.resolve(proj['hold_frame'], 0, n))

    music_out = []
    for m in proj.get('music', []):
        mf = resolve_path(m['file'], bases)
        if not mf.is_file():
            raise SystemExit(f'找不到背景音乐文件：{mf}')
        st_f = clock.resolve(m.get('at', 0), 0, n)
        music_out.append({
            'start': round(st_f / FPS, 3),
            'file': str(mf),
            'src': float(m.get('src', 0.0)),
            'credit': m.get('credit', ''),
        })

    custom_out = None
    if isinstance(proj.get('custom'), dict):
        custom_out = dict(proj['custom'])
        if isinstance(custom_out.get('anchors'), dict):
            custom_out['anchors'] = {
                k: clock.resolve(v, 0, n) for k, v in custom_out['anchors'].items()
            }

    badge_raw = str(proj.get('badge') or '').strip()
    city_raw = str(proj.get('city') or '').strip()
    badge_text = badge_raw or (f'生财有术线下聚会 · {city_raw}' if city_raw else '')

    plan = {
        'fps': FPS,
        'width': W,
        'height': H,
        'duration_frames': n,
        'seriesTitle': proj.get('seriesTitle', '口播笔记'),
        'badge': badge_text,
        'defaultCap': proj.get('defaultCap', ''),
        'theme': proj.get('theme', {}),
        'custom': custom_out,
        'srcw': srcw,
        'crop': crop_track,
        'marks': marks,
        'beats': beats,
        'music': music_out,
        'hold': hold_ranges,
        'voice_gain': voice_gain,
        'files': {
            'frames': str((out / 'frames').resolve()),
            'assets': str((out / 'assets').resolve()),
            'fonts': str((ROOT / 'assets' / 'fonts').resolve()),
        },
        'bc': {
            'total': n,
            'cards': cards_out,
            'sharp': sharp_ranges,
            'holdFrame': hold_frame,
            'blocks': blocks_out,
            'checks': checks_out,
            'tabs': tabs_out,
            'chips': chips_out,
        },
    }

    (out / 'plan.json').write_text(json.dumps(plan, ensure_ascii=False) + '\n', encoding='utf-8')

    el_out = out.parent / f'{out.name}-el'
    el_out.mkdir(parents=True, exist_ok=True)
    el_plan = dict(plan, x_el=True)
    (el_out / 'plan.json').write_text(json.dumps(el_plan, ensure_ascii=False) + '\n', encoding='utf-8')

    print(f'✓ 预处理完成：{n} 帧（{n / FPS:.2f}s），人声增益 {voice_gain:+.2f} dB，已写入 {out / "plan.json"}')


if __name__ == '__main__':
    main()
