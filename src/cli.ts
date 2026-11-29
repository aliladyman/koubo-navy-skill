import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { existsSync } from 'node:fs';
import { spawn, spawnSync } from 'node:child_process';
import {
  copyFile,
  link,
  mkdir,
  mkdtemp,
  readFile,
  readdir,
  rename,
  rm,
  rmdir,
  writeFile,
} from 'node:fs/promises';
import { bundle } from '@remotion/bundler';
import {
  getCompositions,
  openBrowser,
  renderFrames,
  renderStill,
  selectComposition,
} from '@remotion/renderer';
import type { Plan } from './model';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ENTRY = path.join(ROOT, 'src/index.tsx');

function browserPath(): string {
  const configured = process.env.KOUBO_BROWSER;
  if (configured && existsSync(configured)) return configured;

  if (process.platform === 'darwin') {
    const macChrome =
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
    if (existsSync(macChrome)) {
      return path.join(ROOT, 'scripts/chrome-no-clone.sh');
    }
  } else if (process.platform === 'win32') {
    const bases = [
      process.env.PROGRAMFILES,
      process.env['PROGRAMFILES(X86)'],
      process.env.LOCALAPPDATA,
    ].filter((d): d is string => Boolean(d));
    const winCandidates = bases.flatMap((d) => [
      path.join(d, 'Google', 'Chrome', 'Application', 'chrome.exe'),
      path.join(d, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
    ]);
    const found = winCandidates.find((p) => existsSync(p));
    if (found) return found;
  } else {
    const linuxCandidates = [
      '/usr/bin/chromium',
      '/usr/bin/chromium-browser',
      '/usr/bin/google-chrome',
    ];
    const found = linuxCandidates.find((p) => existsSync(p));
    if (found) return found;
  }

  throw new Error(
    '找不到 Chrome 或 Edge 浏览器，请安装 Google Chrome 或设置环境变量 KOUBO_BROWSER',
  );
}

function findPython(): string {
  const candidates = [
    process.env.KOUBO_PYTHON,
    process.platform === 'darwin' ? '/opt/homebrew/bin/python3' : undefined,
    process.platform === 'darwin' ? '/usr/local/bin/python3' : undefined,
    'python3',
    'python',
  ].filter((c): c is string => Boolean(c));

  for (const py of candidates) {
    const res = spawnSync(py, ['-c', 'import PIL'], { stdio: 'ignore' });
    if (res.status === 0) return py;
  }
  throw new Error(
    '找不到带 Pillow (PIL) 的 Python 环境，请先运行: pip install -r requirements.txt',
  );
}

function resolveFfmpeg(): string {
  if (process.platform === 'darwin' && existsSync('/opt/homebrew/bin/ffmpeg')) {
    return '/opt/homebrew/bin/ffmpeg';
  }
  return 'ffmpeg';
}

function runProcess(
  cmd: string,
  args: string[],
  cwd = ROOT,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, { cwd, stdio: 'inherit' });
    child.on('error', reject);
    child.on('exit', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`命令退出码 ${code}: ${cmd} ${args.join(' ')}`));
    });
  });
}

async function linkOrCopyFile(src: string, dst: string): Promise<void> {
  try {
    await link(src, dst);
  } catch {
    await copyFile(src, dst);
  }
}

async function linkOrCopyTree(src: string, dst: string): Promise<void> {
  if (!existsSync(src)) return;
  await mkdir(dst, { recursive: true });
  const entries = await readdir(src, { withFileTypes: true });
  for (const e of entries) {
    if (e.name.startsWith('.')) continue;
    const s = path.join(src, e.name);
    const d = path.join(dst, e.name);
    if (e.isDirectory()) await linkOrCopyTree(s, d);
    else if (e.isFile()) await linkOrCopyFile(s, d);
  }
}

const frameName = (i: number): string =>
  `element-${String(i).padStart(5, '0')}.png`;

async function readPlan(outDir: string): Promise<Plan> {
  const planPath = path.join(outDir, 'plan.json');
  if (!existsSync(planPath)) {
    throw new Error(`找不到分镜文件: ${planPath}（请先运行 prepare.py）`);
  }
  const plan = JSON.parse(await readFile(planPath, 'utf8')) as Plan;
  for (const k of ['fps', 'width', 'height', 'duration_frames'] as const) {
    if (!Number.isInteger(plan[k]) || plan[k] <= 0) {
      throw new Error(`plan.json 缺少合法的整数 ${k}`);
    }
  }
  return plan;
}

