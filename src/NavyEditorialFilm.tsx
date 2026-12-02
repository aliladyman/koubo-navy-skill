import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  AbsoluteFill,
  Composition,
  cancelRender,
  continueRender,
  delayRender,
  staticFile,
  useCurrentFrame,
} from 'remotion';
import {
  BORDER,
  CARD_C,
  CIRC,
  CLIP,
  PH_H,
  PH_W,
  SAFE,
  clamp,
  easeIn,
  easeInOut,
  easeOut,
  resolveTheme,
  type CardSpec,
  type Plan,
  type Rect,
  type ThemeTokens,
} from './model';
import { renderCustomOverlay } from './CustomOverlay';

const pad = (f: number): string => String(f).padStart(5, '0');
const abs = (x: number, y: number): React.CSSProperties => ({
  position: 'absolute',
  left: x,
  top: y,
});

export const hexToRgba = (hex: string, alpha: number): string => {
  const clean = hex.replace('#', '');
  if (clean.length !== 6) return `rgba(14,22,36,${alpha})`;
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  if ([r, g, b].some(Number.isNaN)) return `rgba(14,22,36,${alpha})`;
  return `rgba(${r},${g},${b},${alpha})`;
};

export const FONT_DISPLAY = '"NavyDisplay","NavyBold","PingFang SC",sans-serif';
export const FONT_BOLD = '"NavyBold","PingFang SC","Microsoft YaHei",sans-serif';

export const displayStyle = (
  size: number,
  color: string,
  ls = 0,
): React.CSSProperties => ({
  fontFamily: FONT_DISPLAY,
  fontWeight: 400,
  fontSize: size,
  lineHeight: 1,
  color,
  letterSpacing: ls,
  whiteSpace: 'nowrap',
});

export const boldStyle = (
  size: number,
  color: string,
  ls = 0,
): React.CSSProperties => ({
  fontFamily: FONT_BOLD,
  fontWeight: 700,
  fontSize: size,
  lineHeight: 1.05,
  color,
  letterSpacing: ls,
  whiteSpace: 'nowrap',
});

let fontPromise: Promise<unknown> | null = null;
export const loadFonts = (): Promise<unknown> => {
  if (fontPromise) return fontPromise;
  fontPromise = (async () => {
    const defs: [string, string, string][] = [
      ['NavyDisplay', 'fonts/smiley.otf', '400'],
      ['NavyBold', 'fonts/bold.otf', '700'],
      ['NavyBold', 'fonts/bold.otf', '400'],
    ];
    await Promise.all(
      defs.map(async ([fam, rel, wt]) => {
        try {
          const ff = new FontFace(fam, `url(${staticFile(rel)})`, {
            weight: wt,
            display: 'block',
          });
          const loaded = await ff.load();
          document.fonts.add(loaded);
        } catch {
          // 回退到样式声明中的 CSS @font-face 或系统字体
        }
      }),
    );
    await Promise.all([
      document.fonts.load('400 100px "NavyDisplay"', '0123456789稳').catch(() => []),
      document.fonts.load('700 48px "NavyBold"', '组局复盘重点步骤').catch(() => []),
    ]);
  })();
  return fontPromise;
};

export const FontStyleTag: React.FC = () => (
  <style>{`
@font-face {
  font-family: "NavyDisplay";
  src: url("${staticFile('fonts/smiley.otf')}") format("opentype");
  font-weight: 400;
  font-style: normal;
  font-display: block;
}
@font-face {
  font-family: "NavyBold";
  src: url("${staticFile('fonts/bold.otf')}") format("opentype");
  font-weight: 100 900;
  font-style: normal;
  font-display: block;
}
  `}</style>
);

type Pics = Record<string, HTMLImageElement>;

const inY = (d: number, dist = 26) => ({
  o: clamp((d + 1) / 5),
  y: (1 - easeOut((d + 1) / 8)) * dist,
});

const Tick: React.FC<{ s: number; c?: string }> = ({ s, c = '#FFFFFF' }) => (
  <svg width={s} height={s} viewBox="0 0 34 34">
    <path
      d="M7 18 L14 25 L28 9"
      fill="none"
      stroke={c}
      strokeWidth={5}
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

const Draw: React.FC<{
  img: HTMLImageElement;
  w: number;
  h: number;
  src?: Rect;
  blur?: number;
  style?: React.CSSProperties;
}> = ({ img, w, h, src, blur, style }) => {
  const r = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const canvas = r.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);
    ctx.imageSmoothingQuality = 'high';
    if (blur) ctx.filter = `blur(${blur}px)`;
    const [sx, sy, sw, sh] = src ?? [0, 0, img.naturalWidth, img.naturalHeight];
    ctx.drawImage(img, sx, sy, sw, sh, 0, 0, w, h);
  });
  return (
    <canvas
      ref={r}
      width={w}
      height={h}
      style={{ display: 'block', width: w, height: h, ...style }}
    />
  );
};

