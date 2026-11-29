#!/usr/bin/env python3
"""中英双语 / 中文单语字幕脚本：支持剪口播 cut_words.json、剪映 .srt 与手动 subs_lines。"""

from __future__ import annotations

from pathlib import Path
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / 'assets' / 'fonts'

if sys.platform == 'darwin':
    for p in ('/opt/homebrew/bin', '/usr/local/bin'):
        if Path(p).is_dir() and p not in os.environ.get('PATH', '').split(os.pathsep):
            os.environ['PATH'] = p + os.pathsep + os.environ.get('PATH', '')

MAXW = 9.0
PUNCT = '，。？、！：；,.?!:;“”"\'（）()'
YEL = '&H0000D4FF&'  # #FFD400 in ASS BGR
END_CH = set('了的呢吧啊吗呀着过么')
START_CH = set('也就还都再但把让给在从跟和而所然如因只先又才是')
NUM = set('一二三四五六七八九十两这那每几半整某上下前后同另')
MEAS = set('步个条张次种家层块点份件位轮遍套间年月天秒行列群批分元倍折成期版帧集岁周时号档%')
COMPOUND_2 = {
    '比如', '但是', '所以', '因为', '如果', '其实', '而且', '或者', '已经', '可以',
    '需要', '直接', '自己', '我们', '大家', '这个', '那个', '怎么', '什么', '没有',
    '一下', '起来', '出来', '进去', '就是', '还是', '不是', '不会', '不能', '不要',
    '时候', '地方', '问题', '结果', '设置', '视频', '画面', '工作', '朋友', '模型',
    '工具', '文件', '代码', '复盘', '分享', '聚会', '现场', '小样', '全片', '安全',
}


def width(s: str) -> float:
    return sum(0.55 if ord(ch) < 128 and ch != ' ' else (0.3 if ch == ' ' else 1.0) for ch in s)


def is_ascii(s: str) -> bool:
    return bool(s) and all(ord(ch) < 128 for ch in s)


def _is_num_end(tok_str: str) -> bool:
    return bool(tok_str) and (tok_str[-1] in NUM or tok_str[-1].isdigit())


def resolve_path(raw_p: str, bases: list[Path]) -> Path:
    p = Path(raw_p).expanduser()
    if p.is_absolute():
        return p
    for b in bases:
        cand = (b / p).resolve()
        if cand.exists():
            return cand
    return (bases[0] / p).resolve()


def parse_srt_time(s: str) -> float:
    s = s.strip().replace(',', '.')
    hh, mm, ss = s.split(':')
    return int(hh) * 3600 + int(mm) * 60 + float(ss)


def load_words_data(words_path: Path | None, out_dir: Path) -> tuple[list[dict], list[dict] | None]:
    cached = out_dir / 'work' / 'words.json'
    if cached.is_file():
        d = json.loads(cached.read_text(encoding='utf-8'))
        return d.get('words') or [], d.get('cues')
    if not words_path or not words_path.exists():
        return [], None
    if words_path.suffix.lower() == '.srt':
        raw = words_path.read_text(encoding='utf-8-sig')
        blocks = re.split(r'\r?\n\s*\r?\n', raw.strip())
        words: list[dict] = []
        cues: list[dict] = []
        for idx, blk in enumerate(blocks):
            lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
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
            body = re.sub(r'<[^>]+>', '', ' '.join(lines[t_idx + 1 :])).strip()
            if not body:
                continue
            cues.append({'start': round(t0, 3), 'end': round(t1, 3), 'text': body, 'seg': idx})
            tokens = re.findall(r'[A-Za-z0-9_.-]+|[^\s]', body)
            if not tokens:
                continue
            weights = [max(1.0, len(tok) * 0.65) if tok.isascii() else 1.0 for tok in tokens]
            tw = sum(weights)
            cur = t0
            for tok, wt in zip(tokens, weights):
                dt = (t1 - t0) * (wt / tw)
                words.append({'text': tok, 'start': round(cur, 4), 'end': round(cur + dt, 4), 'seg': idx})
                cur += dt
        return words, cues
    d = json.loads(words_path.read_text(encoding='utf-8'))
    return d.get('words') or [], d.get('cues')


