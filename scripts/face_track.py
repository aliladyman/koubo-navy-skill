#!/usr/bin/env python3
"""跟脸取景：横屏粗剪裁竖屏时让裁切窗跟着说话的人走，并给橙圈人像、现场卡片自动定取景。

做法借鉴 AutoClip（https://github.com/zhouxiaoka/autoclip ，MIT）的 framing：
- 用 OpenCV 的 YuNet 模型找脸（assets/models，MIT）；
- 每 0.5 秒取一对相隔 0.25 秒的帧，比较嘴部像素变化，判断谁在说话；
- 裁切窗带迟滞：新位置连续 3 次（1.5 秒）落在同一处、且离当前位置超过窗宽的 18% 才移动，移动后至少稳 2 秒；多人轮流、2.5 秒都定不下来时退到人群中间；
- 遇到镜头硬切直接跳过去，同一镜头内用 0.8 秒平滑移过去，避免画面来回晃。

OpenCV 是可选依赖（pip install -r requirements-face.txt）。没装或找不到脸时返回 None，
调用方退回固定居中裁切，原有流程不受影响。
"""

from __future__ import annotations

from pathlib import Path
import os
import re
import statistics
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / 'assets' / 'models' / 'face_detection_yunet_2023mar.onnx'

SAMPLE_W = 480        # 检测用的缩略帧宽度
STEP = 0.5            # 每隔多少秒取一对帧
PAIR = 0.25           # 一对帧之间相隔多少秒（看嘴动）
SCORE = 0.6           # 人脸置信度下限
MIN_FACE = 0.035      # 脸宽占画面宽度的下限，再小就不跟
MOTION = 4.0          # 嘴部区域平均灰度差超过这个值算「在说话」
MIN_HOLD = 3          # 新位置要连续出现几次（每次 0.5 秒）才移动
COOLDOWN = 2.0        # 同一镜头里移动后至少稳住几秒
GROUP_AFTER = 5       # 候选位置连续这么多次（2.5 秒）定不下来，就退到人群中间
JUMP_FRAC = 0.18      # 移动门槛：窗宽的多少比例
EASE_SEC = 0.8        # 同镜头内平滑移动用时
CUT_SCENE = 0.3       # ffmpeg 场景变化分数，超过算硬切


def load():
    """返回 ((cv2, np), '') 或 (None, 原因)。"""
    os.environ.setdefault('OPENCV_LOG_LEVEL', 'ERROR')
    try:
        import cv2  # noqa: F401
        import numpy as np  # noqa: F401
    except Exception:
        return None, '未安装 OpenCV，可运行 pip install -r requirements-face.txt'
    if not hasattr(cv2, 'FaceDetectorYN'):
        return None, f'当前 OpenCV {cv2.__version__} 不带人脸检测器（需要 4.8 以上）'
    if not MODEL.is_file():
        return None, f'缺少人脸模型文件 {MODEL}'
    try:
        cv2.setLogLevel(2)
    except Exception:
        pass
    return (cv2, np), ''


def _detector(cv2, np, w: int, h: int):
    try:
        return cv2.FaceDetectorYN.create(str(MODEL), '', (w, h), score_threshold=SCORE,
                                         nms_threshold=0.3, top_k=50)
    except Exception:
        # Windows 上路径含中文时按路径加载会失败，改用内存里的模型
        buf = np.frombuffer(MODEL.read_bytes(), np.uint8)
        return cv2.FaceDetectorYN.create('onnx', buf, np.zeros(0, np.uint8), (w, h),
                                         score_threshold=SCORE, nms_threshold=0.3, top_k=50)


def _frontal(r: list[float]) -> bool:
    """脸是否大致朝着镜头：鼻子在两眼之间、眼→鼻→嘴上下顺序正常。侧脸和后脑勺不当跟踪对象。"""
    w = r[2]
    rex, rey, lex, ley, nx, ny = r[4], r[5], r[6], r[7], r[8], r[9]
    lo, hi = min(rex, lex), max(rex, lex)
    if hi - lo < 0.18 * w:
        return False
    if nx < lo - 0.09 * w or nx > hi + 0.09 * w:
        return False
    eye_y = (rey + ley) / 2
    mouth_y = (r[11] + r[13]) / 2
    return eye_y < ny < mouth_y