// 底图过渡：k=0 全虚深蓝底，k=1 人物清晰满屏
const sharpK = (sharp: [number, number][], f: number): number => {
  let k = 0;
  for (const [a, b] of sharp) {
    if (f >= a && f < b) {
      return a === 0 ? 1 : Math.max(k, easeInOut((f - a) / 14));
    }
    if (f >= b && f < b + 14) {
      k = Math.max(k, 1 - easeInOut((f - b) / 14));
    }
  }
  return k;
};

// 现场元素（右下橙圈、卡片出处）在满屏段淡出，回到现场段等虚完再弹出
const bVis = (sharp: [number, number][], f: number): { o: number; s: number } => {
  for (const [a, b] of sharp) {
    if (f >= a && f < a + 8) {
      return { o: 1 - (f - a) / 8, s: 1 - 0.15 * easeIn((f - a) / 8) };
    }
    if (f >= a + 8 && f < b + 14) {
      return { o: 0, s: 1 };
    }
    if (f >= b + 14 && f < b + 22) {
      const d = f - b - 14;
      return {
        o: clamp((d + 1) / 3),
        s: 1 + 0.06 * (1 - easeOut(d / 7)) - 0.06 * (1 - clamp(d / 2)),
      };
    }
  }
  return { o: 1, s: 1 };
};

const Backdrop: React.FC<{ img: HTMLImageElement; k: number; bg: string }> = ({
  img,
  k,
  bg,
}) => (
  <>
    {k < 1 && (
      <Draw
        img={img}
        w={270}
        h={480}
        blur={6}
        style={{
          position: 'absolute',
          left: 0,
          top: 0,
          width: 1080,
          height: 1920,
          transform: 'scale(1.06)',
        }}
      />
    )}
    {k > 0 && (
      <div style={{ position: 'absolute', inset: 0, opacity: k }}>
        <Draw img={img} w={1080} h={1920} />
      </div>
    )}
    {k < 1 && (
      <div
        style={{
          position: 'absolute',
          inset: 0,
          opacity: 1 - k,
          background: `linear-gradient(180deg, ${hexToRgba(bg, 0.93)} 0%, ${hexToRgba(bg, 0.62)} 24%, ${hexToRgba(bg, 0.62)} 66%, ${hexToRgba(bg, 0.9)} 90%)`,
        }}
      />
    )}
  </>
);

interface CardState {
  recF: number;
  rot: number;
  s: number;
  ty: number;
  o: number;
  c: CardSpec;
}

const cardState = (
  cards: CardSpec[],
  f: number,
): { cur: CardState | null; prev: CardState | null } => {
  let cur: CardState | null = null;
  let prev: CardState | null = null;
  const rest = (c: CardSpec, g: number) => ({
    rot: c.rot,
    s: c.push
      ? 1 + 0.028 * easeInOut((g - c.push[0]) / Math.max(1, c.push[1] - c.push[0]))
      : 1,
  });

  cards.forEach((c, i) => {
    const drop = c.exit === 'drop' ? 10 : 0;
    if (f < c.f0 || f >= c.f1 + drop) return;
    const r = rest(c, f);
    let { rot, s } = r;
    let ty = 0;
    let o = 1;

    if (c.enter === 'stack') {
      const d = f - c.f0;
      s *= 1.03 - 0.03 * easeOut(d / 8);
      rot -= Math.sign(c.rot || 1) * 3 * (1 - easeOut(d / 8));
      o = clamp((d + 1) / 4);
      if (d < 16 && i > 0) {
        const p = cards[i - 1];
        if (p && p.kind !== 'note') {
          const pr = rest(p, Math.max(p.f0, c.f0 - 1));
          prev = {
            recF: Math.max(p.f0, c.f0 - 1),
            rot: pr.rot,
            s: pr.s,
            ty: 0,
            o: 1 - clamp((d - 8) / 8),
            c: p,
          };
        }
      }
    }
    if (c.enter === 'rise') {
      const at = c.at ?? c.f0 + 6;
      ty = (1 - easeOut((f - at) / 12)) * 1000;
    }
    if (f >= c.f1) {
      const e = (f - c.f1) / 10;
      ty = easeIn(e) * 1100;
      rot -= 4 * easeIn(e);
    }
    cur = { recF: Math.min(f, Math.max(c.f0, c.f1 - 1)), rot, s, ty, o, c };
  });

  return { cur, prev };
};

