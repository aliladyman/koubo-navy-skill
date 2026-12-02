# 字体来源与校验

SkillHub 包内单文件不能超过 2 MB，下面两款字体不随包附带，用 `python3 scripts/fetch_fonts.py` 下载。脚本只从固定提交下载，并核对下表的 SHA-256。

| 文件 | 字体 | 字体内版本号 | 原作者与官方来源 | 许可 |
| --- | --- | --- | --- | --- |
| `SmileySans-Oblique.otf` | 得意黑 Smiley Sans Oblique | 2.000 | atelier-anchor，https://github.com/atelier-anchor/smiley-sans | SIL OFL 1.1 |
| `NotoSansCJKsc-Bold.otf` | 思源黑体 Noto Sans CJK SC Bold | 2.004 | Adobe 与 Google，https://github.com/notofonts/noto-cjk | SIL OFL 1.1 |

## 固定下载地址

两个文件都取自本 Skill 的 GitHub 仓库 v0.1.0 发布提交 `03d766b5aaf4651ba9cc295d29591f1d26a9401f`（不是 main 分支）：

- https://raw.githubusercontent.com/aliladyman/koubo-navy-skill/03d766b5aaf4651ba9cc295d29591f1d26a9401f/assets/fonts/SmileySans-Oblique.otf
- https://raw.githubusercontent.com/aliladyman/koubo-navy-skill/03d766b5aaf4651ba9cc295d29591f1d26a9401f/assets/fonts/NotoSansCJKsc-Bold.otf

含字体的完整包：https://github.com/aliladyman/koubo-navy-skill/releases/tag/v0.1.0（`koubo-navy-skill-v0.1.0.zip`，SHA-256 `108b6699521b22f99251dbd4ba702d7d4862cfc85aed10dae5a82b12d058ce09`）。

## SHA-256

```
139b5dcbe70d6d52de85a62d148784c6af4bd161e38fdb62ba0c1e7e5065fca6  SmileySans-Oblique.otf
b5f0d1a190a7f9b43c310a8850630af12553df32c4c050543f9059732d9b4c0a  NotoSansCJKsc-Bold.otf
```

手动放入字体后，再运行一次 `python3 scripts/fetch_fonts.py`，校验通过才算装好。许可全文见同目录 `LICENSE.txt`。