async function openSession(plan: Plan, workDir: string) {
  const pub = path.join(workDir, 'public');
  await mkdir(pub, { recursive: true });

  for (const [key, dir] of Object.entries(plan.files ?? {})) {
    if (key === 'fonts' || !dir) continue;
    const absDir = path.isAbsolute(dir) ? dir : path.resolve(ROOT, dir);
    await linkOrCopyTree(absDir, path.join(pub, key));
  }

  const fontDir = path.join(pub, 'fonts');
  await mkdir(fontDir, { recursive: true });
  const fontMap: Record<string, string> = {
    'SmileySans-Oblique.otf': 'smiley.otf',
    'NotoSansCJKsc-Bold.otf': 'bold.otf',
  };
  const srcFonts = plan.files?.fonts
    ? path.resolve(ROOT, plan.files.fonts)
    : path.join(ROOT, 'assets/fonts');
  for (const [from, to] of Object.entries(fontMap)) {
    const s = path.join(srcFonts, from);
    if (existsSync(s)) await linkOrCopyFile(s, path.join(fontDir, to));
  }

  const serveUrl = await bundle({
    entryPoint: ENTRY,
    publicDir: pub,
    outDir: path.join(workDir, 'bundle'),
    symlinkPublicDir: true,
  });

  const browser = await openBrowser('chrome', {
    browserExecutable: browserPath(),
    logLevel: 'error',
  });

  const inputProps = { plan };
  let id: string;
  try {
    const comps = await getCompositions(serveUrl, {
      inputProps,
      puppeteerInstance: browser,
      logLevel: 'error',
    });
    if (comps.length !== 1) {
      throw new Error(`合成入口必须正好注册 1 个 Composition，当前有 ${comps.length} 个`);
    }
    id = comps[0].id;
    if (comps[0].durationInFrames !== plan.duration_frames) {
      throw new Error(
        `合成总帧数 ${comps[0].durationInFrames} 与 plan ${plan.duration_frames} 不一致`,
      );
    }
  } catch (err) {
    await browser.close({ silent: true });
    throw err;
  }

  const getOpts = async () => ({
    serveUrl,
    composition: await selectComposition({
      serveUrl,
      id,
      inputProps,
      puppeteerInstance: browser,
      logLevel: 'error',
    }),
    inputProps,
    puppeteerInstance: browser,
    logLevel: 'error' as const,
  });

  const CHUNK = 300;
  return {
    id,
    async frames(finalDir: string, total: number) {
      await mkdir(finalDir, { recursive: true });
      for (let a = 0; a < total; a += CHUNK) {
        const b = Math.min(a + CHUNK, total);
        const tmp = await mkdtemp(path.join(workDir, 'chunk-'));
        await renderFrames({
          ...(await getOpts()),
          outputDir: tmp,
          imageFormat: 'png',
          concurrency: 3,
          frameRange: [a, b - 1],
          onStart: () => {},
          onFrameUpdate: () => {},
        });
        const names = (await readdir(tmp))
          .filter((n) => n.endsWith('.png'))
          .sort();
        if (names.length !== b - a) {
          throw new Error(`帧区间 ${a}–${b} 实际渲染出 ${names.length} 张`);
        }
        for (let i = 0; i < names.length; i++) {
          await rename(
            path.join(tmp, names[i]),
            path.join(finalDir, frameName(a + i)),
          );
        }
        await rmdir(tmp);
        console.log(`  已渲染 ${b}/${total} 帧`);
      }
    },
    async still(file: string, frame: number) {
      await mkdir(path.dirname(file), { recursive: true });
      await renderStill({
        ...(await getOpts()),
        frame,
        output: file,
        imageFormat: 'png',
      });
    },
    close: () => browser.close({ silent: true }),
  };
}