const Marks: React.FC<{ plan: Plan; f: number; T: ThemeTokens }> = ({
  plan,
  f,
  T,
}) => {
  const c = plan.crop[f];
  if (!c) return null;
  const k = PH_W / c[2];
  return (
    <>
      {(plan.marks ?? [])
        .filter((m) => f >= m.f0 && f < m.f1)
        .map((m, i) => {
          const d = f - m.f0;
          const b = m.b;
          return (
            <div
              key={i}
              style={{
                ...abs((b[0] - c[0]) * k, (b[1] - c[1]) * k),
                width: (b[2] - b[0]) * k,
                height: (b[3] - b[1]) * k,
                boxSizing: 'border-box',
                border: `7px solid ${T.accent}`,
                borderRadius: 12,
                opacity: clamp((d + 1) / 3),
                transform: `scale(${1 + 0.08 * (1 - easeOut(d / 6))})`,
              }}
            />
          );
        })}
    </>
  );
};

const Note: React.FC<{ n: CardSpec; f: number; T: ThemeTokens }> = ({
  n,
  f,
  T,
}) => {
  const ticks = n.ticks ?? [];
  const rows = n.rows ?? [];
  const stampFrame = n.stamp ?? 10 ** 8;
  const st = f - stampFrame;
  const stampText = n.stampText ?? '稳';

  return (
    <div style={{ ...abs(BORDER, BORDER), width: PH_W, height: PH_H }}>
      <div style={{ ...abs(40, 36), ...boldStyle(30, T.inkMuted, 3) }}>
        {n.head ?? '核心总结'}
      </div>
      <div
        style={{
          ...abs(40, 86),
          width: PH_W - 80,
          height: 2,
          background: 'rgba(22,28,40,.18)',
        }}
      />
      {rows.map(([no, t, d], i) => {
        const tickAt = ticks[i] ?? 10 ** 8;
        const tk = f - tickAt;
        const on = tk >= 0;
        return (
          <div
            key={i}
            style={{
              ...abs(40, 120 + i * 134),
              width: PH_W - 80,
              display: 'flex',
              gap: 20,
              alignItems: 'flex-start',
            }}
          >
            <div
              style={{
                width: 48,
                height: 48,
                flexShrink: 0,
                marginTop: 2,
                borderRadius: 8,
                boxSizing: 'border-box',
                border: `4px solid ${on ? T.accentInk : T.ink}`,
                background: on ? T.accentInk : 'transparent',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                transform: `scale(${on ? 1 + 0.25 * (1 - easeOut(tk / 6)) : 1})`,
              }}
            >
              {on && <Tick s={36} c={T.text} />}
            </div>
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 10,
                minWidth: 0,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 14 }}>
                <span style={displayStyle(34, T.accentInk)}>{no}</span>
                <span style={boldStyle(40, T.ink, 1)}>{t}</span>
              </div>
              <span
                style={{
                  ...boldStyle(25, T.inkMuted, 0.5),
                  whiteSpace: 'normal',
                  lineHeight: 1.28,
                }}
              >
                {d}
              </span>
            </div>
          </div>
        );
      })}
      {st >= 0 && (
        <div
          style={{
            ...abs(PH_W - 186, 18),
            width: 146,
            height: 146,
            borderRadius: '50%',
            boxSizing: 'border-box',
            border: `7px solid ${T.accentInk}`,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            opacity: clamp((st + 1) / 3) * 0.92,
            transform: `rotate(-14deg) scale(${1 + 0.55 * (1 - easeOut(st / 6))})`,
          }}
        >
          <span style={displayStyle(88, T.accentInk)}>{stampText}</span>
        </div>
      )}
    </div>
  );
};

