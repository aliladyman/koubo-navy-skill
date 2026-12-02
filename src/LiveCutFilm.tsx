/**
 * 现场快剪风格（style: "livecut"）：没有口播，全片跟配乐卡点。
 * 样板取自「生财有术线下见」MV 的实拍段：开头四拍拼贴砸入、带取景角标的实拍大卡＋两行关键词、
 * 累积横条、合影收尾。所有信息元素都限制在安全区 x 110..879、y 250..1355 内，
 * 动画只用缩放、透明度和安全区内的揭开，不让元素滑出安全区。
 */
import React, { useEffect, useState } from 'react';
import {
  AbsoluteFill,
  cancelRender,
  continueRender,
  delayRender,
  staticFile,
} from 'remotion';
import {
  SAFE,
  clamp,
  easeOut,
  resolveTheme,
  type LcMedia,
  type LcSegment,
  type LcText,
  type Plan,
  type ThemeTokens,
} from './model';
import {
  EventBadge,
  FontStyleTag,
  boldStyle,
  displayStyle,
  hexToRgba,
  loadFonts,
} from './NavyEditorialFilm';

const pad = (f: number): string => String(f).padStart(5, '0');
const CX = (SAFE.x0 + SAFE.x1) / 2; // 494.5
const EXIT = 8; // 上一段在下一段开头还留几帧做退场

/** 实拍大卡：690×900，角标在卡外 14px */
const CARD = { x: 150, y: 376, w: 690, h: 900 };
/** 合影卡：横 4:3 */
const ENDC = { x: 145, y: 392, w: 700, h: 525 };
/** 开头拼贴：每张 340×425，砸入时最大放大 1.12，位置已按安全区留边算过 */
const OPEN_W = 340;
const OPEN_H = 425;
const OPEN_POS: [number, number, number][] = [
  [350, 540, -6],
  [640, 590, 5],
  [372, 852, 4],
  [628, 890, -3],
];
/** 横条：700×200 */
const STRIP = { x: 145, y0: 470, w: 700, h: 200, gap: 28 };

type Pics = Record<string, HTMLImageElement>;

const mediaSrc = (m: LcMedia, f: number): string =>
  staticFile(`assets/lc/${m.id}/f${pad(Math.min(m.n - 1, Math.max(0, f - m.f0)))}.jpg`);

/** 估算一行字的宽度（em），中文按 1、英文数字按 0.56 */
const emWidth = (s: string): number =>
  [...s].reduce((a, ch) => a + (/[\u0000-ÿ]/.test(ch) ? 0.56 : 1), 0);

const fitSize = (s: string, base: number, maxW: number): number =>
  Math.max(24, Math.min(base, Math.floor(maxW / Math.max(1, emWidth(s)))));

const pop = (d: number, dur = 7) => ({
  o: clamp((d + 1) / 4),
  s: 1 + 0.14 * (1 - easeOut((d + 1) / dur)),
  y: (1 - easeOut((d + 1) / dur)) * 22,
});

/** 当前段 + 退场中的上一段 */
const activeSegs = (segs: LcSegment[], f: number) => {
  let cur = segs.length - 1;
  for (let i = 0; i < segs.length; i++) {
    if (f >= segs[i].f0 && f < segs[i].f1) {
      cur = i;
      break;
    }
  }
  const s = segs[cur];
  const prev =
    cur > 0 && f - s.f0 < EXIT && s.enter !== 'cut' ? segs[cur - 1] : null;
  return { cur: s, prev };
};

/** 段里此刻在画面上的素材 */
const visibleItems = (seg: LcSegment, f: number) => {
  if (seg.type === 'card') {
    let it = seg.items[0];
    for (const x of seg.items) if (f >= x.at) it = x;
    return [it];
  }
  if (seg.type === 'end') return seg.items.slice(0, 1);
  return seg.items.filter((x) => f >= x.at);
};

const Brackets: React.FC<{ w: number; h: number; c: string; o?: number }> = ({
  w,
  h,
  c,
  o = 1,
}) => {
  const L = 54;
  const t = 5;
  const off = -14;
  const corner = (x: number, y: number, sx: number, sy: number) => (
    <div
      style={{
        position: 'absolute',
        left: x,
        top: y,
        width: L,
        height: L,
        borderLeft: sx > 0 ? `${t}px solid ${c}` : undefined,
        borderRight: sx < 0 ? `${t}px solid ${c}` : undefined,
        borderTop: sy > 0 ? `${t}px solid ${c}` : undefined,
        borderBottom: sy < 0 ? `${t}px solid ${c}` : undefined,
        opacity: o,
      }}
    />
  );
  return (
    <>
      {corner(off, off, 1, 1)}
      {corner(w - L - off, off, -1, 1)}
      {corner(off, h - L - off, 1, -1)}
      {corner(w - L - off, h - L - off, -1, -1)}
    </>
  );
};