def apply_rep(text: str, extra: dict | None) -> str:
    s = text
    for k, v in sorted((extra or {}).items(), key=lambda kv: -len(kv[0])):
        if k:
            s = s.replace(k, v)
    return s.strip(PUNCT + ' ')


def split_tokens(toks: list[dict]) -> list[list[dict]]:
    if width(''.join(t['t'] for t in toks)) <= MAXW or len(toks) < 2:
        return [toks]
    best = None
    tot = width(''.join(t['t'] for t in toks))
    acc = 0.0
    for i in range(1, len(toks)):
        acc += width(toks[i - 1]['t'])
        if is_ascii(toks[i - 1]['t'][-1:]) and is_ascii(toks[i]['t'][:1]):
            continue
        gap = toks[i]['a'] - toks[i - 1]['b']
        score = gap - 0.02 * abs(acc - (tot - acc)) - (1.0 if min(acc, tot - acc) < 2.0 else 0.0)
        if toks[i - 1]['t'][-1:] in END_CH:
            score += 0.25
        if toks[i]['t'][:1] in START_CH:
            score += 0.25
        if (toks[i - 1]['t'][-1:] + toks[i]['t'][:1]) in COMPOUND_2:
            score -= 0.8
        if _is_num_end(toks[i - 1]['t']) and toks[i]['t'][:1] in MEAS:
            score -= 3.2
        if best is None or score > best[0]:
            best = (score, i)
    if best is None:
        return [toks]
    return split_tokens(toks[: best[1]]) + split_tokens(toks[best[1] :])


def build_cues(words: list[dict], proj: dict) -> list[dict]:
    subs_fix = proj.get('subs_fix') or {}
    if proj.get('subs_lines'):
        toks = [{'t': str(w['text']), 'a': float(w['start']), 'b': float(w['end'])} for w in words if w.get('text')]
        stream = ''
        own: list[int] = []
        for i, t in enumerate(toks):
            stream += t['t']
            own.extend([i] * len(t['t']))
        out = []
        pos = 0
        for row in proj['subs_lines']:
            row = row if isinstance(row, list) else [row]
            show = str(row[0])
            key = str(row[1]) if len(row) > 1 and row[1] else show
            en = str(row[2]) if len(row) > 2 and row[2] else ''
            key_clean = re.sub(f'[{re.escape(PUNCT)}\\s]', '', key)
            k = stream.find(key_clean, pos)
            if k < 0:
                raise SystemExit(f'subs_lines 匹配失败：「{show}」（在上一条之后找不到原文「{key_clean}」）')
            out.append({
                'a': toks[own[k]]['a'],
                'b': toks[own[k + len(key_clean) - 1]]['b'],
                'text': apply_rep(show, subs_fix),
                'raw': key_clean,
                'en': en.strip(),
            })
            pos = k + len(key_clean)
        return out

    toks = [
        {'t': str(w['text']), 'a': float(w['start']), 'b': float(w['end']), 'seg': w.get('seg')}
        for w in words
        if str(w.get('text', '')).strip()
    ]
    phrases: list[list[dict]] = []
    cur: list[dict] = []
    for t in toks:
        if cur and (t['seg'] != cur[-1]['seg'] or t['a'] - cur[-1]['b'] >= 0.3):
            phrases.append(cur)
            cur = []
        cur.append(t)
    if cur:
        phrases.append(cur)

    lines: list[list[dict]] = []
    for p in phrases:
        lines.extend(split_tokens(p))

    merged: list[list[dict]] = []
    for ln in lines:
        if (
            merged
            and width(''.join(t['t'] for t in merged[-1])) <= 3.0
            and ln[0]['a'] - merged[-1][-1]['b'] < 0.35
            and width(''.join(t['t'] for t in merged[-1] + ln)) <= MAXW
        ):
            merged[-1] = merged[-1] + ln
        else:
            merged.append(ln)

    for i in range(1, len(merged)):
        a, b = merged[i - 1], merged[i]
        if len(a) > 1 and _is_num_end(a[-1]['t']) and width(a[-1]['t']) <= 2.2 and b[0]['t'][:1] in MEAS:
            if b[0]['a'] - a[-1]['b'] < 0.45 and width(''.join(t['t'] for t in b)) + width(a[-1]['t']) <= MAXW + 0.6:
                b.insert(0, a.pop())

    result = []
    for ln in merged:
        raw_t = ''.join(t['t'] for t in ln)
        shown = apply_rep(raw_t, subs_fix)
        if shown:
            result.append({
                'a': ln[0]['a'],
                'b': ln[-1]['b'],
                'text': shown,
                'raw': raw_t,
                'en': '',
            })
    return result


