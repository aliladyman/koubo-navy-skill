#!/usr/bin/env python3
"""中英双语 / 中文单语字幕脚本：支持剪口播 cut_words.json、剪映 .srt 与手动 subs_lines。"""

from __future__ import annotations

from pathlib import Path
import argparse
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / 'assets' / 'fonts'
OUTPUTS_ROOT = (ROOT / 'outputs').resolve()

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


def _resolve_real_or_parent(target: Path, label: str) -> Path:
    s = str(target)
    if not s or '\x00' in s:
        raise SystemExit(f'{label}包含非法空字符')
    abs_p = target.expanduser().resolve(strict=False)
    cur = abs_p
    for anc in [abs_p, *abs_p.parents]:
        if anc.exists() or anc.is_symlink():
            if anc.is_symlink():
                raise SystemExit(f'{label}不允许包含符号链接：{anc}')
        cur = anc
        if cur == Path(abs_p.anchor):
            break
    # 找到最近存在的祖先目录并做 realpath 解析
    probe = abs_p
    tail: list[str] = []
    while not probe.exists():
        parent = probe.parent
        if parent == probe:
            raise SystemExit(f'{label}的父目录不存在：{abs_p}')
        tail.insert(0, probe.name)
        probe = parent
    base_real = probe.resolve(strict=True)
    return base_real.joinpath(*tail)


def assert_inside(target: Path, base: Path, label: str) -> Path:
    if not base.exists():
        raise SystemExit(f'基准目录不存在：{base}')
    base_real = base.resolve(strict=True)
    target_real = _resolve_real_or_parent(target, label)
    try:
        target_real.relative_to(base_real)
    except ValueError:
        raise SystemExit(f'{label}越出允许目录（{base_real}）：{target_real}')
    return target_real


def resolve_safe_out_dir(raw: Path, create_if_missing: bool = False) -> Path:
    if create_if_missing and not OUTPUTS_ROOT.exists():
        OUTPUTS_ROOT.mkdir(parents=True, exist_ok=True)
    if not OUTPUTS_ROOT.exists():
        raise SystemExit(f'outputs 目录不存在：{OUTPUTS_ROOT}')
    if OUTPUTS_ROOT.is_symlink():
        raise SystemExit(f'outputs 目录不允许为符号链接：{OUTPUTS_ROOT}')
    outputs_real = OUTPUTS_ROOT.resolve(strict=True)
    real_cand = _resolve_real_or_parent(raw, '字幕工作目录')
    if real_cand == outputs_real:
        raise SystemExit(f'字幕工作目录必须是 {outputs_real} 下的专属子目录，不能直接使用根目录')
    try:
        real_cand.relative_to(outputs_real)
    except ValueError:
        raise SystemExit(f'字幕工作目录必须位于 {outputs_real} 内，当前为：{real_cand}')
    if create_if_missing and not real_cand.exists():
        real_cand.mkdir(parents=True, exist_ok=True)
    return real_cand


def validate_safe_stem(name: str) -> str:
    s = (name or '').strip()
    if (
        not s
        or '\x00' in s
        or '/' in s
        or '\\' in s
        or '..' in s
        or s.startswith('.')
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in s)
        or Path(s).name != s
    ):
        raise SystemExit(f'字幕文件名前缀不合法（禁止路径分隔符、..、隐藏文件或控制字符）：{name!r}')
    return s


def _open_dir_fd(directory: Path) -> int | None:
    if os.open in os.supports_dir_fd and os.link in os.supports_dir_fd:
        flags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        return os.open(str(directory), flags)
    return None


def _write_temp_in_dir(
    directory: Path,
    dir_fd: int | None,
    payload: bytes,
    prefix: str,
) -> str:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    for _ in range(32):
        tmp_name = f'.{prefix}-{secrets.token_hex(8)}.tmp'
        try:
            fd = os.open(tmp_name, flags, 0o600, dir_fd=dir_fd) if dir_fd is not None else os.open(str(directory / tmp_name), flags, 0o600)
        except FileExistsError:
            continue
        try:
            view = memoryview(payload)
            written = 0
            while written < len(payload):
                n = os.write(fd, view[written:])
                if n <= 0:
                    raise OSError('写入临时文件中断')
                written += n
            os.fsync(fd)
        finally:
            os.close(fd)
        return tmp_name
    raise SystemExit('无法在工作目录创建唯一临时字幕文件')