const Card: React.FC<{
  c: CardState;
  img?: HTMLImageElement;
  plan: Plan;
  f: number;
  T: ThemeTokens;
}> = ({ c, img, plan, f, T }) => {
  const W = PH_W + 2 * BORDER;
  const H = PH_H + 2 * BORDER;
  return (
    <div
      style={{
        ...abs(CARD_C[0] - W / 2, CARD_C[1] - CLIP.y0 - H / 2),
        width: W,
        height: H,
        background: T.paper,
        borderRadius: 10,
        boxShadow:
          '0 26px 60px rgba(0,0,0,.55), 0 6px 16px rgba(0,0,0,.35)',
        opacity: c.o,
        transform: `translateY(${c.ty}px) rotate(${c.rot}deg) scale(${c.s})`,
      }}
    >
      {c.c.kind === 'note' ? (
        <Note n={c.c} f={f} T={T} />
      ) : (
        <div
          style={{
            ...abs(BORDER, BORDER),
            width: PH_W,
            height: PH_H,
            overflow: 'hidden',
            borderRadius: 4,
            background: T.bg,
          }}
        >
          {img && <Draw img={img} w={PH_W} h={PH_H} />}
          {f >= 0 && <Marks plan={plan} f={f} T={T} />}
        </div>
      )}
    </div>
  );
};

const Circle: React.FC<{
  vis: { o: number; s: number };
  img: HTMLImageElement;
  srcw: Rect;
  T: ThemeTokens;
}> = ({ vis, img, srcw, T }) => {
  if (vis.o <= 0) return null;
  const { cx, cy, d } = CIRC;
  const R = 6;
  const G = 4;
  const full = d + 2 * (R + G);
  return (
    <div
      style={{
        ...abs(cx - full / 2, cy - full / 2),
        width: full,
        height: full,
        borderRadius: '50%',
        background: T.accent,
        boxShadow: '0 12px 30px rgba(0,0,0,.5)',
        opacity: vis.o,
        transform: `scale(${vis.s})`,
      }}
    >
      <div
        style={{
          ...abs(R, R),
          width: d + 2 * G,
          height: d + 2 * G,
          borderRadius: '50%',
          background: T.bg,
        }}
      />
      <div
        style={{
          ...abs(R + G, R + G),
          width: d,
          height: d,
          borderRadius: '50%',
          overflow: 'hidden',
        }}
      >
        <Draw img={img} w={d} h={d} src={srcw} />
      </div>
    </div>
  );
};