def compute_ends(cues: list[dict], dur: float | None) -> list[float]:
    ends = []
    for i, c in enumerate(cues):
        nxt = cues[i + 1]['a'] if i + 1 < len(cues) else c['b'] + 1.5
        e = nxt if (nxt - c['b']) < 0.45 else c['b'] + 0.2
        if dur is not None:
            e = min(dur, e)
        ends.append(max(c['a'] + 0.08, e))
    return ends


def ts(t: float, kind: str) -> str:
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    if kind == 'ass':
        return f'{h}:{m:02d}:{s:05.2f}'
    ms = int(round((s - int(s)) * 1000))
    if ms >= 1000:
        s += 1
        ms -= 1000
    return f'{h:02d}:{m:02d}:{int(s):02d},{ms:03d}'


HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: CN,Noto Sans CJK SC,102,&H00FFFFFF,&H00FFFFFF,&H00161414,&H78000000,-1,0,0,0,100,100,1,0,1,4.5,2.5,2,40,40,0,1
Style: EN,Helvetica,46,&H00FFFFFF,&H00FFFFFF,&H00161414,&H78000000,-1,0,0,0,100,100,0,0,1,2.5,1.5,8,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def hl(text: str, keys: list[str] | None) -> str:
    for k in sorted(keys or [], key=len, reverse=True):
        if k and k in text:
            return text.replace(k, '{\\c' + YEL + '}' + k + '{\\c&H00FFFFFF&}', 1)
    return text


def build_ass(cues: list[dict], dur: float, keys: list[str] | None, bi: bool) -> str:
    ev = []
    for c, e in zip(cues, compute_ends(cues, dur)):
        ev.append(f'Dialogue: 0,{ts(c["a"], "ass")},{ts(e, "ass")},CN,,0,0,0,,{{\\pos(495,1447)}}{hl(c["text"], keys)}')
        if bi and c['en']:
            ev.append(f'Dialogue: 0,{ts(c["a"], "ass")},{ts(e, "ass")},EN,,0,0,0,,{{\\pos(495,1453)}}{c["en"]}')
    return HEAD + '\n'.join(ev) + '\n'


def build_srt(cues: list[dict], dur: float, pick) -> str:
    return '\n'.join(
        f'{i + 1}\n{ts(c["a"], "srt")} --> {ts(e, "srt")}\n{pick(c)}\n'
        for i, (c, e) in enumerate(zip(cues, compute_ends(cues, dur)))
    )


def ff_escape(p: Path) -> str:
    s = str(p.resolve()).replace('\\', '/').replace(':', '\\:').replace("'", "\\'")
    return f"'{s}'"


