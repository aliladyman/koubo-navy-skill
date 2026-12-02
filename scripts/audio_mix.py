#!/usr/bin/env python3
"""混音与响度定标脚本：人声 + 内置 CC0 音效 + 可选背景音乐，稳定输出 -16 LUFS / 真峰值 <= -1.5 dBTP。"""

from __future__ import annotations

from pathlib import Path
import argparse
import json
import math
import os
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if sys.platform == 'darwin':
    for p in ('/opt/homebrew/bin', '/usr/local/bin'):
        if Path(p).is_dir() and p not in os.environ.get('PATH', '').split(os.pathsep):
            os.environ['PATH'] = p + os.pathsep + os.environ.get('PATH', '')

SFX_DIR = ROOT / 'assets' / 'sfx'
SFX_MAP = {
    'pop': ('freesound-a1adfd7d-pop.mp3', -14.0),
    'thump': ('freesound-46760035-thump.mp3', -13.0),
    'ding': ('freesound-adb6e260-ding.mp3', -16.0),
    'whoosh': ('freesound-06ccba27-whoosh.mp3', -15.0),
    'wh': ('freesound-d343ce9e-whoosh_soft.mp3', -16.0),
}
RANK = {'whoosh': 0, 'thump': 0, 'ding': 1, 'pop': 1, 'wh': 2}


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def loudness(p: Path) -> tuple[float, float]:
    err = run([
        'ffmpeg', '-hide_banner', '-i', str(p),
        '-af', 'ebur128=peak=true:framelog=quiet', '-f', 'null', '-',
    ]).stderr
    i_vals = re.findall(r'I:\s+(-?[\d.]+) LUFS', err)
    tp_vals = re.findall(r'Peak:\s+(-?[\d.]+) dBFS', err)
    return (
        float(i_vals[-1]) if i_vals else -70.0,
        float(tp_vals[-1]) if tp_vals else -70.0,
    )


def detect_music_start(mus_path: Path, max_scan: float = 12.0) -> float:
    err = subprocess.run(
        [
            'ffmpeg', '-hide_banner', '-t', str(max_scan), '-i', str(mus_path),
            '-af', 'silencedetect=n=-38dB:d=1.5', '-f', 'null', '-',
        ],
        capture_output=True,
        text=True,
    ).stderr
    m = re.search(r'silence_start:\s*([\d.]+)[\s\S]*?silence_end:\s*([\d.]+)', err)
    if m and float(m.group(1)) <= 0.05:
        se = float(m.group(2))
        if 1.5 <= se <= max_scan - 0.5:
            return round(max(0.0, se - 0.15), 2)
    return 0.0


def build_music_bed(out: Path, cues: list[dict], dur: float, music_lufs: float, xf: float = 0.75,
                    lowpass: bool = True) -> Path | None:
    cues = [m for m in cues if float(m['start']) < dur]
    if not cues:
        return None
    tmp = out / 'work' / 'music-cues'
    tmp.mkdir(parents=True, exist_ok=True)
    ins: list[str] = []
    chains: list[str] = []
    for i, m in enumerate(cues):
        mus_path = Path(m['file'])
        if not mus_path.is_file():
            raise SystemExit(f'找不到背景音乐：{mus_path}')
        s = max(0.0, float(m['start']) - (xf if i else 0.0))
        e = min(dur, float(cues[i + 1]['start']) + xf) if i + 1 < len(cues) else dur
        fi = float(m['fade_in']) if m.get('fade_in') is not None else (0.3 if i == 0 else 2 * xf)
        fo = 2 * xf if i + 1 < len(cues) else min(1.5, max(0.3, (e - s) * 0.4))
        src_t = float(m.get('src', 0.0) or 0.0)
        # exact：起点已按节拍算好（现场快剪），不再自动跳过片头静音
        if src_t == 0.0 and not m.get('exact'):
            src_t = detect_music_start(mus_path)
        seg = tmp / f'c{i}.wav'
        seg_dur = max(0.2, round(e - s, 3))
        run([
            'ffmpeg', '-v', 'error', '-y', '-stream_loop', '-1',
            '-ss', str(src_t), '-t', str(seg_dur), '-i', str(mus_path),
            *(['-af', 'lowpass=f=9000'] if lowpass else []), '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s24le', str(seg),
        ])
        mi, _ = loudness(seg)
        mg = round(music_lufs - mi, 2) if mi > -65 else 0.0
        fx = [
            f'volume={mg}dB',
            f'afade=t=in:d={fi}:curve=qsin',
            f'afade=t=out:st={max(0.0, round(seg_dur - fo, 3))}:d={fo}:curve=qsin',
            f'adelay={round(s * 1000)}|{round(s * 1000)}',
        ]
        ins += ['-i', str(seg)]
        chains.append(f'[{i}:a]' + ','.join(fx) + f'[c{i}]')

    bed = out / 'work' / 'music-bed.wav'
    run([
        'ffmpeg', '-v', 'error', '-y', *ins,
        '-filter_complex',
        ';'.join(chains) + ';' + ''.join(f'[c{i}]' for i in range(len(cues)))
        + f'amix=inputs={len(cues)}:duration=longest:normalize=0,apad=whole_dur={dur:.3f},atrim=0:{dur:.3f}[m]',
        '-map', '[m]', '-ar', '48000', '-c:a', 'pcm_s24le', str(bed),
    ])
    return bed


