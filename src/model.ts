/** 竖屏深蓝橙口播包装引擎：几何常量、配色令牌、动效缓动与分镜计划类型 */

export type Rect = [number, number, number, number];

/** 竖屏安全区常量（留出平台上下与右侧按钮区；信息像素严禁越出此框） */
export const SAFE = {
  x0: 110,
  x1: 879,
  y0: 250,
  y1: 1355,
};

/** 现场卡片内容尺寸（770:604 等比缩放）与边框 */
export const PH_W = 690;
export const PH_H = 541;
export const BORDER = 12;
export const CARD_C: [number, number] = [494, 930];

/** 右下橙圈人像圆心与直径 */
export const CIRC = { cx: 744, cy: 1204, d: 232 };

/** 卡片升降裁切窗口（仅在安全区垂直区间内出入） */
export const CLIP = { y0: 250, y1: 1355 };

export interface ThemeTokens {
  bg: string;
  accent: string;
  paper: string;
  text: string;
  muted: string;
  ink: string;
  inkMuted: string;
  /** 米白纸卡上的强调色（编号、勾选框、印章）；亮色强调（金黄、薄荷）放纸上太浅，单独给一个深色 */
  accentInk: string;
}

export const DEFAULT_THEME: ThemeTokens = {
  bg: '#0E1624',
  accent: '#FF6A2B',
  paper: '#F4F1EA',
  text: '#FFFFFF',
  muted: '#9AA4B6',
  ink: '#161C28',
  inkMuted: '#566070',
  accentInk: '#FF6A2B',
};

/** 内置配色：project.json 写 "theme": "scys" 即切换；也可写 {"preset": "scys", "accent": "#..."} 在预设上微调 */
export const THEME_PRESETS: Record<string, ThemeTokens> = {
  navy: DEFAULT_THEME,
  // 生财绿：墨绿 #105142 取自生财种草官中心官方配图（2026-11-25），金黄强调；纸卡上的强调色用墨绿
  scys: {
    bg: '#105142',
    accent: '#F2C14E',
    paper: '#F3F1E8',
    text: '#FFFFFF',
    muted: '#A8C9BC',
    ink: '#12302A',
    inkMuted: '#5A7369',
    accentInk: '#105142',
  },
};

export type ThemeInput =
  | string
  | (Partial<ThemeTokens> & { preset?: string })
  | null
  | undefined;

/** 把 project.json 里的 theme（预设名、覆盖对象或两者组合）解析成完整配色 */
export const resolveTheme = (input: ThemeInput): ThemeTokens => {
  if (!input) return DEFAULT_THEME;
  if (typeof input === 'string') return THEME_PRESETS[input] ?? DEFAULT_THEME;
  const { preset, ...over } = input;
  const base = (preset && THEME_PRESETS[preset]) || DEFAULT_THEME;
  const merged: ThemeTokens = { ...base, ...over };
  // 旧写法只改了 accent 时，纸卡强调色跟着变，保持旧片效果不变
  if (!over.accentInk && over.accent && !preset) merged.accentInk = over.accent;
  return merged;
};

export interface CardSpec {
  f0: number;
  f1: number;
  rot: number;
  enter: 'none' | 'stack' | 'rise';
  at?: number;
  exit?: 'drop';
  push?: [number, number];
  kind?: 'media' | 'note';
  cap?: string;
  /** 纸卡（kind === 'note'）字段 */
  head?: string;
  rows?: [string, string, string][];
  ticks?: number[];
  stamp?: number;
  stampText?: string;
}

export interface MarkSpec {
  k?: 'ring';
  f0: number;
  f1: number;
  b: Rect;
}

export interface BlockSpec {
  f0: number;
  f1: number;
  kind?: 'number' | 'goals' | 'headline';
  num?: string;
  size?: number;
  title: string;
  sub?: string;
  over?: string;
  static?: boolean;
  accent?: number;
}

export interface ChecklistSpec {
  f0: number;
  f1: number;
  items: string[];
}

export interface TabGroupSpec {
  f1: number;
  sq: number;
  fs: number;
  items: [number, string][];
  labels: [number, string][];
  hi: [number, number][];
}

export interface BeatSpec {
  kind: string;
  layout: string;
  from: number;
  to: number;
  sfx: [number, string][];
  hold?: boolean;
}

export interface Plan {
  /** 画面风格：缺省为深蓝橙杂志卡片（口播），"livecut" 为现场快剪（无口播、跟配乐卡点） */
  style?: string;
  fps: number;
  width: number;
  height: number;
  duration_frames: number;
  seriesTitle: string;
  badge?: string;
  defaultCap?: string;
  srcw: Rect;
  crop: (Rect | null)[];
  marks: MarkSpec[];
  beats: BeatSpec[];
  files: Record<string, string>;
  theme?: ThemeInput;
  /** 现场快剪的分段与素材（style === "livecut" 时才有） */
  lc?: LiveCutSpec;
  custom?: { id?: string; anchors?: Record<string, number>; [k: string]: unknown } | null;
  x_el?: boolean;
  hold?: [number, number][];
  bc: {
    total: number;
    cards: CardSpec[];
    sharp: [number, number][];
    holdFrame?: number | null;
    blocks: BlockSpec[];
    checks: ChecklistSpec[];
    tabs: TabGroupSpec[];
    chips: [number, string][];
  };
}

/** 现场快剪：一段素材在成片里的出现区间（帧号）和它的逐帧图目录 */
export interface LcMedia {
  id: string;
  /** 抽好的帧数；照片为 1 */
  n: number;
  /** 素材第一帧在成片里的帧号，逐帧图按 f - f0 取 */
  f0: number;
}

export interface LcText {
  /** 两行字：第 1 行白字，第 2 行强调色 */
  lines: string[];
  /** 每行出现的帧号 */
  at: number[];
}

export interface LcSegment {
  type: 'open' | 'card' | 'strips' | 'end';
  f0: number;
  f1: number;
  /** open：拼贴卡片（每张的砸入帧号）；card：轮切的多段素材；strips：横条；end：合影 */
  items: (LcMedia & { at: number; label?: string; no?: string })[];
  text?: LcText;
  title?: LcText;
  cap?: string;
  tag?: string;
  enter?: 'slide' | 'cut' | 'rise';
}

export interface LiveCutSpec {
  bpm: number;
  /** 每一拍的帧号 */
  grid: number[];
  header: string;
  segs: LcSegment[];
}

export interface CustomOverlayCtx {
  frame: number;
  fps: number;
  plan: Plan;
  theme: ThemeTokens;
  safe: typeof SAFE;
}

export const clamp = (t: number): number => Math.min(1, Math.max(0, t));
export const easeOut = (t: number): number => 1 - (1 - clamp(t)) ** 3;
export const easeIn = (t: number): number => clamp(t) ** 3;
export const easeInOut = (t: number): number => {
  const x = clamp(t);
  return x < 0.5 ? 4 * x * x * x : 1 - (-2 * x + 2) ** 3 / 2;
};
