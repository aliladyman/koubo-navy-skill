import React from 'react';
import { clamp, easeIn, easeInOut, easeOut, type CustomOverlayCtx } from './model';

const FONT_DISPLAY = '"NavyDisplay","NavyBold","PingFang SC",sans-serif';
const FONT_BOLD = '"NavyBold","PingFang SC","Microsoft YaHei",sans-serif';

/**
 * 261122 微信群消息转一页待办 · 纯代码 MG 视觉动效（无外部图片素材时启用）
 * 全程严格限制在 ctx.safe（x: 110..879, y: 250..1355）内，全部由帧号 frame 确定性驱动。
 */
export function renderCustomOverlay(ctx: CustomOverlayCtx): React.ReactNode {
  if (ctx.plan.custom?.id !== 'wechat-todo-261122') return null;

  const { frame: f, theme: T } = ctx;
  const A = ctx.plan.custom.anchors ?? {};
  const f235 = A.f_235 ?? 92;
  const fTodo = A.f_todo ?? 160;
  const fPain = A.f_pain ?? 203;
  const fScroll = A.f_scroll ?? 359;
  const fMiss = A.f_miss ?? 392;
  const fBoss = A.f_boss ?? 427;
  const fClient = A.f_client ?? 464;
  const fLeak = A.f_leak ?? 511;
  const fSwitch = A.f_switch ?? 524;
  const fSix = A.f_six ?? 636;

  return (
    <>
      {f < fPain + 6 && (
        <ChatToTodoCard f={f} f235={f235} fTodo={fTodo} fEnd={fPain} T={T} />
      )}
      {f >= fPain && f < fMiss + 6 && (
        <GroupFloodCard f={f} f0={fPain} fScroll={fScroll} fEnd={fMiss} T={T} />
      )}
      {f >= fMiss && f < fSwitch + 10 && (
        <MissedAlertCard
          f={f}
          f0={fMiss}
          fBoss={fBoss}
          fClient={fClient}
          fLeak={fLeak}
          fEnd={fSwitch}
          T={T}
        />
      )}
      {f >= fSwitch && f < fSix && (
        <TopSwitchBanner f={f} f0={fSwitch} f1={fSix} T={T} />
      )}
    </>
  );
}

type Theme = CustomOverlayCtx['theme'];