const Tag: React.FC<{ text: string; T: ThemeTokens }> = ({ text, T }) => (
  <div
    style={{
      position: 'absolute',
      left: 22,
      top: 22,
      padding: '6px 14px',
      borderRadius: 8,
      background: T.accent,
      ...boldStyle(24, T.ink, 2),
    }}
  >
    {text}
  </div>
);

/** 卡片里的两行关键词：第 1 行白字、第 2 行强调色，各自按出现帧号弹出 */
const CardText: React.FC<{ text: LcText; f: number; T: ThemeTokens; w: number; h: number }> = ({
  text,
  f,
  T,
  w,
  h,
}) => {
  const lines = text.lines.slice(0, 2);
  const maxW = w - 96;
  return (
    <>
      {lines.map((ln, i) => {
        const d = f - (text.at[i] ?? text.at[0] ?? 0);
        if (d < 0) return null;
        const p = pop(d, 6);
        const fs = fitSize(ln, 66, maxW - 40);
        const color = i === 0 ? T.text : T.accent;
        return (
          <div
            key={i}
            style={{
              position: 'absolute',
              left: 36,
              top: h - (lines.length - i) * 92 - 44,
              display: 'flex',
              alignItems: 'center',
              gap: 14,
              opacity: p.o,
              transform: `translateY(${p.y}px)`,
            }}
          >
            <div
              style={{
                width: 10,
                height: fs * 0.9,
                borderRadius: 3,
                background: i === 0 ? T.text : T.accent,
                flexShrink: 0,
              }}
            />
            <span
              style={{
                ...boldStyle(fs, color, 1),
                textShadow: '0 4px 16px rgba(0,0,0,.55)',
                maxWidth: maxW,
                overflow: 'hidden',
              }}
            >
              {ln}
            </span>
          </div>
        );
      })}
    </>
  );
};

/** 居中大标题（开头和片尾）：第 1 行白、第 2 行强调色 */
const Title: React.FC<{
  title: LcText;
  f: number;
  T: ThemeTokens;
  y: number;
  sizes?: [number, number];
}> = ({ title, f, T, y, sizes = [112, 96] }) => {
  let top = y;
  return (
    <>
      {title.lines.slice(0, 2).map((ln, i) => {
        const d = f - (title.at[i] ?? title.at[0] ?? 0);
        const fs = fitSize(ln, sizes[i] ?? 80, SAFE.x1 - SAFE.x0 - 30);
        const myTop = top;
        top += fs + 22;
        if (d < 0) return null;
        const p = pop(d, 8);
        return (
          <div
            key={i}
            style={{
              position: 'absolute',
              left: SAFE.x0 + 4,
              top: myTop,
              width: SAFE.x1 - SAFE.x0 - 8,
              textAlign: 'center',
              opacity: p.o,
              transform: `translateY(${p.y}px) scale(${p.s})`,
              ...displayStyle(fs, i === 0 ? T.text : T.accent, 2),
              textShadow: '0 6px 24px rgba(0,0,0,.45)',
              overflow: 'hidden',
            }}
          >
            {ln}
          </div>
        );
      })}
    </>
  );
};

const MediaImg: React.FC<{ img?: HTMLImageElement; w: number; h: number; zoom: number }> = ({
  img,
  w,
  h,
  zoom,
}) =>
  img ? (
    <img
      src={img.src}
      style={{
        position: 'absolute',
        left: 0,
        top: 0,
        width: w,
        height: h,
        objectFit: 'cover',
        transform: `scale(${zoom})`,
        transformOrigin: '50% 50%',
      }}
    />
  ) : (
    <div style={{ position: 'absolute', inset: 0, background: '#222' }} />
  );