def pick_cues(plan: dict, min_gap: int = 15, cap_per_sec: float = 0.5) -> tuple[list[tuple[int, str, str]], list[tuple[int, str, str]]]:
    fps = int(plan.get('fps', 30))
    dur = int(plan['duration_frames']) / fps
    # 口播片前 2 秒留给开口不放音效；现场快剪开头就是砸卡，从第 0 帧起放
    lo = 0 if plan.get('music_main') else 2 * fps
    raw: list[tuple[int, str, str]] = []
    for b in plan.get('beats', []):
        for f, kind in b.get('sfx', []):
            if kind in SFX_MAP and lo <= int(f) < int(plan['duration_frames']):
                raw.append((int(f), str(b.get('kind', 'beat')), str(kind)))

    dedup: list[tuple[int, str, str]] = []
    for c in sorted(raw, key=lambda x: (RANK.get(x[2], 9), x[0])):
        if all(abs(c[0] - d[0]) >= min_gap for d in dedup):
            dedup.append(c)

    dropped: list[tuple[int, str, str]] = []
    cap = max(1, math.ceil(dur * cap_per_sec))
    while len(dedup) > cap:
        victim = max(dedup, key=lambda x: (RANK.get(x[2], 9), x[0]))
        dedup.remove(victim)
        dropped.append(victim)
    dedup.sort()
    return dedup, dropped