const ChatToTodoCard: React.FC<{
  f: number;
  f235: number;
  fTodo: number;
  fEnd: number;
  T: Theme;
}> = ({ f, f235, fTodo, fEnd, T }) => {
  const out = clamp((f - (fEnd - 4)) / 6);
  const count = Math.round(235 * easeOut(f / Math.max(1, f235 + 10)));
  const scanP = clamp((f - f235) / 22);
  const todoP = easeOut((f - fTodo) / 14);

  const msgBars = [
    { w: 185, accent: false },
    { w: 220, accent: true },
    { w: 160, accent: false },
    { w: 210, accent: false },
    { w: 195, accent: true },
    { w: 170, accent: false },
  ];
  const todoRows = [
    '01  周五前提交项目复盘',
    '02  确认客户新版本排期',
    '03  整理下周会议议程表',
  ];

  return (
    <div
      style={{
        position: 'absolute',
        left: 112,
        top: 620,
        width: 765,
        height: 620,
        overflow: 'hidden',
        opacity: 1 - out,
      }}
    >
      <div
        style={{
          position: 'absolute',
          left: 22,
          top: 24,
          width: 720,
          height: 556,
          background: '#131E32',
          border: '3px solid rgba(255,255,255,.16)',
          borderRadius: 16,
          boxShadow: '0 24px 56px rgba(0,0,0,.55)',
          transform: 'rotate(-1.2deg)',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            height: 54,
            background: '#0B1220',
            borderBottom: '1px solid rgba(255,255,255,.1)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '0 22px',
          }}
        >
          <span style={{ fontFamily: FONT_BOLD, fontSize: 22, color: T.muted }}>
            信息流分拣示意
          </span>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <div
              style={{
                padding: '4px 12px',
                borderRadius: 99,
                background: T.accent,
                fontFamily: FONT_DISPLAY,
                fontSize: 22,
                color: T.text,
              }}
            >
              未读 {count}
            </div>
            <div
              style={{
                padding: '4px 12px',
                borderRadius: 99,
                background: 'rgba(255,255,255,.1)',
                fontFamily: FONT_BOLD,
                fontSize: 20,
                color: scanP > 0.4 ? '#4ADE80' : T.muted,
              }}
            >
              {scanP > 0.4 ? '< 90秒' : '待整理'}
            </div>
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 22,
            top: 76,
            width: 300,
            height: 446,
            background: 'rgba(255,255,255,.04)',
            borderRadius: 12,
            border: '1px solid rgba(255,255,255,.1)',
            padding: 18,
            boxSizing: 'border-box',
            overflow: 'hidden',
          }}
        >
          <div
            style={{
              fontFamily: FONT_BOLD,
              fontSize: 22,
              color: T.text,
              marginBottom: 16,
            }}
          >
            群聊消息刷屏中
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            {msgBars.map((b, i) => {
              const appear = easeOut((f - i * 4) / 8);
              const shift = Math.sin((f + i * 9) * 0.14) * 4;
              return (
                <div
                  key={i}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    opacity: appear,
                    transform: `translateY(${(1 - appear) * 14 + shift}px)`,
                  }}
                >
                  <div
                    style={{
                      width: 28,
                      height: 28,
                      borderRadius: '50%',
                      background: b.accent ? T.accent : 'rgba(255,255,255,.22)',
                      flexShrink: 0,
                    }}
                  />
                  <div
                    style={{
                      width: b.w,
                      height: 30,
                      borderRadius: 8,
                      background: b.accent
                        ? 'rgba(255,106,43,.28)'
                        : 'rgba(255,255,255,.12)',
                      border: b.accent
                        ? `1.5px solid ${T.accent}`
                        : '1px solid rgba(255,255,255,.08)',
                    }}
                  />
                </div>
              );
            })}
          </div>
          {scanP > 0 && scanP < 1 && (
            <div
              style={{
                position: 'absolute',
                left: 0,
                top: 40 + scanP * 380,
                width: '100%',
                height: 6,
                background: T.accent,
                boxShadow: `0 0 18px ${T.accent}`,
              }}
            />
          )}
        </div>

        <div
          style={{
            position: 'absolute',
            left: 332,
            top: 268,
            width: 44,
            height: 44,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            opacity: 0.4 + 0.6 * todoP,
          }}
        >
          <svg width="36" height="36" viewBox="0 0 36 36">
            <path
              d="M6 18 H28 M20 10 L28 18 L20 26"
              fill="none"
              stroke={T.accent}
              strokeWidth="4"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 384,
            top: 76,
            width: 314,
            height: 356,
            background: T.paper,
            borderRadius: 12,
            padding: 18,
            boxSizing: 'border-box',
            boxShadow: '0 14px 32px rgba(0,0,0,.35)',
            opacity: 0.25 + 0.75 * todoP,
            transform: `translateX(${(1 - todoP) * 28}px)`,
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              paddingBottom: 10,
              borderBottom: '2px solid rgba(22,28,40,.14)',
              marginBottom: 16,
            }}
          >
            <span style={{ fontFamily: FONT_DISPLAY, fontSize: 32, color: T.ink }}>
              一页待办
            </span>
            <span
              style={{
                padding: '3px 10px',
                borderRadius: 6,
                background: T.accent,
                fontFamily: FONT_BOLD,
                fontSize: 18,
                color: T.text,
              }}
            >
              自动整理
            </span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
            {todoRows.map((row, idx) => {
              const p = easeOut((f - (fTodo + idx * 7)) / 8);
              return (
                <div
                  key={idx}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    opacity: p,
                    transform: `translateY(${(1 - p) * 12}px)`,
                  }}
                >
                  <div
                    style={{
                      width: 14,
                      height: 14,
                      borderRadius: 4,
                      background: T.accent,
                      flexShrink: 0,
                    }}
                  />
                  <span
                    style={{
                      fontFamily: FONT_BOLD,
                      fontSize: 22,
                      color: T.ink,
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {row}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
};

const GroupFloodCard: React.FC<{
  f: number;
  f0: number;
  fScroll: number;
  fEnd: number;
  T: Theme;
}> = ({ f, f0, fScroll, fEnd, T }) => {
  const enter = easeOut((f - f0) / 8);
  const out = clamp((f - (fEnd - 4)) / 6);
  const scrollAmt = f >= fScroll ? (f - fScroll) * 14 : 0;

  const groups = [
    { name: '工作群', badge: '+128', y: 40, delay: 0 },
    { name: '客户群', badge: '+96', y: 182, delay: 8 },
    { name: '项目群', badge: '+64', y: 324, delay: 16 },
  ];

  return (
    <div
      style={{
        position: 'absolute',
        left: 112,
        top: 620,
        width: 765,
        height: 620,
        overflow: 'hidden',
        opacity: enter * (1 - out),
      }}
    >
      <div
        style={{
          position: 'absolute',
          left: 22,
          top: 24,
          width: 720,
          height: 556,
          background: T.paper,
          borderRadius: 16,
          boxShadow: '0 24px 56px rgba(0,0,0,.5)',
          transform: `scale(${0.97 + 0.03 * enter}) rotate(1.4deg)`,
          padding: '24px 28px',
          boxSizing: 'border-box',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            marginBottom: 14,
          }}
        >
          <span style={{ fontFamily: FONT_BOLD, fontSize: 26, color: T.inkMuted }}>
            半天没看手机 · 消息堆满屏幕
          </span>
          <span
            style={{
              fontFamily: FONT_DISPLAY,
              fontSize: 26,
              color: T.accent,
            }}
          >
            {f >= fScroll ? '狂翻记录中…' : '未读持续上涨'}
          </span>
        </div>

        <div style={{ position: 'relative', height: 465, overflow: 'hidden' }}>
          {groups.map((g, idx) => {
            const p = easeOut((f - (f0 + g.delay)) / 9);
            const jitter = f >= fScroll ? Math.sin(f * 0.9 + idx * 2) * 3 : 0;
            return (
              <div
                key={idx}
                style={{
                  position: 'absolute',
                  left: 0,
                  top: g.y - 26 - (scrollAmt % 110) * 0.25 + jitter,
                  width: idx === 2 ? 450 : 664,
                  height: 120,
                  background: '#FFFFFF',
                  border: '2px solid rgba(22,28,40,.12)',
                  borderLeft: `8px solid ${T.accent}`,
                  borderRadius: 12,
                  padding: '16px 22px',
                  boxSizing: 'border-box',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  opacity: p,
                  transform: `translateY(${(1 - p) * 24}px)`,
                }}
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <span style={{ fontFamily: FONT_DISPLAY, fontSize: 36, color: T.ink }}>
                    {g.name}
                  </span>
                  <div style={{ display: 'flex', gap: 10 }}>
                    <div
                      style={{
                        width: 170,
                        height: 14,
                        borderRadius: 7,
                        background: '#E2E6EE',
                      }}
                    />
                    <div
                      style={{
                        width: 90,
                        height: 14,
                        borderRadius: 7,
                        background: '#ECEFF5',
                      }}
                    />
                  </div>
                </div>
                <div
                  style={{
                    padding: '8px 18px',
                    borderRadius: 99,
                    background: T.accent,
                    fontFamily: FONT_DISPLAY,
                    fontSize: 32,
                    color: T.text,
                  }}
                >
                  {g.badge}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

const MissedAlertCard: React.FC<{
  f: number;
  f0: number;
  fBoss: number;
  fClient: number;
  fLeak: number;
  fEnd: number;
  T: Theme;
}> = ({ f, f0, fBoss, fClient, fLeak, fEnd, T }) => {
  const enter = easeOut((f - f0) / 8);
  const dropP = f >= fEnd ? easeIn((f - fEnd) / 10) : 0;
  const ty = dropP * 900;
  const rot = -1.4 - 3 * dropP;
  const bossP = easeOut((f - fBoss) / 8);
  const clientP = easeOut((f - fClient) / 8);
  const leakP = f - fLeak;

  return (
    <div
      style={{
        position: 'absolute',
        left: 112,
        top: 620,
        width: 765,
        height: 620,
        overflow: 'hidden',
        opacity: enter,
      }}
    >
      <div
        style={{
          position: 'absolute',
          left: 22,
          top: 24,
          width: 720,
          height: 556,
          background: T.paper,
          borderRadius: 16,
          boxShadow: '0 24px 56px rgba(0,0,0,.5)',
          transform: `translateY(${ty}px) rotate(${rot}deg)`,
          padding: '28px 30px',
          boxSizing: 'border-box',
        }}
      >
        <div
          style={{
            fontFamily: FONT_BOLD,
            fontSize: 26,
            color: T.inkMuted,
            paddingBottom: 14,
            borderBottom: '2px solid rgba(22,28,40,.15)',
            marginBottom: 22,
          }}
        >
          水群刷屏里夹着的关键通知
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <div
            style={{
              width: 560,
              padding: '18px 22px',
              borderRadius: 12,
              background: '#FFFFFF',
              border: `3px solid ${T.accent}`,
              opacity: 0.2 + 0.8 * bossP * (leakP >= 0 ? 0.55 : 1),
              transform: `scale(${0.96 + 0.04 * bossP})`,
              display: 'flex',
              alignItems: 'center',
              gap: 14,
            }}
          >
            <span style={{ fontFamily: FONT_DISPLAY, fontSize: 32, color: T.accent }}>
              重要
            </span>
            <span style={{ fontFamily: FONT_BOLD, fontSize: 30, color: T.ink }}>
              领导安排的重点任务
            </span>
          </div>

          <div
            style={{
              width: 560,
              padding: '18px 22px',
              borderRadius: 12,
              background: '#FFFFFF',
              border: `3px solid ${T.accent}`,
              opacity: 0.2 + 0.8 * clientP * (leakP >= 0 ? 0.55 : 1),
              transform: `scale(${0.96 + 0.04 * clientP})`,
              display: 'flex',
              alignItems: 'center',
              gap: 14,
            }}
          >
            <span style={{ fontFamily: FONT_DISPLAY, fontSize: 32, color: T.accent }}>
              紧急
            </span>
            <span style={{ fontFamily: FONT_BOLD, fontSize: 30, color: T.ink }}>
              客户发来的关键需求
            </span>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginTop: 8 }}>
            <div style={{ width: 420, height: 22, borderRadius: 8, background: '#DFDCD4' }} />
            <div style={{ width: 340, height: 22, borderRadius: 8, background: '#E7E4DC' }} />
          </div>
        </div>

        {leakP >= 0 && (
          <div
            style={{
              position: 'absolute',
              right: 34,
              top: 26,
              width: 146,
              height: 146,
              borderRadius: '50%',
              border: '7px solid #E5402F',
              boxSizing: 'border-box',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              background: 'rgba(244,241,234,.9)',
              opacity: clamp((leakP + 1) / 3),
              transform: `rotate(-14deg) scale(${1 + 0.55 * (1 - easeOut(leakP / 6))})`,
            }}
          >
            <span style={{ fontFamily: FONT_DISPLAY, fontSize: 84, color: '#E5402F' }}>
              漏
            </span>
          </div>
        )}
      </div>
    </div>
  );
};

const TopSwitchBanner: React.FC<{
  f: number;
  f0: number;
  f1: number;
  T: Theme;
}> = ({ f, f0, f1, T }) => {
  const enter = easeOut((f - f0) / 10);
  const out = clamp((f - (f1 - 8)) / 8);
  const k = easeInOut((f - (f0 + 18)) / 18);

  return (
    <div
      style={{
        position: 'absolute',
        left: 118,
        top: 326,
        width: 752,
        height: 58,
        borderRadius: 12,
        background: 'rgba(14,22,36,.88)',
        border: '1.5px solid rgba(255,255,255,.18)',
        boxSizing: 'border-box',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 18,
        opacity: enter * (1 - out),
        transform: `translateY(${(1 - enter) * -14}px)`,
      }}
    >
      <span
        style={{
          fontFamily: FONT_BOLD,
          fontSize: 26,
          color: T.muted,
          textDecoration: k > 0.6 ? 'line-through' : 'none',
        }}
      >
        自己翻 235 条
      </span>
      <span style={{ fontFamily: FONT_DISPLAY, fontSize: 28, color: T.accent }}>
        →
      </span>
      <span
        style={{
          padding: '4px 16px',
          borderRadius: 8,
          background: T.accent,
          fontFamily: FONT_BOLD,
          fontSize: 26,
          color: T.text,
          transform: `scale(${0.92 + 0.08 * k})`,
        }}
      >
        AI 自动读群
      </span>
    </div>
  );
};