const NumberBlock: React.FC<{
  blocks: Plan['bc']['blocks'];
  f: number;
  T: ThemeTokens;
}> = ({ blocks, f, T }) => {
  const b = blocks.find((item) => f >= item.f0 && f < item.f1);
  if (!b) return null;

  const e = b.static ? { o: 1, y: 0 } : inY(f - b.f0, 30);
  const out = clamp((f - (b.f1 - 6)) / 6);
  const op = e.o * (1 - out);
  const ty = e.y - out * 14;

  if (b.kind === 'goals') {
    return (
      <div
        key="goals"
        style={{
          ...abs(118, 412),
          maxWidth: SAFE.x1 - 118,
          display: 'flex',
          alignItems: 'center',
          gap: 18,
          opacity: op,
          transform: `translateY(${ty}px)`,
        }}
      >
        {[1, 2].map((i) => {
          const d = f - b.f0 - (i - 1) * 4;
          return (
            <div
              key={i}
              style={{
                position: 'relative',
                width: 132,
                height: 132,
                flexShrink: 0,
                borderRadius: 24,
                boxSizing: 'border-box',
                border: `6px solid ${T.text}`,
                background: T.accent,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                boxShadow: '0 12px 28px rgba(0,0,0,.35)',
                opacity: clamp((d + 1) / 3),
                transform: `scale(${1 + 0.1 * (1 - easeOut(d / 7))})`,
              }}
            >
              <span style={{ ...displayStyle(88, T.text), lineHeight: 0.9 }}>
                {i}
              </span>
              <div
                style={{
                  ...abs(80, 80),
                  width: 52,
                  height: 52,
                  borderRadius: '50%',
                  background: T.bg,
                  border: `4px solid ${T.text}`,
                  boxSizing: 'border-box',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <Tick s={30} c={T.accent} />
              </div>
            </div>
          );
        })}
        <span style={{ ...displayStyle(82, T.text, 2), marginLeft: 6 }}>
          {b.title}
        </span>
      </div>
    );
  }

  const ul = b.accent != null ? easeOut((f - b.accent) / 10) : 0;
  if (b.kind === 'headline') {
    const tFs = b.title.length > 7 ? 74 : 88;
    return (
      <div
        key={b.f0}
        style={{
          ...abs(114, 376),
          maxWidth: SAFE.x1 - 114,
          display: 'flex',
          flexDirection: 'column',
          gap: 14,
          opacity: op,
          transform: `translateY(${ty}px)`,
        }}
      >
        {b.over && <span style={boldStyle(30, T.muted, 2)}>{b.over}</span>}
        <span style={{ ...displayStyle(tFs, T.text, 2), position: 'relative' }}>
          {b.title}
          {ul > 0 && (
            <div
              style={{
                position: 'absolute',
                left: 0,
                bottom: -14,
                height: 7,
                width: `${ul * 100}%`,
                background: T.accent,
              }}
            />
          )}
        </span>
        {b.sub && <span style={boldStyle(36, T.accent, 1)}>{b.sub}</span>}
      </div>
    );
  }

  const pop =
    b.accent != null && f >= b.accent
      ? 1 + 0.12 * Math.sin(clamp((f - b.accent) / 9) * Math.PI)
      : 1;
  const numSize = b.size ?? 210;
  const titleFs = b.title.length > 5 ? 74 : 90;

  return (
    <div
      key={b.f0}
      style={{
        ...abs(112, 372),
        maxWidth: SAFE.x1 - 112,
        display: 'flex',
        alignItems: 'flex-end',
        gap: 22,
        opacity: op,
        transform: `translateY(${ty}px)`,
      }}
    >
      {b.num && (
        <span
          style={{
            ...displayStyle(numSize, T.accent),
            lineHeight: 0.84,
            display: 'inline-block',
            transform: `scale(${pop})`,
            transformOrigin: 'left bottom',
          }}
        >
          {b.num}
        </span>
      )}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16, paddingBottom: 4 }}>
        {b.over && <span style={boldStyle(30, T.muted, 2)}>{b.over}</span>}
        <span style={{ ...displayStyle(titleFs, T.text, 2), position: 'relative' }}>
          {b.title}
          {ul > 0 && (
            <div
              style={{
                position: 'absolute',
                left: 0,
                bottom: -14,
                height: 7,
                width: `${ul * 100}%`,
                background: T.accent,
              }}
            />
          )}
        </span>
      </div>
    </div>
  );
};

const Checklist: React.FC<{
  checks: Plan['bc']['checks'];
  f: number;
  T: ThemeTokens;
}> = ({ checks, f, T }) => {
  const ck = checks.find((c) => f >= c.f0 - 1 && f < c.f1);
  if (!ck) return null;
  const out = clamp((f - (ck.f1 - 6)) / 6);
  return (
    <>
      {ck.items.map((s, i) => {
        const at = ck.f0 + i * 6;
        if (f < at - 1) return null;
        const e = inY(f - at, 16);
        return (
          <div
            key={i}
            style={{
              ...abs(612, 400 + i * 62),
              width: 264,
              height: 54,
              boxSizing: 'border-box',
              display: 'flex',
              alignItems: 'center',
              gap: 12,
              padding: '0 14px',
              background: 'rgba(255,255,255,.08)',
              border: '1px solid rgba(255,255,255,.16)',
              borderLeft: `4px solid ${T.accent}`,
              borderRadius: 4,
              opacity: e.o * (1 - out),
              transform: `translateY(${e.y}px)`,
            }}
          >
            <span style={displayStyle(28, T.accent)}>
              {String(i + 1).padStart(2, '0')}
            </span>
            <span style={boldStyle(28, T.text, 1)}>{s}</span>
          </div>
        );
      })}
    </>
  );
};