def main() -> int:
    ap = argparse.ArgumentParser(description='混音与响度定标')
    ap.add_argument('--out', required=True, help='输出目录（例如 outputs/demo）')
    args = ap.parse_args()

    out = Path(args.out).resolve()
    plan = json.loads((out / 'plan.json').read_text(encoding='utf-8'))
    voice_wav = out / 'voice.wav'
    if not voice_wav.is_file():
        raise SystemExit(f'找不到人声文件：{voice_wav}')

    fps = int(plan.get('fps', 30))
    dur = int(plan['duration_frames']) / fps
    vi, vtp = loudness(voice_wav)
    silent_voice = vi <= -65.0
    target_i = -16.0
    true_peak = -2.0
    vg = 0.0 if silent_voice else min(round(target_i - vi, 2), round(true_peak - vtp, 2))

    dedup, dropped = pick_cues(plan)
    peaks: dict[str, float] = {}
    for _, _, kind in dedup:
        fname = SFX_MAP[kind][0]
        if fname not in peaks:
            err = run([
                'ffmpeg', '-hide_banner', '-i', str(SFX_DIR / fname),
                '-af', 'volumedetect', '-f', 'null', '-',
            ]).stderr
            m = re.findall(r'max_volume: (-?[\d.]+) dB', err)
            peaks[fname] = float(m[-1]) if m else -12.0

    ff_args = ['ffmpeg', '-hide_banner', '-y', '-i', str(voice_wav)]
    chains = [f'[0:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={vg}dB[v]']
    labels = ['[v]']
    cue_rows = []
    for idx, (frame, what, kind) in enumerate(dedup, 1):
        fname, target_pk = SFX_MAP[kind]
        g = round(target_pk - peaks[fname], 2)
        ms = round(frame / fps * 1000)
        ff_args += ['-i', str(SFX_DIR / fname)]
        chains.append(
            f'[{idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,'
            f'volume={g}dB,adelay={ms}|{ms}[s{idx}]'
        )
        labels.append(f'[s{idx}]')
        cue_rows.append({
            'frame': frame,
            'what': what,
            'kind': kind,
            'file': fname,
            'license': 'cc0',
            'gain_db': g,
        })

    # 现场快剪配乐是主声音，不压在人声下面 15 dB
    music_main = bool(plan.get('music_main'))
    bed = build_music_bed(out, plan.get('music', []), dur,
                          music_lufs=target_i if music_main else target_i - 15.0,
                          lowpass=not music_main)
    if bed:
        n_idx = len(dedup) + 1
        ff_args += ['-i', str(bed)]
        chains.append(f'[{n_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo[mus]')
        labels.append('[mus]')

    mix_raw = out / 'work' / 'mix-raw.wav'
    mix_raw.parent.mkdir(parents=True, exist_ok=True)
    chains.append(''.join(labels) + f'amix=inputs={len(labels)}:duration=first:normalize=0[m]')
    ff_args += ['-filter_complex', ';'.join(chains), '-map', '[m]', '-ar', '48000', '-c:a', 'pcm_s24le', str(mix_raw)]
    run(ff_args)

    i0, tp0 = loudness(mix_raw)
    mix_wav = out / 'mix.wav'
    if i0 <= -65.0:
        run(['ffmpeg', '-v', 'error', '-y', '-i', str(mix_raw), '-ar', '48000', '-c:a', 'pcm_s24le', str(mix_wav)])
        final_g = 0.0
    else:
        g = min(round(target_i - i0, 2), round(true_peak - tp0, 2))
        if round(target_i - i0, 2) <= round(true_peak - tp0, 2) + 0.2:
            run([
                'ffmpeg', '-v', 'error', '-y', '-i', str(mix_raw),
                '-af', f'volume={g}dB', '-ar', '48000', '-c:a', 'pcm_s24le', str(mix_wav),
            ])
            final_g = g
        else:
            e_ln = run([
                'ffmpeg', '-hide_banner', '-i', str(mix_raw),
                '-af', f'loudnorm=I={target_i}:TP={true_peak}:LRA=11:print_format=json', '-f', 'null', '-',
            ]).stderr
            m_ln = re.search(r'\{[^{}]*"input_i"[^{}]*\}', e_ln, re.S)
            if m_ln:
                dl = json.loads(m_ln.group(0))
                af_ln = (
                    f"loudnorm=I={target_i}:TP={true_peak}:LRA=11:"
                    f"measured_I={dl['input_i']}:measured_TP={dl['input_tp']}:"
                    f"measured_LRA={dl['input_lra']}:measured_thresh={dl['input_thresh']}:"
                    f"offset={dl['target_offset']}:linear=true"
                )
                run([
                    'ffmpeg', '-v', 'error', '-y', '-i', str(mix_raw),
                    '-af', af_ln, '-ar', '48000', '-c:a', 'pcm_s24le', str(mix_wav),
                ])
                final_g = round(target_i - i0, 2)
            else:
                run([
                    'ffmpeg', '-v', 'error', '-y', '-i', str(mix_raw),
                    '-af', f'volume={g}dB', '-ar', '48000', '-c:a', 'pcm_s24le', str(mix_wav),
                ])
                final_g = g

    mix_lufs, mix_tp = loudness(mix_wav)
    report = {
        'voice_in': [vi, vtp],
        'voice_gain': vg,
        'final_gain': final_g,
        'mix': [mix_lufs, mix_tp],
        'music_tracks': [
            {'file': m['file'], 'credit': m.get('credit', '')}
            for m in plan.get('music', [])
        ],
        'sfx_per_sec': round(len(cue_rows) / max(0.1, dur), 2),
        'cues': cue_rows,
        'dropped': [{'frame': f, 'what': w, 'kind': k} for f, w, k in sorted(dropped)],
    }
    (out / 'audio-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'✓ 混音完成：综合响度 {mix_lufs:.1f} LUFS，真峰值 {mix_tp:.1f} dBTP，音效 {len(cue_rows)} 个')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
