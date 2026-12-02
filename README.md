# 线下聚会视频剪辑（koubo-navy-skill）

把已经剪好气口的口播视频和线下聚会花絮，直接包装成**深蓝底 + 暖橙强调 + 米白现场卡片 + 橙圈人像 + 带走纸卡**的竖屏成片（1080×1920，30fps）。

> 适用定位：解决「怎么让 AI 做出有设计感、又不怕翻车的竖屏口播包装」。不绑死特定转录平台或剪辑账号，支持直接接入剪口播开源版导出的 `.srt` 字幕或词级 JSON，其他软件的标准 `.srt` 和纯秒数时间点也能用。

---

## 核心特性

- **两种风格、两套配色**：杂志卡片（有口播，默认）和现场快剪（`"style": "livecut"`，没有口播，只用花絮和一首配乐跟拍出片）；配色可选深蓝橙（默认）或生财绿（`"theme": "scys"`，墨绿配金黄）。快剪的字段见 [分镜配置说明书第 6 节](references/schema-guide.md)，样例在 `examples/livecut/project.json`。
- **开箱高级视觉语言**：深蓝渐变虚化活底、微斜米白边卡片、右下角橙圈人物、头顶大号编号页签、打勾盖章带走纸卡。
- **左上角独立活动角标（可选）**：填写 `city` 自动生成「生财有术线下聚会 · 城市」全片常驻角标，也可用 `badge` 自定义整句文案；开启后自动收起默认整行顶栏，不填则沿用原顶栏。
- **支持横屏裁竖与无图代码 MG**：横屏 16:9 粗剪可按固定位置裁切（`cut_crop_x`），装上可选的 OpenCV 后写 `"cut_crop_x": "auto"` 让裁切窗跟着说话的人走，举手机演示的段落可用 `focus` 让窗口对准手机（做法借鉴 AutoClip，见 [字段说明第 5 节](references/schema-guide.md)）；暂时没有外部图片时，可在 `src/CustomOverlay.tsx` 结合词锚点直接写出与口播同步的概念 MG 动效。
- **不框死 AI 创作**：常规段用 `project.json` 声明；特别段落可在 `src/CustomOverlay.tsx` 自由编写确定性动效，系统仍会守住安全区底线。
- **四道自动化体检护栏**：
  - 逐帧元素安全区扫描（严格锁在 `x: 110..879, y: 250..1355`，不挡平台文案和按钮）；
  - 黑帧与亮度尖峰检测；
  - 连续 4 秒以上静止死画面拦截（静态照片默认自动补轻微推镜）；
  - 混音综合响度自动对齐至约 `-16 LUFS`、真峰值限制在 `-1.5 dBTP` 以下。
- **完全开源可分享**：配套 SIL OFL 1.1 开源字体（得意黑 + 思源黑体，因平台单文件 2 MB 限制需按下方步骤下载放入 `assets/fonts/`）与内置 5 条 CC0 1.0 音效，无私人路径、无私有密钥、无版权限制代码。

---

## 三步快速开始

### 1. 安装依赖与自检

确保本机已安装 **Node.js 18+**、**Python 3.9+**、**FFmpeg** 与 **Google Chrome**，然后在仓库目录运行：

```bash
npm install
pip install -r requirements.txt
pip install -r requirements-face.txt   # 可选：跟脸裁竖屏

# SkillHub 版不含超过 2 MB 的字体文件：从固定提交下载并核对 SHA-256（来源见 assets/fonts/SOURCES.md）
python3 scripts/fetch_fonts.py

python3 scripts/doctor.py
```

也可以手动前往固定提交的 [GitHub 字体目录](https://github.com/aliladyman/koubo-navy-skill/tree/03d766b5aaf4651ba9cc295d29591f1d26a9401f/assets/fonts) 下载这两个 `.otf` 放进 `assets/fonts/`，或直接从 [GitHub Release v0.1.0](https://github.com/aliladyman/koubo-navy-skill/releases/tag/v0.1.0) 下载带完整字体的压缩包；手动放入后再运行一次 `python3 scripts/fetch_fonts.py`，它会核对 SHA-256。

看到所有检查项均为 `[OK]` 即表示环境就绪。详细装法见 [环境安装与排错指南](references/setup-guide.md)。

> **实测范围**：macOS 已实测跑通（Python 3.9 与 3.15 均可）；Windows 暂未测试。浏览器请装 **Google Chrome**；现场照片请用 **JPG**（PNG 也行），花絮视频用 MP4 / MOV。

### 2. 跑通内置 12 秒演示片

仓库自带一份无需真人的 12 秒合成演示工程，可直接验证从素材准备、双路渲染、安全体检、混音到字幕烧录的完整链路：

```bash
python3 scripts/make_demo.py
npm run cli -- build --project examples/demo/project.json --out outputs/demo --name demo-v1.mp4 --cn-only
```

跑完后在 `outputs/demo/` 下查看：
- `demo-v1-sub.mp4`（带中文字幕的成品视频）
- `demo-v1.mp4`（无字幕版本）
- `verify.json`（应显示 `"violations": 0`）
- `audio-report.json`（响度与真峰值报告）

### 3. 包装你自己的口播视频

1. 准备好剪好气口的口播视频（如 `my_cut.mp4`）、字幕 `.srt` 和现场图/录屏。
2. 复制并修改 `examples/demo/project.json`（完整字段见 [分镜配置说明书](references/schema-guide.md)）。
3. 让 AI（或手动）先跑前 20 秒小样看效果，点头后再铺全片：

```bash
npm run cli -- build --project my_video/project.json --out outputs/my_video --end 20 --name sample.mp4 --cn-only
```

---

## 目录结构

| 路径 | 用途 |
|---|---|
| `SKILL.md` | AI 执行技能的总指令入口（支持 Claude Code / Codex / WorkBuddy / Antigravity） |
| `src/` | Remotion 竖屏渲染引擎与 `cli.ts` 命令行工具（含自由扩展口 `CustomOverlay.tsx`） |
| `scripts/` | Python 素材总览（`peek.py`）、预处理（`prepare.py`）、自动体检（`verify.py`）、混音（`audio_mix.py`）、字幕（`subs.py`）、自检（`doctor.py`） |
| `assets/fonts/` | 存放 SIL OFL 1.1 开源字体 `SmileySans-Oblique.otf`、`NotoSansCJKsc-Bold.otf`（SkillHub 版需按上方说明下载放入，已含 `LICENSE.txt` 和来源说明 `SOURCES.md`） |
| `assets/sfx/` | 5 条 CC0 1.0 常用剪辑音效及授权清单 |
| `references/` | `project.json` 字段手册、安装排错文档与 [飞书保姆级教程](references/feishu-guide.md) |
| `examples/demo/` | 12 秒合成演示配置与字幕文件 |

---

## 许可说明

- 仓库代码与模板采用 **MIT License**（见 [LICENSE](LICENSE)）。
- 字体遵循 **SIL Open Font License 1.1**（见 [assets/fonts/LICENSE.txt](assets/fonts/LICENSE.txt)；原作者、官方来源、固定下载地址和 SHA-256 见 [assets/fonts/SOURCES.md](assets/fonts/SOURCES.md)）。
- 音效遵循 **CC0 1.0 Public Domain**（见 [assets/sfx/LICENSE.md](assets/sfx/LICENSE.md)）。
- 背景音乐需用户自备合规曲目，本仓库不捆绑有署名要求或商业限制的音乐文件。
