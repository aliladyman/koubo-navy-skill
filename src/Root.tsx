/** 合成入口：按 plan.style 分发到不同画面风格（缺省深蓝橙杂志卡片，"livecut" 现场快剪） */
import React from 'react';
import { Composition, useCurrentFrame } from 'remotion';
import type { Plan } from './model';
import { Film as NavyFilm, FontStyleTag } from './NavyEditorialFilm';
import { LiveCutFrame } from './LiveCutFilm';

const Film: React.FC<{ plan: Plan }> = ({ plan }) => {
  const frame = useCurrentFrame();
  if (plan?.style === 'livecut') {
    return (
      <>
        <FontStyleTag />
        <LiveCutFrame key={frame} plan={plan} f={frame} />
      </>
    );
  }
  return <NavyFilm plan={plan} />;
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
