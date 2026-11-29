#!/usr/bin/env python3
"""生成 12 秒内置合成演示素材（demo_cut.mp4 + 3 张模拟现场/演示图），全部基于开源字体与标准库。"""

from __future__ import annotations

from pathlib import Path
import math
import os
import struct
import subprocess
import sys
import tempfile
import wave

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
MEDIA_DIR = ROOT / 'examples' / 'demo' / 'media'
FONT_BOLD = ROOT / 'assets' / 'fonts' / 'NotoSansCJKsc-Bold.otf'
FONT_DISPLAY = ROOT / 'assets' / 'fonts' / 'SmileySans-Oblique.otf'

if sys.platform == 'darwin':
    for p in ('/opt/homebrew/bin', '/usr/local/bin'):
        if Path(p).is_dir() and p not in os.environ.get('PATH', '').split(os.pathsep):
            os.environ['PATH'] = p + os.pathsep + os.environ.get('PATH', '')

FPS = 30
DUR = 12.0
TOTAL_FRAMES = int(DUR * FPS)
SR = 48000


def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def make_scene_hook(dst: Path) -> None:
    w, h = 1600, 1200
    im = Image.new('RGB', (w, h), '#121D31')
    d = ImageDraw.Draw(im)
    # 柔和桌面与背景光线
    d.rectangle((0, 0, w, 140), fill='#1B2A44')
    d.rounded_rectangle((360, 240, 1240, 740), radius=24, fill='#0D1522', outline='#FF6A2B', width=6)
    d.text((430, 310), '线下交流实操现场', font=font(FONT_DISPLAY, 78), fill='#FFFFFF')
    d.text((430, 430), '10人小局 · 现场剪口播演示', font=font(FONT_BOLD, 44), fill='#FF6A2B')
    d.rounded_rectangle((430, 525, 1170, 665), radius=14, fill='#192842')
    d.text((470, 568), '01 粗剪输入  ->  02 分镜拍板  ->  03 体检成片', font=font(FONT_BOLD, 32), fill='#E2E8F0')
    # 底部模拟围坐剪影色块
    for i, x in enumerate(range(220, 1380, 190)):
        col = '#25395C' if i % 2 == 0 else '#2F466E'
        d.ellipse((x, 820, x + 130, 950), fill=col)
        d.rounded_rectangle((x - 15, 960, x + 145, 1160), radius=40, fill=col)
    d.text((90, 48), 'OFFLINE AI MEETUP  |  DEMO SCENE 01', font=font(FONT_BOLD, 34), fill='#9AA4B6')
    im.save(dst, quality=95)


def make_scene_demo(dst: Path) -> None:
    w, h = 1600, 1200
    im = Image.new('RGB', (w, h), '#F4F1EA')
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w, 130), fill='#0E1624')
    d.text((80, 40), '实操流程卡 · 三个核心环节', font=font(FONT_BOLD, 46), fill='#FFFFFF')
    cards = [
        ('01', '定好人设与结构', '先写分镜清单给作者点头，不盲干', '#FF6A2B'),
        ('02', '先出 15 秒小样', '带开场与切镜实样，试跑确认风格', '#0E1624'),
        ('03', '机器逐帧体检', '安全区、死画面、响度全部自动把关', '#1E3A5F'),
    ]
    for idx, (no, title, desc, accent) in enumerate(cards):
        y = 210 + idx * 300
        d.rounded_rectangle((110, y, 1490, y + 240), radius=22, fill='#FFFFFF', outline='#D6D2C9', width=3)
        d.rounded_rectangle((150, y + 48, 290, y + 188), radius=20, fill=accent)
        d.text((186, y + 74), no, font=font(FONT_DISPLAY, 72), fill='#FFFFFF')
        d.text((340, y + 58), title, font=font(FONT_BOLD, 50), fill='#161C28')
        d.text((340, y + 138), desc, font=font(FONT_BOLD, 34), fill='#566070')
    im.save(dst, quality=95)


def make_scene_group(dst: Path) -> None:
    w, h = 1600, 1200
    im = Image.new('RGB', (w, h), '#162238')
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((100, 120, 1500, 1080), radius=30, fill='#1E2E4A', outline='#334B75', width=4)
    d.text((180, 200), '同城AI实战聚会 · 演示归档', font=font(FONT_DISPLAY, 80), fill='#FFFFFF')
    d.text((180, 320), '合成测试场景图（无真实个人隐私数据）', font=font(FONT_BOLD, 38), fill='#9AA4B6')
    for i in range(4):
        x = 180 + i * 320
        d.rounded_rectangle((x, 480, x + 260, 920), radius=18, fill='#0E1624', outline='#FF6A2B', width=3)
        d.text((x + 36, 540), f'0{i+1}', font=font(FONT_DISPLAY, 64), fill='#FF6A2B')
        d.text((x + 36, 650), '实战节点', font=font(FONT_BOLD, 36), fill='#FFFFFF')
    im.save(dst, quality=95)


