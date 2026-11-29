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
}

export const DEFAULT_THEME: ThemeTokens = {
  bg: '#0E1624',
  accent: '#FF6A2B',
  paper: '#F4F1EA',
  text: '#FFFFFF',
  muted: '#9AA4B6',
  ink: '#161C28',
  inkMuted: '#566070',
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
  fps: number;
  width: number;
  height: number;
  duration_frames: number;
  seriesTitle: string;
  defaultCap?: string;
  srcw: Rect;
  crop: (Rect | null)[];
  marks: MarkSpec[];
  beats: BeatSpec[];
  files: Record<string, string>;
  theme?: Partial<ThemeTokens>;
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
