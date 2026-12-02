import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { existsSync, lstatSync, mkdirSync, realpathSync, statSync } from 'node:fs';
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
  unlink,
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
const OUTPUTS_ROOT = path.resolve(ROOT, 'outputs');
const ASSETS_FONTS_DIR = path.resolve(ROOT, 'assets', 'fonts');

function resolveRealOrParent(targetPath: string, label: string): string {
  if (!targetPath || targetPath.includes('\0')) {
    throw new Error(`${label}包含非法空字符`);
  }
  const abs = path.resolve(targetPath);
  const parts: string[] = [];
  let cur = abs;
  while (!existsSync(cur)) {
    const parent = path.dirname(cur);
    if (parent === cur) {
      throw new Error(`${label}的父目录不存在: ${abs}`);
    }
    parts.unshift(path.basename(cur));
    cur = parent;
  }
  const curReal = realpathSync(cur);
  // 检查待创建路径中已存在的每一段是否包含符号链接
  let check = abs;
  const parsedRoot = path.parse(abs).root;
  while (check !== parsedRoot) {
    if (existsSync(check) && lstatSync(check).isSymbolicLink()) {
      throw new Error(`${label}不允许使用符号链接: ${check}`);
    }
    check = path.dirname(check);
  }
  return path.join(curReal, ...parts);
}

function assertInsideDir(targetPath: string, baseDir: string, label: string): string {
  if (!existsSync(baseDir)) {
    throw new Error(`基准目录不存在: ${baseDir}`);
  }
  const baseReal = realpathSync(baseDir);
  const targetReal = resolveRealOrParent(targetPath, label);
  const rel = path.relative(baseReal, targetReal);
  if (rel === '..' || rel.startsWith(`..${path.sep}`) || path.isAbsolute(rel)) {
    throw new Error(`${label}越出允许目录（${baseReal}）: ${targetReal}`);
  }
  return targetReal;
}

function resolveSafeOutDir(outArg: string, createIfMissing = false): string {
  if (!outArg || outArg.includes('\0')) {
    throw new Error('输出目录参数无效');
  }
  if (createIfMissing && !existsSync(OUTPUTS_ROOT)) {
    mkdirSync(OUTPUTS_ROOT, { recursive: true });
  }
  if (!existsSync(OUTPUTS_ROOT)) {
    throw new Error(`outputs 目录不存在: ${OUTPUTS_ROOT}`);
  }
  if (lstatSync(OUTPUTS_ROOT).isSymbolicLink()) {
    throw new Error(`outputs 目录不允许为符号链接: ${OUTPUTS_ROOT}`);
  }
  const outputsReal = realpathSync(OUTPUTS_ROOT);
  const candidate = path.resolve(outArg);
  if (existsSync(candidate) && lstatSync(candidate).isSymbolicLink()) {
    throw new Error(`输出目录不允许为符号链接: ${candidate}`);
  }
  const realCand = resolveRealOrParent(candidate, '工作输出目录');
  const rel = path.relative(outputsReal, realCand);
  if (
    !rel ||
    rel === '.' ||
    rel === '..' ||
    rel.startsWith(`..${path.sep}`) ||
    path.isAbsolute(rel)
  ) {
    throw new Error(`工作输出目录必须位于 ${outputsReal} 的专属子目录内，当前为: ${realCand}`);
  }
  if (createIfMissing && !existsSync(realCand)) {
    mkdirSync(realCand, { recursive: true });
  }
  return realCand;
}

function validateSafeFileName(nameArg: string, requiredExt = '.mp4'): string {
  const trimmed = nameArg.trim();
  if (
    !trimmed ||
    trimmed.includes('\0') ||
    trimmed.includes('/') ||
    trimmed.includes('\\') ||
    trimmed.includes('..') ||
    trimmed.startsWith('.') ||
    /[\x00-\x1f\x7f]/.test(trimmed) ||
    path.basename(trimmed) !== trimmed
  ) {
    throw new Error(`输出文件名不合法（禁止路径分隔符、..、隐藏文件或控制字符）: ${nameArg}`);
  }
  if (requiredExt && !trimmed.toLowerCase().endsWith(requiredExt.toLowerCase())) {
    throw new Error(`输出文件名必须以 ${requiredExt} 结尾: ${trimmed}`);
  }
  return trimmed;
}

