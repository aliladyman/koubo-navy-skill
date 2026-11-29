#!/usr/bin/env python3
"""自动化体检脚本：拦截黑帧、亮度尖峰、连续 4 秒以上静止死画面，以及元素越出安全区。"""

from __future__ import annotations

from pathlib import Path
import argparse
import json
import sys

from PIL import Image, ImageChops, ImageDraw, ImageStat

SAFE = (110, 250, 879, 1355)


def still_runs(
    pngs: list[Path],
    hold: list[list[int]] | None = None,
    fps: int = 30,
    min_sec: float = 4.0,
    frac: float = 0.004,
    thresh: int = 14,
) -> list[dict]:
    held: set[int] = set()
    for a, b in hold or []:
        held.update(range(int(a), int(b)))

    prev = None
    quiet: list[bool] = []
    for p in pngs:
        im = Image.open(p).convert('L').resize((270, 480))
        if prev is None:
            quiet.append(False)
        else:
            d = ImageChops.difference(im, prev).point(lambda v: 255 if v > thresh else 0)
            quiet.append((ImageStat.Stat(d).mean[0] / 255.0) < frac)
        prev = im

    runs: list[dict] = []
    start = None
    for f, q in enumerate(quiet + [False]):
        q_eff = q and (f not in held)
        if q_eff and start is None:
            start = f
        if not q_eff and start is not None:
            if f - start >= min_sec * fps:
                runs.append({'from': start, 'to': f, 'sec': round((f - start) / fps, 2)})
            start = None
    return runs


def main() -> int:
    ap = argparse.ArgumentParser(description='自动安全区与画面体检')
    ap.add_argument('--out', required=True, help='输出目录（例如 outputs/demo）')
    ap.add_argument('--still-sec', type=float, default=4.0, help='静止死画面判定阈值（秒）')
    ap.add_argument('--no-el', action='store_true', help='跳过元素体检渲染检查')
    args = ap.parse_args()

    out = Path(args.out).resolve()
    plan_path = out / 'plan.json'
    if not plan_path.is_file():
        raise SystemExit(f'找不到 {plan_path}')
    plan = json.loads(plan_path.read_text(encoding='utf-8'))
    expected = int(plan['duration_frames'])
    fps = int(plan.get('fps', 30))

    final_dir = out / 'render-latest' / 'final'
    pngs = sorted(final_dir.glob('element-*.png'))
    if not pngs:
        raise SystemExit(f'找不到渲染帧：{final_dir}')

    violations = 0
    frame_mismatch = len(pngs) != expected
    if frame_mismatch:
        violations += 1

    luma: list[float] = []
    for p in pngs:
        im = Image.open(p).convert('L')
        luma.append(float(ImageStat.Stat(im).mean[0]))

    spikes: list[dict] = []
    for f, v in enumerate(luma):
        if v < 8.0:
            spikes.append({'frame': f, 'kind': '黑帧', 'luma': round(v, 1)})
        elif 0 < f < len(luma) - 1 and abs(v - luma[f - 1]) > 40 and abs(v - luma[f + 1]) > 40:
            spikes.append({'frame': f, 'kind': '亮度尖峰', 'luma': round(v, 1)})
    violations += len(spikes)

    stills = still_runs(pngs, plan.get('hold', []), fps, args.still_sec)
    violations += len(stills)

    elements_report: dict | str
    if args.no_el:
        elements_report = '已按 --no-el 跳过'
    else:
        el_dir = out.parent / f'{out.name}-el' / 'render-latest' / 'final'
        el_pngs = sorted(el_dir.glob('element-*.png'))
        if len(el_pngs) != expected:
            elements_report = f'缺少完整 -el 元素体检帧（实际 {len(el_pngs)}，应为 {expected}）'
            violations += 1
        else:
            w, h = Image.open(el_pngs[0]).size
            outside = Image.new('L', (w, h), 255)
            ImageDraw.Draw(outside).rectangle(SAFE, fill=0)
            bad: list[dict] = []
            for f, p in enumerate(el_pngs):
                g = Image.open(p).convert('L').point(lambda v: 255 if v > 12 else 0)
                box = ImageChops.multiply(g, outside).getbbox()
                if box:
                    bad.append({'frame': f, 'bbox': list(box)})
            elements_report = {
                'frames': len(el_pngs),
                'out_of_safe': len(bad),
                'first': bad[:10],
            }
            violations += len(bad)

    report = {
        'frames': len(pngs),
        'expected_frames': expected,
        'frame_mismatch': frame_mismatch,
        'violations': violations,
        'black_or_spike': spikes[:10],
        'still': stills,
        'elements': elements_report,
    }
    (out / 'verify.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if violations > 0:
        print(f'✗ 体检未通过，共发现 {violations} 处问题', file=sys.stderr)
        return 1
    print('✓ 体检全部通过（0 违规）')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
