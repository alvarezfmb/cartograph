import React from "react";
import { useCurrentFrame } from "remotion";
import type { SubtitleCue } from "./types";

export const Subtitles: React.FC<{ cues: SubtitleCue[] }> = ({ cues }) => {
  const frame = useCurrentFrame();
  const active = cues.find((cue) => frame >= cue.startFrame && frame < cue.endFrame);

  if (!active || !active.text.trim()) {
    return null;
  }

  return (
    <div
      style={{
        position: "absolute",
        bottom: 32,
        left: 72,
        right: 72,
        display: "flex",
        justifyContent: "center",
        pointerEvents: "none",
      }}
    >
      <div
        style={{
          backgroundColor: "rgba(10, 14, 23, 0.88)",
          border: "1px solid rgba(148, 163, 184, 0.28)",
          borderRadius: 12,
          padding: "12px 24px",
          maxWidth: 1080,
          boxShadow: "0 8px 24px rgba(0, 0, 0, 0.45)",
        }}
      >
        <p
          style={{
            margin: 0,
            color: "#F8FAFC",
            fontSize: 24,
            lineHeight: 1.38,
            fontWeight: 500,
            textAlign: "center",
            fontFamily: "Inter, -apple-system, BlinkMacSystemFont, sans-serif",
          }}
        >
          {active.text}
        </p>
      </div>
    </div>
  );
};