async function cmdRender(outArg: string): Promise<void> {
  const outDir = path.resolve(outArg);
  const plan = await readPlan(outDir);
  const workDir = await mkdtemp(path.join(outDir, '.render-tmp-'));
  const finalDir = path.join(workDir, 'final');
  const label = plan.x_el ? '元素安全区体检版 (-el)' : '主画面';
  console.log(`开始渲染${label}：共 ${plan.duration_frames} 帧 → ${outDir}`);

  const session = await openSession(plan, workDir);
  try {
    await session.frames(finalDir, plan.duration_frames);
  } finally {
    await session.close();
  }

  const latestDir = path.join(outDir, 'render-latest');
  await rm(latestDir, { recursive: true, force: true });
  await mkdir(latestDir, { recursive: true });
  await rename(finalDir, path.join(latestDir, 'final'));
  await writeFile(
    path.join(latestDir, 'render-meta.json'),
    JSON.stringify(
      {
        frames: plan.duration_frames,
        x_el: Boolean(plan.x_el),
        renderedAt: new Date().toISOString(),
      },
      null,
      2,
    ) + '\n',
  );
  await rm(workDir, { recursive: true, force: true });
  console.log(`✓ 渲染完成：${path.join(latestDir, 'final')}`);
}

async function cmdStills(outArg: string, atArg: string): Promise<void> {
  const outDir = path.resolve(outArg);
  const plan = await readPlan(outDir);
  const frames = atArg
    .split(',')
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isInteger(n) && n >= 0 && n < plan.duration_frames);
  if (!frames.length) {
    throw new Error(`--at 参数没有合法帧号（总帧数 ${plan.duration_frames}）`);
  }

  const workDir = await mkdtemp(path.join(outDir, '.stills-tmp-'));
  const stillsDir = path.join(outDir, 'stills');
  const session = await openSession(plan, workDir);
  try {
    for (const f of frames) {
      const dst = path.join(stillsDir, `f${String(f).padStart(5, '0')}.png`);
      await session.still(dst, f);
      console.log(`✓ 静帧已生成: ${dst}`);
    }
  } finally {
    await session.close();
    await rm(workDir, { recursive: true, force: true });
  }
}

async function cmdEncode(
  outArg: string,
  nameArg: string,
  skipVerify: boolean,
): Promise<string> {
  const outDir = path.resolve(outArg);
  const plan = await readPlan(outDir);

  if (!skipVerify) {
    const verifyPath = path.join(outDir, 'verify.json');
    if (!existsSync(verifyPath)) {
      throw new Error(`找不到体检报告 ${verifyPath}，请先运行 verify.py 或加 --skip-verify`);
    }
    const rep = JSON.parse(await readFile(verifyPath, 'utf8'));
    if (rep.violations !== 0) {
      throw new Error(`体检未通过（violations=${rep.violations}），禁止封装成片`);
    }
  }

  const framesDir = path.join(outDir, 'render-latest', 'final');
  if (!existsSync(framesDir)) {
    throw new Error(`找不到渲染帧目录: ${framesDir}`);
  }

  const mixWav = path.join(outDir, 'mix.wav');
  const voiceWav = path.join(outDir, 'voice.wav');
  const audioFile = existsSync(mixWav)
    ? mixWav
    : existsSync(voiceWav)
      ? voiceWav
      : null;
  if (!audioFile) {
    throw new Error(`找不到音频文件 mix.wav 或 voice.wav: ${outDir}`);
  }

  const outMp4 = path.join(outDir, nameArg);
  const ffmpeg = resolveFfmpeg();
  const ffArgs = [
    '-v',
    'error',
    '-y',
    '-framerate',
    String(plan.fps),
    '-start_number',
    '0',
    '-i',
    path.join(framesDir, 'element-%05d.png'),
    '-i',
    audioFile,
    '-c:v',
    'libx264',
    '-crf',
    '17',
    '-preset',
    'medium',
    '-pix_fmt',
    'yuv420p',
    '-movflags',
    '+faststart',
    '-c:a',
    'aac',
    '-b:a',
    '192k',
    '-shortest',
    outMp4,
  ];
  await runProcess(ffmpeg, ffArgs);
  if (!existsSync(outMp4)) {
    throw new Error(`封装后未找到输出视频: ${outMp4}`);
  }
  console.log(`✓ 无字幕成片已封装: ${outMp4}`);
  return outMp4;
}