const Tabs: React.FC<{
  tabs: Plan['bc']['tabs'];
  f: number;
  T: ThemeTokens;
}> = ({ tabs, f, T }) => {
  const g = tabs.find(
    (t) => t.items.length > 0 && f >= t.items[0][0] - 1 && f < t.f1,
  );
  if (!g) return null;
  const out = clamp((f - (g.f1 - 6)) / 6);
  const hi = g.hi.filter((h) => f >= h[0]).pop();
  const lab = g.labels.filter((l) => f >= l[0]).pop();
  const sq = g.sq;

  return (
    <div
      style={{
        ...abs(128, 440),
        maxWidth: SAFE.x1 - 128,
        display: 'flex',
        alignItems: 'center',
        gap: 14,
        opacity: 1 - out,
      }}
    >
      {g.items.map(([at, t], i) => {
        const d = f - at;
        if (d < -1) return <div key={i} style={{ width: sq, flexShrink: 0 }} />;
        const on = !hi || hi[1] === i;
        const s =
          (1 + 0.12 * (1 - easeOut(d / 7))) *
          (hi && hi[1] === i
            ? 1 + 0.1 * Math.sin(clamp((f - hi[0]) / 9) * Math.PI)
            : 1);
        return (
          <div
            key={i}
            style={{
              width: sq,
              height: sq,
              flexShrink: 0,
              borderRadius: sq * 0.18,
              boxSizing: 'border-box',
              border: `6px solid ${T.text}`,
              background: on ? T.accent : T.bg,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 12px 28px rgba(0,0,0,.35)',
              opacity: clamp((d + 1) / 3) * (on ? 1 : 0.85),
              transform: `scale(${s})`,
            }}
          >
            <span style={{ ...displayStyle(Math.round(sq * 0.62), T.text), lineHeight: 0.9 }}>
              {t}
            </span>
          </div>
        );
      })}
      {lab && (() => {
        const e = inY(f - lab[0], 18);
        return (
          <div
            key={lab[1]}
            style={{
              height: Math.round(sq * 0.8),
              padding: '0 26px',
              background: hexToRgba(T.bg, 0.9),
              borderRadius: 16,
              display: 'flex',
              alignItems: 'center',
              boxShadow: '0 12px 28px rgba(0,0,0,.3)',
              opacity: e.o,
              transform: `translateY(${e.y}px)`,
            }}
          >
            <span style={displayStyle(g.fs, T.text, 2)}>{lab[1]}</span>
          </div>
        );
      })()}
    </div>
  );
};

const TopBar: React.FC<{
  seriesTitle: string;
  chips: [number, string][];
  total: number;
  f: number;
  T: ThemeTokens;
}> = ({ seriesTitle, chips, total, f, T }) => {
  const ch = chips.filter((c) => f >= c[0]).pop() ?? [0, seriesTitle];
  const e = inY(f - ch[0], 10);
  const BAR_W = 769;
  return (
    <div
      style={{
        ...abs(110, 254),
        width: BAR_W,
        height: 62,
        boxSizing: 'border-box',
        background: hexToRgba(T.bg, 0.86),
        borderRadius: 14,
        display: 'flex',
        alignItems: 'center',
        gap: 12,
        padding: '0 18px',
        overflow: 'hidden',
      }}
    >
      <div style={{ width: 16, height: 16, background: T.accent, flexShrink: 0 }} />
      <span style={boldStyle(32, T.text, 2)}>{seriesTitle}</span>
      <div style={{ flex: 1 }} />
      <span
        key={ch[1]}
        style={{
          ...boldStyle(25, T.text, 1),
          padding: '7px 14px',
          background: T.accent,
          borderRadius: 6,
          opacity: ch[0] === 0 ? 1 : e.o,
          transform: `translateY(${ch[0] === 0 ? 0 : e.y}px)`,
        }}
      >
        {ch[1]}
      </span>
      <div
        style={{
          position: 'absolute',
          left: 0,
          bottom: 0,
          height: 4,
          width: Math.min(BAR_W, (BAR_W * f) / Math.max(1, total)),
          background: T.accent,
        }}
      />
    </div>
  );
};