def _unlink_in_dir(directory: Path, dir_fd: int | None, name: str) -> None:
    try:
        if dir_fd is not None:
            os.unlink(name, dir_fd=dir_fd)
        else:
            (directory / name).unlink()
    except FileNotFoundError:
        pass


def _is_symlink_in_dir(directory: Path, dir_fd: int | None, name: str) -> bool:
    try:
        st = os.lstat(name, dir_fd=dir_fd) if dir_fd is not None else os.lstat(str(directory / name))
        return stat.S_ISLNK(st.st_mode)
    except FileNotFoundError:
        return False


def _link_in_dir(directory: Path, dir_fd: int | None, src_name: str, dst_name: str) -> None:
    if dir_fd is not None:
        os.link(src_name, dst_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    else:
        os.link(str(directory / src_name), str(directory / dst_name))


def _replace_in_dir(directory: Path, dir_fd: int | None, src_name: str, dst_name: str) -> None:
    if dir_fd is not None:
        os.replace(src_name, dst_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    else:
        os.replace(str(directory / src_name), str(directory / dst_name))


def publish_text_batch(
    directory: Path,
    stem: str,
    suffix_to_content: dict[str, str],
    allow_overwrite: bool,
) -> tuple[str, dict[str, Path]]:
    """通过排他临时文件 + dir_fd 原子发布整批文本文件，避免检查后写入竞态与符号链接覆盖。"""
    validate_safe_stem(stem)
    dir_fd = _open_dir_fd(directory)
    tmp_names: dict[str, str] = {}
    try:
        for sfx, text in suffix_to_content.items():
            tmp_names[sfx] = _write_temp_in_dir(
                directory, dir_fd, text.encode('utf-8'), 'subtmp',
            )

        if allow_overwrite:
            for sfx in suffix_to_content:
                target_name = f'{stem}{sfx}'
                if _is_symlink_in_dir(directory, dir_fd, target_name):
                    raise SystemExit(f'目标路径不允许为符号链接，已拒绝覆盖：{directory / target_name}')
            published: dict[str, Path] = {}
            for sfx, tmp_name in tmp_names.items():
                target_name = f'{stem}{sfx}'
                _replace_in_dir(directory, dir_fd, tmp_name, target_name)
                published[sfx] = directory / target_name
            tmp_names.clear()
            return stem, published

        for idx in range(1, 10000):
            cand_stem = stem if idx == 1 else f'{stem}-{idx}'
            created: list[str] = []
            collided = False
            for sfx, tmp_name in tmp_names.items():
                target_name = f'{cand_stem}{sfx}'
                try:
                    _link_in_dir(directory, dir_fd, tmp_name, target_name)
                    created.append(target_name)
                except FileExistsError:
                    collided = True
                    break
            if not collided:
                if idx > 1:
                    print(f'提示：目标目录已有同底名文件，为避免覆盖已自动改用前缀：{cand_stem}（如需覆盖请确认后加 --overwrite）')
                published = {sfx: directory / f'{cand_stem}{sfx}' for sfx in suffix_to_content}
                return cand_stem, published
            for name in created:
                _unlink_in_dir(directory, dir_fd, name)

        raise SystemExit(f'同底名文件过多，无法原子发布：{stem}')
    finally:
        for tmp_name in tmp_names.values():
            _unlink_in_dir(directory, dir_fd, tmp_name)
        if dir_fd is not None:
            os.close(dir_fd)


def publish_single_text(
    directory: Path,
    filename: str,
    content: str,
    allow_overwrite: bool,
) -> Path:
    validate_safe_stem(filename)
    req = Path(filename)
    if not req.suffix:
        raise SystemExit(f'输出文件名缺少扩展名：{filename}')
    validate_safe_stem(req.stem)
    _, published = publish_text_batch(
        directory, req.stem, {req.suffix: content}, allow_overwrite,
    )
    return published[req.suffix]


def publish_mp4_atomic(
    out_dir: Path,
    target_name: str,
    render_to_tmp,
    allow_overwrite: bool,
) -> Path:
    """在私有临时目录写入 MP4，再以 dir_fd 原子 link/replace 发布到 out_dir。"""
    validate_safe_stem(target_name)
    req = Path(target_name)
    if req.suffix.lower() != '.mp4':
        raise SystemExit(f'字幕成片输出必须为 .mp4 文件：{target_name}')
    stem = validate_safe_stem(req.stem)
    suffix = req.suffix

    dir_fd = _open_dir_fd(out_dir)
    tmp_dir = Path(tempfile.mkdtemp(prefix='.sub-tmp-', dir=str(out_dir)))
    tmp_mp4 = tmp_dir / 'output.mp4'
    try:
        render_to_tmp(tmp_mp4)
        if not tmp_mp4.is_file():
            raise SystemExit(f'字幕成片渲染失败，未生成临时视频：{tmp_mp4}')

        if allow_overwrite:
            if _is_symlink_in_dir(out_dir, dir_fd, target_name):
                raise SystemExit(f'目标输出路径不允许为符号链接，已拒绝覆盖：{out_dir / target_name}')
            if dir_fd is not None:
                os.replace(str(tmp_mp4), target_name, dst_dir_fd=dir_fd)
            else:
                os.replace(str(tmp_mp4), str(out_dir / target_name))
            return out_dir / target_name

        for idx in range(1, 10000):
            cand_name = target_name if idx == 1 else f'{stem}-{idx}{suffix}'
            try:
                if dir_fd is not None:
                    os.link(str(tmp_mp4), cand_name, dst_dir_fd=dir_fd)
                else:
                    os.link(str(tmp_mp4), str(out_dir / cand_name))
                if idx > 1:
                    print(f'提示：目标成片已存在，为避免覆盖已自动保存为：{cand_name}（如需覆盖请确认后加 --overwrite）')
                return out_dir / cand_name
            except FileExistsError:
                continue
        raise SystemExit(f'同底名成片过多，无法自动换名：{target_name}')
    finally:
        if tmp_mp4.exists() or tmp_mp4.is_symlink():
            tmp_mp4.unlink()
        if tmp_dir.exists():
            tmp_dir.rmdir()
        if dir_fd is not None:
            os.close(dir_fd)


def resolve_path(raw_p: str, bases: list[Path]) -> Path:
    if not raw_p or '\x00' in raw_p:
        raise SystemExit(f'素材路径不合法：{raw_p!r}')
    p = Path(raw_p).expanduser()
    resolved_bases = [b.resolve() for b in bases if b.exists()]
    if p.is_absolute():
        cand = _resolve_real_or_parent(p, '字幕/转录文件路径')
        for b in resolved_bases:
            try:
                cand.relative_to(b)
                return cand
            except ValueError:
                continue
        raise SystemExit(f'字幕/转录文件越出本次确认的素材目录：{cand}')
    for b in resolved_bases:
        cand = (b / p).resolve(strict=False)
        try:
            cand.relative_to(b)
        except ValueError:
            continue
        if cand.exists():
            return _resolve_real_or_parent(cand, '字幕/转录文件路径')
    raise SystemExit(f'在已确认的素材目录内找不到字幕/转录文件：{raw_p}')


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
    ap.add_argument('--overwrite', action='store_true', help='允许覆盖已有字幕与成片文件（默认自动换名避免覆盖）')
    args = ap.parse_args()

    proj_cand = Path(args.project).expanduser()
    if not proj_cand.exists() or proj_cand.is_symlink():
        raise SystemExit(f'分镜配置文件不存在或为非法符号链接：{proj_cand}')
    proj_path = proj_cand.resolve(strict=True)
    proj = json.loads(proj_path.read_text(encoding='utf-8'))
    bases = [proj_path.parent]
    if proj.get('folder'):
        f_dir = Path(str(proj['folder'])).expanduser()
        if not f_dir.is_absolute():
            f_dir = (proj_path.parent / f_dir).resolve()
        bases.insert(0, f_dir)
    bases.append(ROOT / 'examples')

    raw_out_dir = Path(args.out_dir) if args.out_dir else (
        Path(args.out).parent if args.out else (
            Path(args.src).parent if args.src else proj_path.parent
        )
    )
    is_write_mode = bool(args.src or args.out or args.out_dir or args.measure) and not (args.draft or args.list)
    if is_write_mode:
        out_dir = resolve_safe_out_dir(raw_out_dir, create_if_missing=True)
    else:
        out_dir = _resolve_real_or_parent(raw_out_dir, '工作目录')
    if out_dir not in bases:
        bases.append(out_dir)

    words_raw = proj.get('words')
    words_path = resolve_path(words_raw, bases) if words_raw else None
    words, _ = load_words_data(words_path, out_dir)

    if not words and not proj.get('subs_lines'):
        print('（纯秒数模式：未配置 words 字幕/转录且无 subs_lines，已跳过字幕烧录，本次仅交付无字幕视频；补充字幕输入后可重跑本脚本生成 SRT 与带字幕成片）')
        return 0

    cues = build_cues(words, proj)
    dur = None
    src_path: Path | None = None
    if args.src:
        if is_write_mode:
            src_path = assert_inside(Path(args.src), out_dir, '无字幕成片路径')
        else:
            src_path = _resolve_real_or_parent(Path(args.src), '无字幕成片路径')
        if not src_path.is_file():
            raise SystemExit(f'找不到无字幕成片文件：{src_path}')
        dur = float(subprocess.check_output([
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
            '-of', 'csv=p=0', str(src_path),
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

    if not src_path or not args.name or dur is None:
        raise SystemExit('烧录或测宽需要同时提供 --src 与 --name')

    safe_stem = validate_safe_stem(args.name)

    bi = not args.cn_only
    if bi and any(not x['en'] for x in cues):
        print('提示：存在未填英文的字幕行，本次自动按纯中文样式烧录（补英文可用 --draft）')
        bi = False

    sub_dir = assert_inside(out_dir / 'subs', out_dir, '字幕输出目录')
    if sub_dir.is_symlink():
        raise SystemExit(f'字幕输出目录不允许为符号链接：{sub_dir}')
    sub_dir.mkdir(parents=True, exist_ok=True)
    sub_payloads: dict[str, str] = {
        f'-{"bilingual" if bi else "cn"}.ass': build_ass(cues, dur, proj.get('subs_hl'), bi),
        '-cn.srt': build_srt(cues, dur, lambda x: x['text']),
    }
    if bi:
        sub_payloads['-en.srt'] = build_srt(cues, dur, lambda x: x['en'])
        sub_payloads['-bilingual.srt'] = build_srt(
            cues, dur, lambda x: x['text'] + '\n' + x['en'],
        )
    _, published_subs = publish_text_batch(sub_dir, safe_stem, sub_payloads, args.overwrite)
    ass_path = published_subs[f'-{"bilingual" if bi else "cn"}.ass']

    vf = f'ass={ff_escape(ass_path)}:fontsdir={ff_escape(FONTS)}'

    if args.measure:
        measure_raw = Path(args.measure)
        validate_safe_stem(measure_raw.name)
        measure_parent = assert_inside(measure_raw.parent, out_dir, '测宽报告目录')
        measure_parent.mkdir(parents=True, exist_ok=True)
        res = []
        with tempfile.TemporaryDirectory(prefix='.measure-tmp-', dir=str(out_dir)) as tmp_str:
            tmp = Path(tmp_str)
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
        publish_single_text(
            measure_parent,
            measure_raw.name,
            json.dumps(res, ensure_ascii=False, indent=2),
            args.overwrite,
        )
        bad = [r for r in res if not r['ok']]
        print(f'测宽完成：共 {len(res)} 条，越界 {len(bad)} 条')
        return 0 if not bad else 1

    if not args.out:
        raise SystemExit('烧录字幕视频请提供 --out')

    out_req = Path(args.out)
    out_mp4_parent = assert_inside(out_req.parent, out_dir, '字幕成片目录')
    if out_mp4_parent != out_dir:
        raise SystemExit(f'字幕成片必须直接输出在工作目录 {out_dir} 内')

    def _render_sub_mp4(tmp_mp4: Path) -> None:
        subprocess.run([
            'ffmpeg', '-v', 'error', '-n', '-i', str(src_path),
            '-vf', vf, '-c:v', 'libx264', '-crf', '16', '-preset', 'medium',
            '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-c:a', 'copy', str(tmp_mp4),
        ], check=True)

    out_mp4 = publish_mp4_atomic(out_dir, out_req.name, _render_sub_mp4, args.overwrite)
    print(f'✓ 字幕成片已生成：{out_mp4}（{len(cues)} 条字幕，SRT 保存在 {sub_dir}）')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