def main() -> int:
    ap = argparse.ArgumentParser(description='烧录竖屏安全区外双语/单语字幕并导出 SRT')
    ap.add_argument('--project', required=True, help='project.json 路径')
    ap.add_argument('--src', help='无字幕成片 mp4')
    ap.add_argument('--out', help='烧录字幕后的 mp4 输出路径')
    ap.add_argument('--name', help='字幕文件名前缀')
    ap.add_argument('--out-dir', help='工作/字幕输出目录')
    ap.add_argument('--draft', action='store_true', help='打印待补英文的 subs_lines JSON 模板')
    ap.add_argument('--list', action='store_true', help='列出字幕条与超宽检查')
    ap.add_argument('--cn-only', action='store_true', help='只烧录中文字幕')
    ap.add_argument('--measure', help='实测每条字幕像素宽高，写入指定 json')
    args = ap.parse_args()

    proj_path = Path(args.project).resolve()
    proj = json.loads(proj_path.read_text(encoding='utf-8'))
    bases = [proj_path.parent]
    if proj.get('folder'):
        f_dir = Path(str(proj['folder'])).expanduser()
        if not f_dir.is_absolute():
            f_dir = (proj_path.parent / f_dir).resolve()
        bases.insert(0, f_dir)
    bases.append(ROOT)

    out_dir = Path(args.out_dir).resolve() if args.out_dir else (
        Path(args.out).resolve().parent if args.out else (
            Path(args.src).resolve().parent if args.src else proj_path.parent
        )
    )
    words_raw = proj.get('words')
    words_path = resolve_path(words_raw, bases) if words_raw else None
    words, _ = load_words_data(words_path, out_dir)

    if not words and not proj.get('subs_lines'):
        print('（未配置 words 字幕/转录且无 subs_lines，已跳过字幕烧录）')
        return 0

    cues = build_cues(words, proj)
    dur = None
    if args.src:
        dur = float(subprocess.check_output([
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
            '-of', 'csv=p=0', str(args.src),
        ], text=True))
        cues = [x for x in cues if x['a'] < dur]

    if args.draft:
        print('"subs_lines": [')
        print(',\n'.join('  ' + json.dumps([x['text'], x['raw'], x['en']], ensure_ascii=False) for x in cues))
        print(']')
        return 0

    if args.list:
        for i, x in enumerate(cues):
            warn = ''
            if width(x['text']) > MAXW:
                warn += '  [超9字宽]'
            if i + 1 < len(cues) and x['text'] and cues[i + 1]['text'] and x['text'][-1:] in NUM and cues[i + 1]['text'][:1] in MEAS:
                warn += '  [劈开数量词]'
            print(f"{x['a']:6.2f}–{x['b']:6.2f}  {x['text']}{warn}")
        print(f'共 {len(cues)} 条')
        return 0

    if not args.src or not args.name or dur is None:
        raise SystemExit('烧录或测宽需要同时提供 --src 与 --name')

    bi = not args.cn_only
    if bi and any(not x['en'] for x in cues):
        print('提示：存在未填英文的字幕行，本次自动按纯中文样式烧录（补英文可用 --draft）')
        bi = False

    sub_dir = out_dir / 'subs'
    sub_dir.mkdir(parents=True, exist_ok=True)
    ass_path = sub_dir / f'{args.name}-{"bilingual" if bi else "cn"}.ass'
    ass_path.write_text(build_ass(cues, dur, proj.get('subs_hl'), bi), encoding='utf-8')
    (sub_dir / f'{args.name}-cn.srt').write_text(build_srt(cues, dur, lambda x: x['text']), encoding='utf-8')
    if bi:
        (sub_dir / f'{args.name}-en.srt').write_text(build_srt(cues, dur, lambda x: x['en']), encoding='utf-8')
        (sub_dir / f'{args.name}-bilingual.srt').write_text(
            build_srt(cues, dur, lambda x: x['text'] + '\n' + x['en']), encoding='utf-8'
        )

    vf = f'ass={ff_escape(ass_path)}:fontsdir={ff_escape(FONTS)}'

    if args.measure:
        tmp = Path(tempfile.mkdtemp())
        res = []
        for i, (x, e) in enumerate(zip(cues, compute_ends(cues, dur))):
            t = (x['a'] + e) / 2
            p = tmp / f'{i}.png'
            subprocess.run([
                'ffmpeg', '-v', 'error', '-y', '-f', 'lavfi',
                '-i', 'color=c=black:s=1080x1920:d=1',
                '-vf', f'setpts=PTS+{t:.3f}/TB,{vf}', '-frames:v', '1', str(p),
            ], check=True)
            bb = Image.open(p).convert('L').point(lambda v: 255 if v > 40 else 0).getbbox()
            ok = bool(bb) and bb[0] >= 110 and bb[2] <= 880 and bb[3] <= (1510 if bi else 1460)
            res.append({'i': i, 'text': x['text'], 'bbox': list(bb) if bb else None, 'ok': ok})
        Path(args.measure).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
        bad = [r for r in res if not r['ok']]
        print(f'测宽完成：共 {len(res)} 条，越界 {len(bad)} 条')
        return 0 if not bad else 1

    if not args.out:
        raise SystemExit('烧录字幕视频请提供 --out')

    out_mp4 = Path(args.out).resolve()
    subprocess.run([
        'ffmpeg', '-v', 'error', '-y', '-i', str(args.src),
        '-vf', vf, '-c:v', 'libx264', '-crf', '16', '-preset', 'medium',
        '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-c:a', 'copy', str(out_mp4),
    ], check=True)
    print(f'✓ 字幕成片已生成：{out_mp4}（{len(cues)} 条字幕，SRT 保存在 {sub_dir}）')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
