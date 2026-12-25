import React from "react";
import {
  AbsoluteFill,
  Sequence,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export interface OverlayStyle {
  font: string;
  sizePx: number;
  color: string;
  highlight: string;
  preset: string;
  position: string;
  safeBottomPx: number;
  safeSidePx: number;
}

export interface CaptionWord {
  text: string;
  startMs: number;
  endMs: number;
}

export interface CaptionGroup {
  startMs: number;
  endMs: number;
  words: CaptionWord[];
  style?: OverlayStyle;
}

export interface TitleOverlay {
  text: string;
  kind: string;
  startMs: number;
  endMs: number;
  position: string;
  sizePx: number | null;
  color: string | null;
  font: string | null;
  animation: string;
  animationMs: number;
}

export interface CaptionsProps {
  width: number;
  height: number;
  fps: number;
  durationMs: number;
  style: OverlayStyle;
  groups: CaptionGroup[];
  overlays: TitleOverlay[];
}

const outline = (px: number) =>
  [
    `${px}px 0 0 #000`,
    `-${px}px 0 0 #000`,
    `0 ${px}px 0 #000`,
    `0 -${px}px 0 #000`,
    `${px}px ${px}px 0 #000`,
    `-${px}px ${px}px 0 #000`,
    `${px}px -${px}px 0 #000`,
    `-${px}px -${px}px 0 #000`,
    `0 2px 6px rgba(0,0,0,0.6)`,
  ].join(", ");

const CaptionGroupView: React.FC<{ group: CaptionGroup; style: OverlayStyle }> = ({ group, style }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const nowMs = (frame / fps) * 1000;
  const boxed = style.preset === "boxed";
  const containerStyle: React.CSSProperties =
    style.position === "top"
      ? { top: "12%", left: style.safeSidePx, right: style.safeSidePx }
      : style.position === "center"
        ? { top: "50%", left: style.safeSidePx, right: style.safeSidePx, transform: "translateY(-50%)" }
        : { bottom: style.safeBottomPx, left: style.safeSidePx, right: style.safeSidePx };
  return (
    <div
      style={{
        position: "absolute",
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        alignItems: "baseline",
        ...containerStyle,
      }}
    >
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "center",
          alignItems: "baseline",
          columnGap: style.sizePx * 0.28,
          backgroundColor: boxed ? "rgba(0,0,0,0.55)" : "transparent",
          padding: boxed ? `${style.sizePx * 0.22}px ${style.sizePx * 0.4}px` : 0,
          borderRadius: boxed ? style.sizePx * 0.25 : 0,
        }}
      >
        {group.words.map((w, i) => {
          const active = nowMs >= w.startMs && nowMs < w.endMs;
          return (
            <span
              key={i}
              style={{
                fontFamily: style.font,
                fontSize: style.sizePx,
                fontWeight: style.preset === "minimal" ? 400 : 800,
                color: active ? style.highlight : style.color,
                textShadow: boxed ? "none" : outline(Math.max(2, style.sizePx * 0.06)),
                marginRight: i < group.words.length - 1 ? style.sizePx * 0.28 : 0,
                whiteSpace: "pre",
              }}
            >
              {w.text}
            </span>
          );
        })}
      </div>
    </div>
  );
};

const TitleView: React.FC<{ overlay: TitleOverlay; style: OverlayStyle }> = ({ overlay, style }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const animFrames = Math.max(1, Math.round((overlay.animationMs / 1000) * fps));
  const fadeIn = interpolate(frame, [0, animFrames], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const scale =
    overlay.animation === "pop"
      ? interpolate(frame, [0, animFrames], [0.8, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })
      : 1;
  const opacity = overlay.animation === "fade" || overlay.animation === "pop" ? fadeIn : 1;
  const anchorY = overlay.position === "top" ? "10%" : overlay.position === "center" ? "50%" : "68%";
  const fontSize = overlay.sizePx ?? Math.round(style.sizePx * (overlay.kind === "title" ? 1.15 : 0.7));
  return (
    <div
      style={{
        position: "absolute",
        top: anchorY,
        left: 0,
        right: 0,
        transform: `translateY(-50%) scale(${scale})`,
        textAlign: "center",
        opacity,
        fontFamily: overlay.font ?? style.font,
        fontSize,
        fontWeight: 800,
        color: overlay.color ?? style.color,
        textShadow: outline(Math.max(2, fontSize * 0.06)),
        paddingLeft: style.safeSidePx,
        paddingRight: style.safeSidePx,
      }}
    >
      {overlay.text}
    </div>
  );
};

export const CaptionsOverlay: React.FC<CaptionsProps> = (props) => {
  const { fps } = useVideoConfig();
  const toFrame = (ms: number) => Math.max(0, Math.round((ms / 1000) * fps));
  return (
    <AbsoluteFill>
      {props.groups.map((g, i) => (
        <Sequence key={`g${i}`} from={toFrame(g.startMs)} durationInFrames={Math.max(1, toFrame(g.endMs) - toFrame(g.startMs))}>
          <CaptionGroupView group={g} style={g.style ?? props.style} />
        </Sequence>
      ))}
      {props.overlays.map((o, i) => (
        <Sequence key={`o${i}`} from={toFrame(o.startMs)} durationInFrames={Math.max(1, toFrame(o.endMs) - toFrame(o.startMs))}>
          <TitleView overlay={o} style={props.style} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