function getFlag(args: string[], flag: string): string | undefined {
  const idx = args.indexOf(flag);
  if (idx >= 0 && idx + 1 < args.length) return args[idx + 1];
  return undefined;
}

async function cmdBuild(args: string[]): Promise<void> {
  const project = getFlag(args, '--project');
  const outArg = getFlag(args, '--out');
  const endArg = getFlag(args, '--end');
  const nameArg = getFlag(args, '--name') ?? 'video-v1.mp4';
  const cnOnly = args.includes('--cn-only');
  const noSubs = args.includes('--no-subs');

  if (!project || !outArg) {
    throw new Error(
      '用法: npm run cli -- build --project <project.json> --out <outDir> [--end <秒>] [--name <file.mp4>] [--cn-only] [--no-subs]',
    );
  }

  const py = findPython();
  const projectAbs = path.resolve(project);
  const outDir = path.resolve(outArg);
  const elDir = path.resolve(`${outDir}-el`);

  const prepArgs = [
    path.join(ROOT, 'scripts/prepare.py'),
    '--project',
    projectAbs,
    '--out',
    outDir,
  ];
  if (endArg) prepArgs.push('--end', endArg);

  console.log('==> [1/6] 准备素材与分镜计划...');
  await runProcess(py, prepArgs);

  console.log('==> [2/6] 渲染主画面...');
  await cmdRender(outDir);

  console.log('==> [3/6] 渲染安全区元素体检帧...');
  await cmdRender(elDir);

  console.log('==> [4/6] 自动安全区 / 黑帧 / 静止画面体检...');
  await runProcess(py, [path.join(ROOT, 'scripts/verify.py'), '--out', outDir]);

  console.log('==> [5/6] 混音与响度定标...');
  await runProcess(py, [path.join(ROOT, 'scripts/audio_mix.py'), '--out', outDir]);

  console.log('==> [6/6] 封装无字幕成片...');
  const rawMp4 = await cmdEncode(outDir, nameArg, false);

  if (!noSubs) {
    console.log('==> [附加] 烧录字幕与导出 SRT...');
    const stem = nameArg.replace(/\.mp4$/i, '');
    const subMp4 = path.join(outDir, `${stem}-sub.mp4`);
    const subArgs = [
      path.join(ROOT, 'scripts/subs.py'),
      '--project',
      projectAbs,
      '--src',
      rawMp4,
      '--out',
      subMp4,
      '--name',
      stem,
      '--out-dir',
      outDir,
    ];
    if (cnOnly) subArgs.push('--cn-only');
    await runProcess(py, subArgs);
  }

  console.log('✓ 全部流程已完成！输出目录：' + outDir);
}

async function main() {
  const [, , cmd, ...rest] = process.argv;
  if (!cmd || cmd === '--help' || cmd === '-h') {
    console.log(`用法:
  npm run cli -- render <outDir>
  npm run cli -- stills <outDir> --at 0,90,180
  npm run cli -- encode <outDir> --name <file.mp4> [--skip-verify]
  npm run cli -- build --project <project.json> --out <outDir> [--end <秒>] [--name <file.mp4>] [--cn-only] [--no-subs]`);
    return;
  }

  if (cmd === 'render') {
    const out = rest[0];
    if (!out) throw new Error('缺少 <outDir>');
    await cmdRender(out);
  } else if (cmd === 'stills') {
    const out = rest[0];
    const at = getFlag(rest, '--at');
    if (!out || !at) throw new Error('用法: stills <outDir> --at 0,90,180');
    await cmdStills(out, at);
  } else if (cmd === 'encode') {
    const out = rest[0];
    const name = getFlag(rest, '--name') ?? 'video-v1.mp4';
    const skipVerify = rest.includes('--skip-verify');
    if (!out) throw new Error('用法: encode <outDir> --name <file.mp4>');
    await cmdEncode(out, name, skipVerify);
  } else if (cmd === 'build') {
    await cmdBuild(rest);
  } else {
    throw new Error(`未知子命令: ${cmd}`);
  }
}

main().catch((err) => {
  console.error('✗ 执行失败:', err instanceof Error ? err.message : err);
  process.exit(1);
});