function verifyTrustedExecutable(
  candidate: string,
  trustedPrefixes: string[],
  allowSymlinkToTrusted: boolean,
): string | null {
  if (!candidate || candidate.includes('\0') || !existsSync(candidate)) {
    return null;
  }
  const lst = lstatSync(candidate);
  if (!allowSymlinkToTrusted && lst.isSymbolicLink()) {
    throw new Error(`可执行文件不允许为符号链接: ${candidate}`);
  }
  const real = realpathSync(candidate);
  if (!statSync(real).isFile()) {
    return null;
  }
  const normReal = process.platform === 'win32' ? real.toLowerCase() : real;
  const matched = trustedPrefixes.some((prefix) => {
    const normPrefix = process.platform === 'win32' ? prefix.toLowerCase() : prefix;
    return normReal === normPrefix || normReal.startsWith(normPrefix);
  });
  if (!matched) {
    return null;
  }
  return real;
}

function browserPath(): string {
  if (process.platform === 'darwin') {
    const macChrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
    const verifiedChrome = verifyTrustedExecutable(
      macChrome,
      ['/Applications/Google Chrome.app/'],
      false,
    );
    if (verifiedChrome) {
      const scriptsDir = path.join(ROOT, 'scripts');
      const wrapper = assertInsideDir(
        path.join(scriptsDir, 'chrome-no-clone.sh'),
        scriptsDir,
        'Chrome 启动脚本',
      );
      if (
        existsSync(wrapper) &&
        !lstatSync(wrapper).isSymbolicLink() &&
        statSync(wrapper).isFile()
      ) {
        return wrapper;
      }
      return verifiedChrome;
    }
  } else if (process.platform === 'win32') {
    const winCandidates = [
      'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
      'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
      'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
      'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    ];
    const winTrustedPrefixes = [
      'C:\\Program Files\\Google\\Chrome\\',
      'C:\\Program Files (x86)\\Google\\Chrome\\',
      'C:\\Program Files\\Microsoft\\Edge\\',
      'C:\\Program Files (x86)\\Microsoft\\Edge\\',
    ];
    for (const cand of winCandidates) {
      const verified = verifyTrustedExecutable(cand, winTrustedPrefixes, false);
      if (verified) return verified;
    }
  } else {
    const linuxCandidates = [
      '/usr/bin/chromium',
      '/usr/bin/chromium-browser',
      '/usr/bin/google-chrome',
    ];
    const linuxTrustedPrefixes = ['/usr/', '/opt/google/chrome/', '/snap/'];
    for (const cand of linuxCandidates) {
      const verified = verifyTrustedExecutable(cand, linuxTrustedPrefixes, true);
      if (verified) return verified;
    }
  }

  throw new Error(
    '找不到 Google Chrome 或 Microsoft Edge 浏览器，请安装到系统默认位置后重试',
  );
}

function findPython(): string {
  const rootReal = realpathSync(ROOT);
  const venvPrefix = path.join(rootReal, '.venv') + path.sep;
  let candidates: string[];
  let trustedPrefixes: string[];

  if (process.platform === 'darwin') {
    candidates = [
      path.join(rootReal, '.venv', 'bin', 'python3'),
      '/opt/homebrew/bin/python3',
      '/usr/local/bin/python3',
      '/Library/Frameworks/Python.framework/Versions/Current/bin/python3',
      '/usr/bin/python3',
    ];
    trustedPrefixes = [
      venvPrefix,
      '/opt/homebrew/',
      '/usr/local/',
      '/Library/Frameworks/Python.framework/',
      '/usr/',
      '/System/Library/',
    ];
  } else if (process.platform === 'win32') {
    candidates = [
      path.join(rootReal, '.venv', 'Scripts', 'python.exe'),
      'C:\\Program Files\\Python313\\python.exe',
      'C:\\Program Files\\Python312\\python.exe',
      'C:\\Program Files\\Python311\\python.exe',
      'C:\\Program Files\\Python310\\python.exe',
      'C:\\Program Files\\Python39\\python.exe',
    ];
    trustedPrefixes = [venvPrefix, 'C:\\Program Files\\Python'];
  } else {
    candidates = [
      path.join(rootReal, '.venv', 'bin', 'python3'),
      '/usr/bin/python3',
      '/usr/local/bin/python3',
    ];
    trustedPrefixes = [venvPrefix, '/usr/', '/usr/local/'];
  }

  for (const cand of candidates) {
    const real = verifyTrustedExecutable(cand, trustedPrefixes, true);
    if (!real) continue;
    const res = spawnSync(real, ['-c', 'import PIL'], { stdio: 'ignore' });
    if (res.status === 0) return real;
  }
  throw new Error(
    '找不到带 Pillow (PIL) 的可信 Python 环境，请使用系统标准 Python（或项目内 .venv）运行: pip install -r requirements.txt',
  );
}

function resolveFfmpeg(): string {
  let candidates: string[];
  let trustedPrefixes: string[];

  if (process.platform === 'darwin') {
    candidates = ['/opt/homebrew/bin/ffmpeg', '/usr/local/bin/ffmpeg', '/usr/bin/ffmpeg'];
    trustedPrefixes = ['/opt/homebrew/', '/usr/local/', '/usr/'];
  } else if (process.platform === 'win32') {
    candidates = [
      'C:\\Program Files\\ffmpeg\\bin\\ffmpeg.exe',
      'C:\\ffmpeg\\bin\\ffmpeg.exe',
    ];
    trustedPrefixes = ['C:\\Program Files\\ffmpeg\\', 'C:\\ffmpeg\\'];
  } else {
    candidates = ['/usr/bin/ffmpeg', '/usr/local/bin/ffmpeg'];
    trustedPrefixes = ['/usr/', '/usr/local/'];
  }

  for (const cand of candidates) {
    const real = verifyTrustedExecutable(cand, trustedPrefixes, true);
    if (real) return real;
  }
  throw new Error('找不到固定系统路径下的 FFmpeg，请安装 FFmpeg 到系统标准目录后重试');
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

async function linkOrCopyTree(
  src: string,
  dst: string,
  allowedSrcRoot: string,
): Promise<void> {
  if (!existsSync(src)) return;
  if (lstatSync(src).isSymbolicLink()) {
    throw new Error(`素材目录不允许使用符号链接: ${src}`);
  }
  const safeSrc = assertInsideDir(src, allowedSrcRoot, '素材目录');
  await mkdir(dst, { recursive: true });
  const entries = await readdir(safeSrc, { withFileTypes: true });
  for (const e of entries) {
    if (e.name.startsWith('.')) continue;
    if (e.isSymbolicLink()) {
      throw new Error(`素材目录内禁止包含符号链接: ${path.join(safeSrc, e.name)}`);
    }
    const s = assertInsideDir(path.join(safeSrc, e.name), allowedSrcRoot, '素材文件');
    const d = path.join(dst, e.name);
    if (e.isDirectory()) await linkOrCopyTree(s, d, allowedSrcRoot);
    else if (e.isFile()) await linkOrCopyFile(s, d);
  }
}

const frameName = (i: number): string =>
  `element-${String(i).padStart(5, '0')}.png`;

async function readPlan(outDir: string): Promise<Plan> {
  const planPath = assertInsideDir(path.join(outDir, 'plan.json'), outDir, '分镜文件路径');
  if (!existsSync(planPath)) {
    throw new Error(`找不到分镜文件: ${planPath}（请先运行 prepare.py）`);
  }
  if (lstatSync(planPath).isSymbolicLink()) {
    throw new Error(`分镜文件不允许为符号链接: ${planPath}`);
  }
  const plan = JSON.parse(await readFile(planPath, 'utf8')) as Plan;
  for (const k of ['fps', 'width', 'height', 'duration_frames'] as const) {
    if (!Number.isInteger(plan[k]) || plan[k] <= 0) {
      throw new Error(`plan.json 缺少合法的整数 ${k}`);
    }
  }
  return plan;
}

async function openSession(plan: Plan, workDir: string, outDir: string) {
  const pub = path.join(workDir, 'public');
  await mkdir(pub, { recursive: true });

  const baseOutDir =
    plan.x_el && outDir.endsWith('-el')
      ? resolveSafeOutDir(outDir.slice(0, -3))
      : outDir;
  const expectedFramesDir = path.join(baseOutDir, 'frames');
  const expectedAssetsDir = path.join(baseOutDir, 'assets');
  const fontsReal = realpathSync(ASSETS_FONTS_DIR);

  for (const [key, dir] of Object.entries(plan.files ?? {})) {
    if (!['frames', 'assets', 'fonts'].includes(key)) {
      throw new Error(`plan.files 包含未授权的资源键名: ${key}`);
    }
    if (key === 'fonts' || !dir) continue;
    if (path.isAbsolute(dir) === false) {
      throw new Error(`plan.files.${key} 必须是已确认工作目录内的绝对路径: ${dir}`);
    }
    const allowedRoot = key === 'frames' ? expectedFramesDir : expectedAssetsDir;
    const verifiedDir = assertInsideDir(dir, allowedRoot, `plan.files.${key}`);
    await linkOrCopyTree(verifiedDir, path.join(pub, key), allowedRoot);
  }

  const fontDir = path.join(pub, 'fonts');
  await mkdir(fontDir, { recursive: true });
  const fontMap: Record<string, string> = {
    'SmileySans-Oblique.otf': 'smiley.otf',
    'NotoSansCJKsc-Bold.otf': 'bold.otf',
  };
  let srcFonts = fontsReal;
  if (plan.files?.fonts) {
    const reqFonts = assertInsideDir(
      path.isAbsolute(plan.files.fonts)
        ? plan.files.fonts
        : path.resolve(ROOT, plan.files.fonts),
      fontsReal,
      'plan.files.fonts',
    );
    if (reqFonts !== fontsReal) {
      throw new Error(`plan.files.fonts 仅允许指向内置字体目录: ${fontsReal}`);
    }
    srcFonts = reqFonts;
  }
  for (const [from, to] of Object.entries(fontMap)) {
    const s = assertInsideDir(path.join(srcFonts, from), fontsReal, '字体文件');
    if (existsSync(s)) await linkOrCopyFile(s, path.join(fontDir, to));
  }

  const serveUrl = await bundle({
    entryPoint: ENTRY,
    publicDir: pub,
    outDir: path.join(workDir, 'bundle'),
    symlinkPublicDir: false,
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

async function assertNoSymlinksRecursive(
  dirPath: string,
  rootBoundary: string,
): Promise<void> {
  const safeDir = assertInsideDir(dirPath, rootBoundary, '清理目标目录');
  const st = lstatSync(safeDir);
  if (st.isSymbolicLink()) {
    throw new Error(`清理目标目录不允许为符号链接: ${safeDir}`);
  }
  if (!st.isDirectory()) return;
  const entries = await readdir(safeDir, { withFileTypes: true });
  for (const e of entries) {
    if (e.isSymbolicLink()) {
      throw new Error(`旧渲染目录内包含符号链接，已拒绝递归清理: ${path.join(safeDir, e.name)}`);
    }
    const child = assertInsideDir(path.join(safeDir, e.name), rootBoundary, '清理目标子项');
    if (e.isDirectory()) {
      await assertNoSymlinksRecursive(child, rootBoundary);
    }
  }
}

function assertRenderTargetAvailable(
  outDir: string,
  allowOverwrite: boolean,
): string {
  const latestDir = assertInsideDir(
    path.join(outDir, 'render-latest'),
    outDir,
    '渲染输出目录',
  );
  let st: ReturnType<typeof lstatSync> | null = null;
  try {
    st = lstatSync(latestDir);
  } catch {
    st = null;
  }
  if (st) {
    if (st.isSymbolicLink()) {
      throw new Error(`旧渲染目录不允许为符号链接，已拒绝操作: ${latestDir}`);
    }
    if (!allowOverwrite) {
      throw new Error(
        `旧渲染目录已存在（${latestDir}），为避免误删已默认保留；请改用新的 --out 目录，或在用户明确确认覆盖后加 --overwrite 清理旧渲染目录`,
      );
    }
  }
  return latestDir;
}

async function cmdRender(outArg: string, allowOverwrite = false): Promise<void> {
  const outDir = resolveSafeOutDir(outArg);
  const plan = await readPlan(outDir);
  const latestDir = assertRenderTargetAvailable(outDir, allowOverwrite);

  const workDir = assertInsideDir(
    await mkdtemp(path.join(outDir, '.render-tmp-')),
    outDir,
    '临时渲染目录',
  );
  const stagedDir = assertInsideDir(path.join(workDir, 'staged'), workDir, '暂存渲染目录');
  await mkdir(stagedDir, { recursive: true });
  const finalDir = assertInsideDir(path.join(stagedDir, 'final'), stagedDir, '临时帧目录');
  const label = plan.x_el ? '元素安全区体检版 (-el)' : '主画面';
  console.log(`开始渲染${label}：共 ${plan.duration_frames} 帧 → ${outDir}`);

  const session = await openSession(plan, workDir, outDir);
  try {
    await session.frames(finalDir, plan.duration_frames);
    await writeFile(
      assertInsideDir(path.join(stagedDir, 'render-meta.json'), stagedDir, '渲染元信息'),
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

    let existingSt: ReturnType<typeof lstatSync> | null = null;
    try {
      existingSt = lstatSync(latestDir);
    } catch {
      existingSt = null;
    }
    if (existingSt) {
      if (existingSt.isSymbolicLink()) {
        throw new Error(`旧渲染目录不允许为符号链接，已拒绝清理: ${latestDir}`);
      }
      if (!allowOverwrite) {
        throw new Error(
          `旧渲染目录已存在（${latestDir}），为避免误删已默认保留；请加 --overwrite 确认清理`,
        );
      }
      if (
        path.basename(latestDir) !== 'render-latest' ||
        path.dirname(latestDir) !== outDir
      ) {
        throw new Error(`拒绝清理非预期目录: ${latestDir}`);
      }
      await assertNoSymlinksRecursive(latestDir, outDir);
      await rm(latestDir, { recursive: true, force: true });
    }

    await rename(stagedDir, latestDir);
    console.log(`✓ 渲染完成：${path.join(latestDir, 'final')}`);
  } finally {
    await session.close();
    if (
      existsSync(workDir) &&
      path.dirname(workDir) === outDir &&
      path.basename(workDir).startsWith('.render-tmp-') &&
      !lstatSync(workDir).isSymbolicLink()
    ) {
      await assertNoSymlinksRecursive(workDir, outDir);
      await rm(workDir, { recursive: true, force: true });
    }
  }
}

async function cmdStills(outArg: string, atArg: string): Promise<void> {
  const outDir = resolveSafeOutDir(outArg);
  const plan = await readPlan(outDir);
  const frames = atArg
    .split(',')
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isInteger(n) && n >= 0 && n < plan.duration_frames);
  if (!frames.length) {
    throw new Error(`--at 参数没有合法帧号（总帧数 ${plan.duration_frames}）`);
  }

  const workDir = assertInsideDir(
    await mkdtemp(path.join(outDir, '.stills-tmp-')),
    outDir,
    '临时抽帧目录',
  );
  const stillsDir = assertInsideDir(path.join(outDir, 'stills'), outDir, '静帧目录');
  const session = await openSession(plan, workDir, outDir);
  try {
    for (const f of frames) {
      const dst = assertInsideDir(
        path.join(stillsDir, `f${String(f).padStart(5, '0')}.png`),
        stillsDir,
        '静帧输出文件',
      );
      await session.still(dst, f);
      console.log(`✓ 静帧已生成: ${dst}`);
    }
  } finally {
    await session.close();
    if (existsSync(workDir) && !lstatSync(workDir).isSymbolicLink()) {
      assertInsideDir(workDir, outDir, '临时抽帧目录');
      await rm(workDir, { recursive: true, force: true });
    }
  }
}

async function cmdEncode(
  outArg: string,
  nameArg: string,
  skipVerify: boolean,
  allowOverwrite = false,
): Promise<string> {
  const outDir = resolveSafeOutDir(outArg);
  const plan = await readPlan(outDir);

  if (!skipVerify) {
    const verifyPath = assertInsideDir(
      path.join(outDir, 'verify.json'),
      outDir,
      '体检报告',
    );
    if (!existsSync(verifyPath)) {
      throw new Error(`找不到体检报告 ${verifyPath}，请先运行 verify.py 或加 --skip-verify`);
    }
    const rep = JSON.parse(await readFile(verifyPath, 'utf8'));
    if (rep.violations !== 0) {
      throw new Error(`体检未通过（violations=${rep.violations}），禁止封装成片`);
    }
  }

  const framesDir = assertInsideDir(
    path.join(outDir, 'render-latest', 'final'),
    outDir,
    '渲染帧目录',
  );
  if (!existsSync(framesDir)) {
    throw new Error(`找不到渲染帧目录: ${framesDir}`);
  }

  const mixWav = assertInsideDir(path.join(outDir, 'mix.wav'), outDir, '混音文件');
  const voiceWav = assertInsideDir(path.join(outDir, 'voice.wav'), outDir, '人声文件');
  const audioFile = existsSync(mixWav)
    ? mixWav
    : existsSync(voiceWav)
      ? voiceWav
      : null;
  if (!audioFile) {
    throw new Error(`找不到音频文件 mix.wav 或 voice.wav: ${outDir}`);
  }

  const safeName = validateSafeFileName(nameArg, '.mp4');
  const ffmpeg = resolveFfmpeg();
  const tmpDir = assertInsideDir(
    await mkdtemp(path.join(outDir, '.enc-tmp-')),
    outDir,
    '临时封装目录',
  );
  const tmpMp4 = assertInsideDir(path.join(tmpDir, 'output.mp4'), tmpDir, '临时封装视频');

  try {
    const ffArgs = [
      '-v',
      'error',
      '-n',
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
      tmpMp4,
    ];
    await runProcess(ffmpeg, ffArgs);
    if (!existsSync(tmpMp4)) {
      throw new Error(`封装后未找到临时输出视频: ${tmpMp4}`);
    }

    let publishedPath: string | null = null;
    if (allowOverwrite) {
      const target = assertInsideDir(path.join(outDir, safeName), outDir, '成片输出路径');
      let targetSt: ReturnType<typeof lstatSync> | null = null;
      try {
        targetSt = lstatSync(target);
      } catch {
        targetSt = null;
      }
      if (targetSt && targetSt.isSymbolicLink()) {
        throw new Error(`目标输出路径不允许为符号链接: ${target}`);
      }
      await rename(tmpMp4, target);
      publishedPath = target;
    } else {
      const ext = path.extname(safeName);
      const stem = safeName.slice(0, safeName.length - ext.length);
      for (let idx = 1; idx < 10000; idx++) {
        const candName = idx === 1 ? safeName : `${stem}-${idx}${ext}`;
        const candPath = assertInsideDir(
          path.join(outDir, candName),
          outDir,
          '成片输出路径',
        );
        try {
          await link(tmpMp4, candPath);
          if (idx > 1) {
            console.log(
              `提示：目标成片已存在，为避免覆盖已自动保存为：${candName}（如需覆盖请确认后加 --overwrite）`,
            );
          }
          publishedPath = candPath;
          break;
        } catch (err) {
          const code = (err as NodeJS.ErrnoException)?.code;
          if (code === 'EEXIST') continue;
          throw err;
        }
      }
      if (!publishedPath) {
        throw new Error(`输出目录下同底名文件过多，无法自动换名: ${safeName}`);
      }
      await unlink(tmpMp4);
    }

    console.log(`✓ 无字幕成片已封装: ${publishedPath}`);
    return publishedPath;
  } finally {
    if (existsSync(tmpMp4) && !lstatSync(tmpMp4).isSymbolicLink()) {
      await unlink(tmpMp4).catch(() => {});
    }
    if (
      existsSync(tmpDir) &&
      path.dirname(tmpDir) === outDir &&
      path.basename(tmpDir).startsWith('.enc-tmp-') &&
      !lstatSync(tmpDir).isSymbolicLink()
    ) {
      await rmdir(tmpDir).catch(() => {});
    }
  }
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
  const allowOverwrite = args.includes('--overwrite');

  if (!project || !outArg) {
    throw new Error(
      '用法: npm run cli -- build --project <project.json> --out <outDir> [--end <秒>] [--name <file.mp4>] [--cn-only] [--no-subs] [--overwrite]',
    );
  }

  const py = findPython();
  const projectCandidate = path.resolve(project);
  if (!existsSync(projectCandidate)) {
    throw new Error(`找不到分镜配置文件: ${projectCandidate}`);
  }
  if (lstatSync(projectCandidate).isSymbolicLink()) {
    throw new Error(`分镜配置文件不允许为符号链接: ${projectCandidate}`);
  }
  const projectAbs = realpathSync(projectCandidate);
  if (!lstatSync(projectAbs).isFile() || !projectAbs.toLowerCase().endsWith('.json')) {
    throw new Error(`--project 必须是有效的 .json 文件: ${projectAbs}`);
  }

  const safeName = validateSafeFileName(nameArg, '.mp4');
  const outDir = resolveSafeOutDir(outArg, true);
  if (outDir.endsWith('-el')) {
    throw new Error('--out 目录名不能以 -el 结尾（-el 为内部体检目录保留后缀）');
  }
  const elDir = resolveSafeOutDir(`${outDir}-el`, true);
  assertRenderTargetAvailable(outDir, allowOverwrite);
  assertRenderTargetAvailable(elDir, allowOverwrite);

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
  await cmdRender(outDir, allowOverwrite);

  console.log('==> [3/6] 渲染安全区元素体检帧...');
  await cmdRender(elDir, allowOverwrite);

  console.log('==> [4/6] 自动安全区 / 黑帧 / 静止画面体检...');
  await runProcess(py, [path.join(ROOT, 'scripts/verify.py'), '--out', outDir]);

  console.log('==> [5/6] 混音与响度定标...');
  await runProcess(py, [path.join(ROOT, 'scripts/audio_mix.py'), '--out', outDir]);

  console.log('==> [6/6] 封装无字幕成片...');
  const rawMp4 = await cmdEncode(outDir, safeName, false, allowOverwrite);

  const builtPlan = await readPlan(outDir);
  if (builtPlan.style === 'livecut') {
    console.log('==> [附加] 现场快剪没有口播，跳过字幕');
  } else if (!noSubs) {
    console.log('==> [附加] 烧录字幕与导出 SRT...');
    const actualStem = path.basename(rawMp4).replace(/\.mp4$/i, '');
    const subMp4 = assertInsideDir(
      path.join(outDir, `${actualStem}-sub.mp4`),
      outDir,
      '字幕成片路径',
    );
    const subArgs = [
      path.join(ROOT, 'scripts/subs.py'),
      '--project',
      projectAbs,
      '--src',
      rawMp4,
      '--out',
      subMp4,
      '--name',
      actualStem,
      '--out-dir',
      outDir,
    ];
    if (cnOnly) subArgs.push('--cn-only');
    if (allowOverwrite) subArgs.push('--overwrite');
    await runProcess(py, subArgs);
  }

  console.log('✓ 全部流程已完成！输出目录：' + outDir);
}

async function main() {
  const [, , cmd, ...rest] = process.argv;
  if (!cmd || cmd === '--help' || cmd === '-h') {
    console.log(`用法:
  npm run cli -- render <outDir> [--overwrite]
  npm run cli -- stills <outDir> --at 0,90,180
  npm run cli -- encode <outDir> --name <file.mp4> [--skip-verify] [--overwrite]
  npm run cli -- build --project <project.json> --out <outDir> [--end <秒>] [--name <file.mp4>] [--cn-only] [--no-subs] [--overwrite]`);
    return;
  }

  if (cmd === 'render') {
    const out = rest[0];
    const allowOverwrite = rest.includes('--overwrite');
    if (!out) throw new Error('缺少 <outDir>');
    await cmdRender(out, allowOverwrite);
  } else if (cmd === 'stills') {
    const out = rest[0];
    const at = getFlag(rest, '--at');
    if (!out || !at) throw new Error('用法: stills <outDir> --at 0,90,180');
    await cmdStills(out, at);
  } else if (cmd === 'encode') {
    const out = rest[0];
    const name = getFlag(rest, '--name') ?? 'video-v1.mp4';
    const skipVerify = rest.includes('--skip-verify');
    const allowOverwrite = rest.includes('--overwrite');
    if (!out) throw new Error('用法: encode <outDir> --name <file.mp4>');
    await cmdEncode(out, name, skipVerify, allowOverwrite);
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