export const EventBadge: React.FC<{
  text: string;
  T: ThemeTokens;
}> = ({ text, T }) => {
  const fs = text.length > 15 ? 24 : text.length > 12 ? 26 : 28;
  return (
    <div
      style={{
        ...abs(114, 258),
        maxWidth: SAFE.x1 - 114,
        height: 56,
        boxSizing: 'border-box',
        display: 'inline-flex',
        alignItems: 'center',
        gap: 10,
        padding: '0 22px',
        background: hexToRgba(T.bg, 0.88),
        border: '1.5px solid rgba(255,255,255,0.22)',
        borderLeft: `5px solid ${T.accent}`,
        borderRadius: 8,
        boxShadow: '0 8px 20px rgba(0,0,0,0.38)',
        overflow: 'hidden',
      }}
    >
      <span
        style={{
          ...boldStyle(fs, T.text, 1.5),
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}
      >
        {text}
      </span>
    </div>
  );
};

export const Film: React.FC<{ plan: Plan }> = ({ plan }) => {
  const frame = useCurrentFrame();
  return (
    <>
      <FontStyleTag />
      <Frame key={frame} plan={plan} f={frame} />
    </>
  );
};

const Frame: React.FC<{ plan: Plan; f: number }> = ({ plan, f }) => {
  const T: ThemeTokens = resolveTheme(plan.theme);
  const X = plan.bc;
  const el = !!plan.x_el;
  const cs = cardState(X.cards, f);
  const baseIdx =
    X.holdFrame != null && f >= X.holdFrame ? X.holdFrame : f;

  const u: Record<string, string> = {
    base: staticFile(`frames/f${pad(baseIdx)}.jpg`),
  };
  if (cs.cur && cs.cur.c.kind !== 'note') {
    u.rec = staticFile(`assets/rec/f${pad(cs.cur.recF)}.jpg`);
  }
  if (cs.prev && cs.prev.c.kind !== 'note') {
    u.prev = staticFile(`assets/rec/f${pad(cs.prev.recF)}.jpg`);
  }

  const [handle] = useState(() => delayRender('navy-frame'));
  const [pics, setPics] = useState<Pics | null>(null);

  useEffect(() => {
    Promise.all([
      Promise.all(
        Object.entries(u).map(async ([key, src]) => {
          const im = new Image();
          im.src = src;
          await im.decode();
          return [key, im] as const;
        }),
      ),
      loadFonts(),
    ])
      .then(([list]) => setPics(Object.fromEntries(list)))
      .catch(cancelRender);
  }, []);

  useEffect(() => {
    if (!pics) return;
    let done = false;
    const go = () => {
      if (!done) {
        done = true;
        continueRender(handle);
      }
    };
    requestAnimationFrame(() => requestAnimationFrame(go));
    const tm = setTimeout(go, 250);
    return () => clearTimeout(tm);
  }, [pics]);

  if (!pics) return null;

  const k = sharpK(X.sharp, f);
  const vis = bVis(X.sharp, f);
  const hideCircle = X.holdFrame != null && f >= X.holdFrame;

  return (
    <AbsoluteFill style={{ backgroundColor: el ? '#000000' : T.bg, overflow: 'hidden' }}>
      {!el && <Backdrop img={pics.base} k={k} bg={T.bg} />}
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: CLIP.y0,
          width: 1080,
          height: CLIP.y1 - CLIP.y0,
          overflow: 'hidden',
        }}
      >
        {cs.prev && (
          <Card c={cs.prev} img={pics.prev} plan={plan} f={-1} T={T} />
        )}
        {cs.cur && <Card c={cs.cur} img={pics.rec} plan={plan} f={f} T={T} />}
      </div>
      {cs.cur && cs.cur.c.kind !== 'note' && vis.o > 0 && (cs.cur.c.cap ?? plan.defaultCap) && (
        <div
          style={{
            ...abs(122, 1238),
            maxWidth: 480,
            overflow: 'hidden',
            ...boldStyle(26, T.muted, 1),
            opacity: vis.o,
          }}
        >
          {cs.cur.c.cap ?? plan.defaultCap}
        </div>
      )}
      {renderCustomOverlay({ frame: f, fps: plan.fps, plan, theme: T, safe: SAFE })}
      <Circle
        vis={hideCircle ? { o: 0, s: 1 } : vis}
        img={pics.base}
        srcw={plan.srcw}
        T={T}
      />
      <NumberBlock blocks={X.blocks} f={f} T={T} />
      <Checklist checks={X.checks} f={f} T={T} />
      <Tabs tabs={X.tabs} f={f} T={T} />
      {plan.badge ? (
        <EventBadge text={plan.badge} T={T} />
      ) : (
        <TopBar
          seriesTitle={plan.seriesTitle}
          chips={X.chips}
          total={X.total}
          f={f}
          T={T}
        />
      )}
    </AbsoluteFill>
  );
};

export const Root: React.FC = () => (
  <Composition
    id="NavyEditorial"
    component={Film as unknown as React.FC<Record<string, unknown>>}
    width={1080}
    height={1920}
    fps={30}
    durationInFrames={300}
    calculateMetadata={({ props }: { props: { plan?: Plan } }) => ({
      durationInFrames: props?.plan?.duration_frames ?? 300,
      fps: props?.plan?.fps ?? 30,
      width: props?.plan?.width ?? 1080,
      height: props?.plan?.height ?? 1920,
    })}
    defaultProps={{ plan: null as unknown as Plan }}
  />
);