/** 开头拼贴：每拍砸进一张，最后出标题 */
const OpenSeg: React.FC<{ seg: LcSegment; f: number; pics: Pics; T: ThemeTokens; exitK: number }> = ({
  seg,
  f,
  pics,
  T,
  exitK,
}) => {
  // 每次砸入时整组轻震 6 帧（幅度 ≤ 8px，已在位置里留边）
  let shake = 0;
  for (const it of seg.items) {
    const d = f - it.at;
    if (d >= 0 && d < 6) shake = Math.sin(d * 2.6) * 8 * (1 - d / 6);
  }
  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        opacity: 1 - exitK,
        transform: `translate(${shake}px, ${shake * 0.5}px) scale(${1 - 0.06 * exitK})`,
        transformOrigin: `${CX}px 800px`,
      }}
    >
      {seg.items.map((it, i) => {
        const d = f - it.at;
        if (d < 0) return null;
        const [cx, cy, rot] = OPEN_POS[i % OPEN_POS.length];
        const k = easeOut((d + 1) / 7);
        const sc = 1.12 - 0.12 * k;
        const r = rot + 5 * (1 - k) * (i % 2 ? -1 : 1);
        return (
          <div
            key={it.id}
            style={{
              position: 'absolute',
              left: cx - OPEN_W / 2,
              top: cy - OPEN_H / 2,
              width: OPEN_W,
              height: OPEN_H,
              borderRadius: 14,
              overflow: 'hidden',
              border: `6px solid ${T.paper}`,
              boxSizing: 'border-box',
              boxShadow: '0 18px 40px rgba(0,0,0,.45)',
              opacity: clamp((d + 1) / 3),
              transform: `rotate(${r}deg) scale(${sc})`,
            }}
          >
            <MediaImg img={pics[it.id]} w={OPEN_W - 12} h={OPEN_H - 12} zoom={1} />
            {/* 砸入瞬间的轻闪，分 4 帧淡掉，不做单帧亮度尖峰 */}
            {d < 4 && (
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  background: '#FFFFFF',
                  opacity: 0.35 * (1 - d / 4),
                }}
              />
            )}
          </div>
        );
      })}
      {seg.title && <Title title={seg.title} f={f} T={T} y={1158} sizes={[104, 52]} />}
    </div>
  );
};

/** 实拍大卡：一张或多张素材按拍轮切，两行关键词 */
const CardSeg: React.FC<{ seg: LcSegment; f: number; pics: Pics; T: ThemeTokens; exitK: number }> = ({
  seg,
  f,
  pics,
  T,
  exitK,
}) => {
  const it = visibleItems(seg, f)[0];
  const dEnter = f - seg.f0;
  const dItem = f - it.at;
  let ty = 0;
  let sc = 1;
  let o = 1;
  if (seg.enter === 'rise') {
    ty = (1 - easeOut((dEnter + 1) / 10)) * 980;
  } else {
    // 硬切：进来时轻微放大回弹
    sc = 1 + 0.045 * (1 - easeOut((dItem + 1) / 6));
  }
  if (exitK > 0) {
    o = 1 - exitK;
    sc *= 1 + 0.04 * exitK;
  }
  const span = Math.max(1, (seg.items.find((x) => x.at > it.at)?.at ?? seg.f1) - it.at);
  const zoom = 1 + 0.07 * clamp(dItem / span);
  return (
    <div
      style={{
        position: 'absolute',
        left: CARD.x,
        top: CARD.y,
        width: CARD.w,
        height: CARD.h,
        opacity: o,
        transform: `translateY(${ty}px) scale(${sc})`,
      }}
    >
      <Brackets w={CARD.w} h={CARD.h} c={T.accent} />
      <div
        style={{
          position: 'absolute',
          inset: 0,
          borderRadius: 18,
          overflow: 'hidden',
          border: '3px solid rgba(255,255,255,.55)',
          boxSizing: 'border-box',
          boxShadow: '0 24px 60px rgba(0,0,0,.5)',
          background: '#111',
        }}
      >
        <MediaImg img={pics[it.id]} w={CARD.w - 6} h={CARD.h - 6} zoom={zoom} />
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: 0,
            height: 380,
            background: 'linear-gradient(180deg, rgba(0,0,0,0) 0%, rgba(0,0,0,.72) 100%)',
          }}
        />
        {dItem >= 0 && dItem < 4 && seg.items.length > 1 && (
          <div
            style={{
              position: 'absolute',
              inset: 0,
              background: '#FFFFFF',
              opacity: 0.3 * (1 - dItem / 4),
            }}
          />
        )}
        {seg.tag && <Tag text={seg.tag} T={T} />}
        {seg.text && <CardText text={seg.text} f={f} T={T} w={CARD.w} h={CARD.h} />}
      </div>
    </div>
  );
};

