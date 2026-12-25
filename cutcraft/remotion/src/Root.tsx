import React from "react";
import { Composition } from "remotion";
import { CaptionsOverlay, CaptionsProps } from "./CaptionsOverlay";

const defaults: CaptionsProps = {
  width: 1080,
  height: 1920,
  fps: 30,
  durationMs: 1000,
  style: {
    font: "Arial",
    sizePx: 64,
    color: "#FFFFFF",
    highlight: "#F5C542",
    preset: "clean",
    position: "bottom",
    safeBottomPx: 420,
    safeSidePx: 86,
  },
  groups: [],
  overlays: [],
};

export const CutCraftRoot: React.FC = () => (
  <Composition
    id="CutCraftCaptions"
    component={CaptionsOverlay}
    defaultProps={defaults}
    width={defaults.width}
    height={defaults.height}
    fps={defaults.fps}
    durationInFrames={defaults.fps}
    calculateMetadata={({ props }) => ({
      width: props.width,
      height: props.height,
      fps: props.fps,
      durationInFrames: Math.max(1, Math.round((props.durationMs / 1000) * props.fps)),
    })}
  />
);