def _faces(det, img, fw: int, frontal_only: bool = True) -> list[list[float]]:
    _, found = det.detect(img)
    if found is None:
        return []
    out = []
    for r in found:
        r = [float(v) for v in r]
        if r[14] >= SCORE and r[2] >= MIN_FACE * fw and (not frontal_only or _frontal(r)):
            out.append(r)
    return out


def _mouth_motion(np, a_gray, b_gray, f) -> float:
    x, y, w, h = f[0], f[1], f[2], f[3]
    mx0, mx1 = min(f[10], f[12]) - 0.15 * w, max(f[10], f[12]) + 0.15 * w
    my0, my1 = min(f[11], f[13]) - 0.12 * h, max(f[11], f[13]) + 0.12 * h
    hh, ww = a_gray.shape[:2]
    x0, x1 = max(0, int(mx0)), min(ww, int(mx1) + 1)
    y0, y1 = max(0, int(my0)), min(hh, int(my1) + 1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return 0.0
    a = a_gray[y0:y1, x0:x1].astype(np.int16)
    b = b_gray[y0:y1, x0:x1].astype(np.int16)
    return float(np.abs(a - b).mean())


def _stream_frames(np, video: Path, t0: float, dur: float, fps: float, sw: int, sh: int):
    """按 fps 从 t0 起取 dur 秒的缩略帧（BGR），逐帧产出，不把整段读进内存。"""
    w = min(SAMPLE_W, sw - sw % 2)
    h = max(2, int(round(sh * w / sw / 2)) * 2)
    cmd = ['ffmpeg', '-v', 'error', '-ss', f'{t0:.3f}', '-i', str(video), '-t', f'{dur:.3f}',
           '-vf', f'fps={fps},scale={w}:{h}', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-']
    size = w * h * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield w, h, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    finally:
        proc.stdout.close()
        proc.wait()


def hard_cuts(video: Path, dur: float) -> list[float]:
    """镜头硬切的时间点（秒）。"""
    p = subprocess.run(['ffmpeg', '-hide_banner', '-t', f'{dur:.3f}', '-i', str(video),
                        '-vf', f"scale=160:-2,select='gt(scene,{CUT_SCENE})',showinfo",
                        '-an', '-f', 'null', '-'], capture_output=True, text=True)
    return [float(m) for m in re.findall(r'pts_time:([\d.]+)', p.stderr)]


def sample_faces(libs, video: Path, dur: float, sw: int, sh: int) -> list[dict]:
    """每 STEP 秒一条：画面里的脸（按原片比例 0–1 记）和各自嘴动程度。"""
    cv2, np = libs
    rows: list[dict] = []
    det = None
    prev = None
    idx = 0
    for w, h, img in _stream_frames(np, video, 0.0, dur, 1.0 / PAIR, sw, sh):
        if det is None:
            det = _detector(cv2, np, w, h)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if idx % 2 == 1 and prev is not None:
            pimg, pgray = prev
            faces = []
            for f in _faces(det, pimg, w):
                faces.append({
                    'cx': (f[0] + f[2] / 2) / w, 'cy': (f[1] + f[3] / 2) / h,
                    'w': f[2] / w, 'h': f[3] / h,
                    'motion': _mouth_motion(np, pgray, gray, f),
                })
            rows.append({'t': (idx - 1) * PAIR, 'faces': faces})
        prev = (img, gray)
        idx += 1
    return rows


def _pick(faces: list[dict], prev_cx: float | None) -> dict | None:
    if not faces:
        return None
    talking = [f for f in faces if f['motion'] >= MOTION]
    if len(talking) == 1:
        return talking[0]
    pool = talking or faces
    if prev_cx is not None:
        near = min(pool, key=lambda f: abs(f['cx'] - prev_cx))
        if abs(near['cx'] - prev_cx) < 0.08:
            return near
    return max(pool, key=lambda f: f['w'])


def build_keys(rows: list[dict], frac: float, cuts: list[float], fallback: float) -> tuple[list[dict], list[dict]]:
    """把逐次取样变成裁切窗的关键位置：[{t, cx, ease}]；同时返回每次选中的脸。"""
    picks = []
    prev_cx = None
    for r in rows:
        f = _pick(r['faces'], prev_cx)
        if f is not None:
            prev_cx = f['cx']
        picks.append({'t': r['t'], 'face': f})
    # 开头取前几次（最多 4 次）的中位位置，不让第一帧的偶然检测定死起点
    early = [p['face']['cx'] for p in picks if p['face']][:4]
    cur = statistics.median(early) if early else fallback
    keys = [{'t': 0.0, 'cx': cur, 'ease': 0.0}]
    min_jump = max(0.02, frac * JUMP_FRAC)
    pend: list[tuple[float, float]] = []
    last_t = 0.0          # 最后一次确认「还在原位」的取样时间
    last_move = -1e9
    for p in picks:
        f = p['face']
        if f is None or abs(f['cx'] - cur) < min_jump:
            pend = []
            last_t = p['t']
            continue
        pend.append((p['t'], f['cx']))
        if len(pend) < MIN_HOLD:
            continue
        win = pend[-MIN_HOLD:]
        vals = [c for _, c in win]
        ts = win[0][0]
        cut = next((c for c in cuts if last_t < c <= p['t']), None)
        settled = max(vals) - min(vals) <= min_jump
        group = False
        if cut is None and not settled and len(pend) >= GROUP_AFTER and ts - last_move >= COOLDOWN:
            # 多人轮流、2.5 秒都定不下来：退到这段时间里人群的中间位置
            vals = [c for _, c in pend]
            ts = pend[0][0]
            group = abs(statistics.median(vals) - cur) >= min_jump
        if cut is None and not group and (not settled or ts - last_move < COOLDOWN):
            continue  # 候选位置自己还在跳，或刚移动过不久：先不动
        new = statistics.median(vals)
        if cut is not None:
            keys.append({'t': cut, 'cx': new, 'ease': 0.0})
            last_move = cut
        else:
            keys.append({'t': ts, 'cx': new, 'ease': EASE_SEC})
            last_move = ts
        cur = new
        pend = []
        last_t = p['t']
    return keys, picks


def crop_x_at(keys: list[dict], t: float) -> float:
    """t 秒时裁切窗中心（原片宽度比例）。"""
    cx = keys[0]['cx']
    for i in range(1, len(keys)):
        k = keys[i]
        if t < k['t']:
            break
        if k['ease'] > 0 and t < k['t'] + k['ease']:
            return cx + (k['cx'] - cx) * (t - k['t']) / k['ease']
        cx = k['cx']
    return cx


def x_expr(keys: list[dict], sw: int, crop_w: int, fps: int) -> str:
    """生成 ffmpeg crop 的 x 表达式（按帧号 n 取值）。"""
    def px(cx: float) -> int:
        return int(max(0, min(sw - crop_w, round(cx * sw - crop_w / 2))))
    xs = [px(k['cx']) for k in keys]
    ns = [int(round(k['t'] * fps)) for k in keys]
    es = [max(0, int(round(k['ease'] * fps))) for k in keys]
    expr = str(xs[-1])
    for i in range(len(keys) - 1, 0, -1):
        hold = expr
        if es[i] > 0:
            ramp = f'{xs[i - 1]}+({xs[i] - xs[i - 1]})*(n-{ns[i]})/{es[i]}'
            hold = f'if(lt(n,{ns[i] + es[i]}),{ramp},{expr})'
        expr = f'if(lt(n,{ns[i]}),{xs[i - 1]},{hold})'
    return expr


FOCUS_EASE = 0.5      # 进出「演示重点」段时平滑移动用时


def in_focus(t: float, focus: list[dict]) -> bool:
    return any(f['t0'] <= t < f['t1'] for f in focus)


def apply_focus(keys: list[dict], focus: list[dict]) -> list[dict]:
    """在指定时间段把裁切窗固定到演示重点（比如举起来的手机），段外仍按原来的位置走。

    focus: [{'t0': 秒, 't1': 秒, 'cx': 原片宽度比例}]，按开始时间排序、互不重叠。
    """
    if not focus:
        return keys
    base = keys
    out = [k for k in keys if not in_focus(k['t'], focus)]
    for f in focus:
        out.append({'t': f['t0'], 'cx': f['cx'], 'ease': FOCUS_EASE})
        out.append({'t': f['t1'], 'cx': crop_x_at(base, f['t1']), 'ease': FOCUS_EASE})
    out.sort(key=lambda k: k['t'])
    if out[0]['t'] > 0:
        out.insert(0, {'t': 0.0, 'cx': crop_x_at(base, 0.0), 'ease': 0.0})
    out[0] = {'t': 0.0, 'cx': out[0]['cx'], 'ease': 0.0}
    return out


def static_plan(sw: int, sh: int, out_w: int, out_h: int, cx: float, focus: list[dict]) -> dict:
    """不跟脸（或没装 OpenCV）时：固定位置＋演示重点段。不需要 OpenCV。"""
    crop_w = min(sw, round(sh * out_w / out_h))
    keys = apply_focus([{'t': 0.0, 'cx': cx, 'ease': 0.0}], focus)
    return {'crop_w': crop_w, 'keys': keys, 'expr': x_expr(keys, sw, crop_w, 30), 'face_crop': None}


def track_cut(cut: Path, dur: float, sw: int, sh: int, out_w: int, out_h: int,
              fallback: float = 0.5, focus: list[dict] | None = None) -> tuple[dict | None, str]:
    """横屏粗剪 → 跟脸裁切方案（演示重点段按 focus 固定）。返回 (方案, '') 或 (None, 原因)。"""
    focus = focus or []
    libs, why = load()
    if libs is None:
        return None, why
    crop_w = min(sw, round(sh * out_w / out_h))
    frac = crop_w / sw
    rows = sample_faces(libs, cut, dur, sw, sh)
    if not any(r['faces'] for r in rows):
        return None, '整段没有找到清晰的人脸'
    cuts = hard_cuts(cut, dur)
    keys, picks = build_keys(rows, frac, cuts, fallback)
    keys = apply_focus(keys, focus)
    seen = sum(1 for p in picks if p['face'])
    # 橙圈人像取景：选中的脸在竖屏里的中位位置（演示重点段不算）
    fx, fy, fw = [], [], []
    for p in picks:
        f = p['face']
        if not f or in_focus(p['t'], focus):
            continue
        x0 = max(0.0, min(sw - crop_w, crop_x_at(keys, p['t']) * sw - crop_w / 2))
        x_out = (f['cx'] * sw - x0) / crop_w * out_w
        if not 0.1 * out_w <= x_out <= 0.9 * out_w:
            continue  # 只统计落在裁切窗里的脸，窗外的人不算
        fx.append(x_out)
        fy.append(f['cy'] * out_h)
        fw.append(f['w'] * sw / crop_w * out_w)
    face_crop = None
    if fx:
        face_crop = circle_box(statistics.median(fx), statistics.median(fy), statistics.median(fw), out_w, out_h)
    return {
        'crop_w': crop_w,
        'keys': [{'t': round(k['t'], 2), 'cx': round(k['cx'], 4), 'ease': k['ease']} for k in keys],
        'expr': x_expr(keys, sw, crop_w, 30),
        'face_crop': face_crop,
        # 每次取样：[秒, 选中的脸中心（原片宽度比例，没有为 null）, 朝镜头的脸数]
        'picks': [[p['t'], round(p['face']['cx'], 3) if p['face'] else None, len(r['faces'])]
                  for p, r in zip(picks, rows)],
        'samples': len(rows),
        'with_face': seen,
        'cuts': len(cuts),
    }, ''


def circle_box(cx: float, cy: float, fw: float, out_w: int, out_h: int) -> list[int]:
    """右下橙圈人像的正方形取景：以脸为中心略往下，边长约脸宽 2.8 倍。"""
    s = int(max(520, min(1000, round(fw * 2.8))))
    s = min(s, out_w, out_h)
    x = int(max(0, min(out_w - s, round(cx - s / 2))))
    y = int(max(0, min(out_h - s, round(cy + fw * 0.25 - s / 2))))
    return [x, y, s]


def face_crop_vertical(cut: Path, dur: float, sw: int, sh: int, out_w: int, out_h: int) -> tuple[list[int] | None, str]:
    """竖屏粗剪 → 只算橙圈人像取景。"""
    libs, why = load()
    if libs is None:
        return None, why
    rows = sample_faces(libs, cut, min(dur, 60.0), sw, sh)
    picks = []
    prev = None
    for r in rows:
        f = _pick(r['faces'], prev)
        if f:
            prev = f['cx']
            picks.append(f)
    if not picks:
        return None, '没有找到清晰的人脸'
    return circle_box(statistics.median(f['cx'] for f in picks) * out_w,
                      statistics.median(f['cy'] for f in picks) * out_h,
                      statistics.median(f['w'] for f in picks) * out_w, out_w, out_h), ''


def auto_card_view(src: Path, is_img: bool, pil_im, t0: float, span: float, sw: int, sh: int,
                   ar: float) -> tuple[list[int] | None, str]:
    """现场卡片：把画面里所有人脸框进去，按卡片比例算取景 [x, y, w]。"""
    libs, why = load()
    if libs is None:
        return None, why
    cv2, np = libs
    boxes = []
    if is_img:
        w = min(SAMPLE_W, sw)
        h = max(2, round(sh * w / sw))
        img = cv2.cvtColor(np.asarray(pil_im.resize((w, h))), cv2.COLOR_RGB2BGR)
        det = _detector(cv2, np, w, h)
        boxes = [(f[0] / w, f[1] / h, f[2] / w, f[3] / h) for f in _faces(det, img, w, False)]
    else:
        det = None
        fps = max(0.5, 6.0 / max(0.5, span))
        for w, h, img in _stream_frames(np, src, t0, max(0.5, span), fps, sw, sh):
            if det is None:
                det = _detector(cv2, np, w, h)
            boxes += [(f[0] / w, f[1] / h, f[2] / w, f[3] / h) for f in _faces(det, img, w, False)]
    if not boxes:
        return None, '卡片画面里没有找到清晰的人脸'
    ux0 = min(b[0] for b in boxes) * sw
    uy0 = min(b[1] for b in boxes) * sh
    ux1 = max(b[0] + b[2] for b in boxes) * sw
    uy1 = max(b[1] + b[3] for b in boxes) * sh
    maxw = min(float(sw), sh * ar)
    vw = max(0.55 * maxw, min(maxw, (ux1 - ux0) * 1.9))
    vh = vw / ar
    cx = (ux0 + ux1) / 2
    cy = (uy0 + uy1) / 2 + 0.12 * vh
    x = max(0.0, min(sw - vw, cx - vw / 2))
    y = max(0.0, min(sh - vh, cy - vh / 2))
    return [int(x), int(y), int(vw)], ''


def track_sheet(cut: Path, dur: float, sw: int, sh: int, crop_w: int, keys: list[dict],
                focus: list[dict], out_path: Path) -> Path:
    """取景总览图：每秒一格原片，橙框是裁切窗，蓝框是标了演示重点的时段。给分镜表审核用，只需要 Pillow。"""
    from PIL import Image, ImageDraw, ImageFont
    step = 1.0 if dur <= 60 else dur / 60.0
    tw = 256
    th = max(2, int(round(sh * tw / sw / 2)) * 2)
    p = subprocess.run(['ffmpeg', '-v', 'error', '-t', f'{dur:.3f}', '-i', str(cut),
                        '-vf', f'fps={1.0 / step:.5f},scale={tw}:{th}', '-f', 'rawvideo',
                        '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True)
    size = tw * th * 3
    n = len(p.stdout) // size
    try:
        font = ImageFont.truetype(str(ROOT / 'assets' / 'fonts' / 'NotoSansCJKsc-Bold.otf'), 16)
    except Exception:
        font = ImageFont.load_default()
    cols = 6
    rows_n = max(1, (n + cols - 1) // cols)
    gap = 6
    sheet = Image.new('RGB', (cols * (tw + gap) + gap, rows_n * (th + gap) + gap), (24, 24, 24))
    for i in range(n):
        t = i * step
        im = Image.frombuffer('RGB', (tw, th), p.stdout[i * size:(i + 1) * size], 'raw', 'RGB', 0, 1).copy()
        d = ImageDraw.Draw(im)
        cx = crop_x_at(keys, t)
        x0 = max(0.0, min(sw - crop_w, cx * sw - crop_w / 2)) * tw / sw
        bw = crop_w * tw / sw
        hot = in_focus(t, focus)
        color = (70, 160, 255) if hot else (255, 122, 60)
        d.rectangle([x0, 1, x0 + bw, th - 2], outline=color, width=3)
        label = f'{t:.0f}s' + (' 演示重点' if hot else '')
        d.rectangle([3, 3, 3 + 9 * len(label) + 12, 24], fill=(0, 0, 0))
        d.text((8, 4), label, font=font, fill=(255, 255, 0))
        sheet.paste(im, (gap + (i % cols) * (tw + gap), gap + (i // cols) * (th + gap)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, quality=85)
    return out_path