/** 累积横条：每条按出现帧号从左往右揭开 */
const StripsSeg: React.FC<{ seg: LcSegment; f: number; pics: Pics; T: ThemeTokens; exitK: number }> = ({
  seg,
  f,
  pics,
  T,
  exitK,
}) => (
  <div style={{ position: 'absolute', inset: 0, opacity: 1 - exitK }}>
    {seg.title && (
      <div style={{ position: 'absolute', left: STRIP.x, top: 372 }}>
        {seg.title.lines.slice(0, 1).map((ln, i) => {
          const d = f - (seg.title!.at[i] ?? seg.f0);
          if (d < 0) return null;
          const p = pop(d, 6);
          return (
            <div
              key={i}
              style={{
                ...boldStyle(fitSize(ln, 52, STRIP.w), T.text, 2),
                opacity: p.o,
                transform: `translateY(${p.y}px)`,
              }}
            >
              {ln}
            </div>
          );
        })}
      </div>
    )}
    {seg.items.map((it, i) => {
      const d = f - it.at;
      if (d < 0) return null;
      const k = easeOut((d + 1) / 8);
      const y = STRIP.y0 + i * (STRIP.h + STRIP.gap);
      return (
        <div
          key={it.id}
          style={{
            position: 'absolute',
            left: STRIP.x,
            top: y,
            width: STRIP.w,
            height: STRIP.h,
            borderRadius: 14,
            overflow: 'hidden',
            border: '2px solid rgba(255,255,255,.4)',
            boxSizing: 'border-box',
            clipPath: `inset(0 ${(1 - k) * 100}% 0 0 round 14px)`,
            boxShadow: '0 14px 30px rgba(0,0,0,.4)',
          }}
        >
          <MediaImg img={pics[it.id]} w={STRIP.w - 4} h={STRIP.h - 4} zoom={1 + 0.05 * clamp(d / 60)} />
          <div
            style={{
              position: 'absolute',
              inset: 0,
              background: 'linear-gradient(90deg, rgba(0,0,0,.72) 0%, rgba(0,0,0,.25) 55%, rgba(0,0,0,0) 100%)',
            }}
          />
          <div style={{ position: 'absolute', left: 28, top: 22, ...displayStyle(32, T.accent, 1) }}>
            {it.no ?? String(i + 1).padStart(2, '0')}
          </div>
          {it.label && (
            <div
              style={{
                position: 'absolute',
                left: 28,
                top: 72,
                ...displayStyle(fitSize(it.label, 92, STRIP.w - 60), T.text, 2),
                textShadow: '0 4px 14px rgba(0,0,0,.5)',
                opacity: clamp((d - 2) / 4),
              }}
            >
              {it.label}
            </div>
          )}
        </div>
      );
    })}
  </div>
);

/** 合影收尾：横卡慢推 + 两行大标题 */
const EndSeg: React.FC<{ seg: LcSegment; f: number; pics: Pics; T: ThemeTokens }> = ({
  seg,
  f,
  pics,
  T,
}) => {
  const it = seg.items[0];
  const d = f - seg.f0;
  const k = easeOut((d + 1) / 10);
  const zoom = 1 + 0.08 * clamp(d / Math.max(1, seg.f1 - seg.f0));
  return (
    <>
      <div
        style={{
          position: 'absolute',
          left: ENDC.x,
          top: ENDC.y,
          width: ENDC.w,
          height: ENDC.h,
          opacity: clamp((d + 1) / 5),
          transform: `scale(${0.94 + 0.06 * k})`,
        }}
      >
        <Brackets w={ENDC.w} h={ENDC.h} c={T.accent} />
        <div
          style={{
            position: 'absolute',
            inset: 0,
            borderRadius: 18,
            overflow: 'hidden',
            border: '3px solid rgba(255,255,255,.55)',
            boxSizing: 'border-box',
            boxShadow: '0 24px 60px rgba(0,0,0,.5)',
          }}
        >
          {it && <MediaImg img={pics[it.id]} w={ENDC.w - 6} h={ENDC.h - 6} zoom={zoom} />}
        </div>
      </div>
      {seg.title && <Title title={seg.title} f={f} T={T} y={1000} sizes={[118, 104]} />}
    </>
  );
};