def synth_audio(dst: Path) -> None:
    """生成带自然停顿与人声频段调制的测试音频（约 -22 LUFS），确保走真实响度归一化分支。"""
    n_samples = int(DUR * SR)
    speech_windows = [(0.1, 2.9), (3.1, 5.4), (5.6, 7.9), (8.1, 11.7)]
    with wave.open(str(dst), 'wb') as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        buf = bytearray()
        for i in range(n_samples):
            t = i / SR
            env = 0.012  # 极轻底噪
            for a, b in speech_windows:
                if a <= t <= b:
                    syllable = 0.5 + 0.5 * math.sin(2 * math.pi * 3.8 * t)
                    fade = min(1.0, (t - a) / 0.08, (b - t) / 0.08)
                    env = 0.14 * fade * (0.45 + 0.55 * syllable)
                    break
            f0 = 155.0 + 25.0 * math.sin(2 * math.pi * 1.3 * t)
            sig = (
                0.65 * math.sin(2 * math.pi * f0 * t)
                + 0.25 * math.sin(2 * math.pi * 2.0 * f0 * t)
                + 0.10 * math.sin(2 * math.pi * 3.0 * f0 * t)
            ) * env
            val = max(-32000, min(32000, int(sig * 32767)))
            buf.extend(struct.pack('<hh', val, val))
        wf.writeframes(bytes(buf))


def synth_speaker_video(wav_path: Path, dst_mp4: Path) -> None:
    """渲染 12 秒 1080×1920 合成主讲人视频，包含自然呼吸、眨眼、开口与背景微动。"""
    w, h = 1080, 1920
    speech_windows = [(0.1, 2.9), (3.1, 5.4), (5.6, 7.9), (8.1, 11.7)]
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        f_title = font(FONT_BOLD, 32)
        for f in range(TOTAL_FRAMES):
            t = f / FPS
            im = Image.new('RGB', (w, h), '#1D293D')
            d = ImageDraw.Draw(im)
            # 轻微移动的演播室背景光斑，模拟真实摄影景深
            gx = int(540 + 55 * math.sin(2 * math.pi * t / 6.0))
            gy = int(520 + 35 * math.cos(2 * math.pi * t / 5.0))
            d.ellipse((gx - 420, gy - 420, gx + 420, gy + 420), fill='#263752')
            d.ellipse((gx - 240, gy - 240, gx + 240, gy + 240), fill='#2E4366')

            # 主讲人（标准竖屏口播站位：头顶约 y700，给上方字幕/页签留白；居中在 face_crop=[190,560,700] 内）
            bob_x = round(5 * math.sin(2 * math.pi * t / 4.2))
            bob_y = round(7 * math.sin(2 * math.pi * t / 2.8))
            cx = 540 + bob_x
            cy = 880 + bob_y

            # 肩部与深色外套、浅色内搭
            d.rounded_rectangle((cx - 250, cy + 165, cx + 250, cy + 720), radius=130, fill='#131B2A')
            d.polygon([(cx - 75, cy + 175), (cx + 75, cy + 175), (cx + 35, cy + 370), (cx - 35, cy + 370)], fill='#E8ECF2')
            # 颈部与头部
            d.rounded_rectangle((cx - 46, cy + 90, cx + 46, cy + 205), radius=20, fill='#E6B89C')
            d.ellipse((cx - 135, cy - 165, cx + 135, cy + 145), fill='#F2C9AF')
            # 头发
            d.pieslice((cx - 142, cy - 185, cx + 142, cy + 45), start=180, end=360, fill='#1C2230')
            d.ellipse((cx - 140, cy - 170, cx + 140, cy - 75), fill='#1C2230')

            # 眨眼与口型
            blinking = (f % 85) in (0, 1, 2)
            if blinking:
                d.line((cx - 66, cy - 25, cx - 30, cy - 25), fill='#1C2230', width=5)
                d.line((cx + 30, cy - 25, cx + 66, cy - 25), fill='#1C2230', width=5)
            else:
                d.ellipse((cx - 64, cy - 38, cx - 34, cy - 12), fill='#1C2230')
                d.ellipse((cx + 34, cy - 38, cx + 64, cy - 12), fill='#1C2230')

            talking = any(a <= t <= b for a, b in speech_windows)
            mouth_open = round(8 + 12 * abs(math.sin(2 * math.pi * 4.5 * t))) if talking else 3
            d.rounded_rectangle(
                (cx - 32, cy + 54 - mouth_open // 2, cx + 32, cy + 54 + mouth_open),
                radius=12,
                fill='#8C3B3B',
            )
            # 胸前微型文字指示，用于验证居中与画质清晰度
            d.text((cx - 95, cy + 420), 'DEMO SPEAKER', font=f_title, fill='#7C8BA1')

            im.save(tmp_dir / f'f{f:05d}.jpg', quality=92)

        subprocess.run([
            'ffmpeg', '-v', 'error', '-y',
            '-framerate', str(FPS),
            '-start_number', '0',
            '-i', str(tmp_dir / 'f%05d.jpg'),
            '-i', str(wav_path),
            '-c:v', 'libx264', '-crf', '18', '-preset', 'fast',
            '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', '192k',
            '-shortest', str(dst_mp4),
        ], check=True)


def main() -> int:
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    make_scene_hook(MEDIA_DIR / 'scene_hook.png')
    make_scene_demo(MEDIA_DIR / 'scene_demo.png')
    make_scene_group(MEDIA_DIR / 'scene_group.png')

    with tempfile.TemporaryDirectory() as tmp:
        wav_path = Path(tmp) / 'demo_voice.wav'
        synth_audio(wav_path)
        synth_speaker_video(wav_path, MEDIA_DIR / 'demo_cut.mp4')

    print(f'✓ 合成演示素材已就绪：{MEDIA_DIR}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