/** 背景：主题底色 + 当前主素材的大虚化 + 细网格（体检版不画） */
const Backdrop: React.FC<{ img?: HTMLImageElement; T: ThemeTokens }> = ({ img, T }) => (
  <>
    {img && (
      <img
        src={img.src}
        style={{
          position: 'absolute',
          left: -120,
          top: -120,
          width: 1320,
          height: 2160,
          objectFit: 'cover',
          filter: 'blur(48px) saturate(1.1)',
          opacity: 0.3,
        }}
      />
    )}
    <div
      style={{
        position: 'absolute',
        inset: 0,
        background: `radial-gradient(120% 70% at 50% 42%, ${hexToRgba(T.bg, 0.35)} 0%, ${hexToRgba(T.bg, 0.92)} 70%)`,
      }}
    />
    <div
      style={{
        position: 'absolute',
        inset: 0,
        backgroundImage:
          'linear-gradient(rgba(255,255,255,.035) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.035) 1px, transparent 1px)',
        backgroundSize: '90px 90px',
      }}
    />
  </>
);

const Progress: React.FC<{ f: number; total: number; T: ThemeTokens }> = ({ f, total, T }) => {
  const w = SAFE.x1 - 4 - 114;
  return (
    <div style={{ position: 'absolute', left: 114, top: 330, width: w, height: 4, borderRadius: 2, background: 'rgba(255,255,255,.16)' }}>
      <div style={{ width: w * clamp((f + 1) / total), height: 4, borderRadius: 2, background: T.accent }} />
    </div>
  );
};

export const LiveCutFrame: React.FC<{ plan: Plan; f: number }> = ({ plan, f }) => {
  const T = resolveTheme(plan.theme);
  const el = !!plan.x_el;
  const lc = plan.lc!;
  const { cur, prev } = activeSegs(lc.segs, f);

  // 这一帧要用到的图
  const need: Record<string, string> = {};
  const addSeg = (seg: LcSegment) => {
    for (const it of visibleItems(seg, f)) need[it.id] = mediaSrc(it, f);
  };
  addSeg(cur);
  if (prev) addSeg(prev);
  const main = visibleItems(cur, f).slice(-1)[0];

  const [handle] = useState(() => delayRender('livecut-frame'));
  const [pics, setPics] = useState<Pics | null>(null);

  useEffect(() => {
    Promise.all([
      Promise.all(
        Object.entries(need).map(async ([key, src]) => {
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

  const exitK = (seg: LcSegment) => (seg === prev ? clamp((f - cur.f0 + 1) / EXIT) : 0);
  const renderSeg = (seg: LcSegment) => {
    const k = exitK(seg);
    if (seg.type === 'open') return <OpenSeg key={seg.f0} seg={seg} f={f} pics={pics} T={T} exitK={k} />;
    if (seg.type === 'card') return <CardSeg key={seg.f0} seg={seg} f={f} pics={pics} T={T} exitK={k} />;
    if (seg.type === 'strips') return <StripsSeg key={seg.f0} seg={seg} f={f} pics={pics} T={T} exitK={k} />;
    return <EndSeg key={seg.f0} seg={seg} f={f} pics={pics} T={T} />;
  };

  // 片尾最后 18 帧整体压暗到底色（不到黑，体检不报黑帧）
  const tailK = clamp((f - (plan.duration_frames - 18)) / 18);

  return (
    <AbsoluteFill style={{ backgroundColor: el ? '#000000' : T.bg, overflow: 'hidden' }}>
      {!el && <Backdrop img={main ? pics[main.id] : undefined} T={T} />}
      {/* 所有段都裁在安全区里：升起、砸入、轻震都不会越界 */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          clipPath: `inset(${SAFE.y0}px ${plan.width - SAFE.x1}px ${plan.height - SAFE.y1}px ${SAFE.x0}px)`,
        }}
      >
        {prev && renderSeg(prev)}
        {renderSeg(cur)}
      </div>
      {cur.cap && cur.type === 'card' && (
        <div
          style={{
            position: 'absolute',
            left: CARD.x,
            top: CARD.y + CARD.h + 26,
            maxWidth: CARD.w,
            overflow: 'hidden',
            ...boldStyle(28, T.muted, 1),
            opacity: clamp((f - cur.f0 - 4) / 6),
          }}
        >
          {cur.cap}
        </div>
      )}
      <Progress f={f} total={plan.duration_frames} T={T} />
      <EventBadge text={plan.badge || lc.header} T={T} />
      {!el && tailK > 0 && (
        <div style={{ position: 'absolute', inset: 0, background: T.bg, opacity: 0.8 * tailK }} />
      )}
    </AbsoluteFill>
  );
};
