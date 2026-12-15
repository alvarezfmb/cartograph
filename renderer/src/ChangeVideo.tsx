import React from "react";
import { AbsoluteFill, Audio, Sequence, staticFile } from "remotion";
import { Subtitles } from "./Subtitles";
import type { ChangeVideoProps, EvidenceRef, RenderedScene } from "./types";
import { SceneVisual } from "./Visuals";

const LAYER_COLORS: Record<string, string> = {
  overview: "#38BDF8",
  intent: "#A78BFA",
  architecture: "#F59E0B",
  implementation: "#34D399",
};

const OpeningSlide: React.FC<{
  title: string;
  summary: string;
  audioFile: string;
  subtitles: ChangeVideoProps["opening"]["subtitles"];
}> = ({ title, summary, audioFile, subtitles }) => (
  <AbsoluteFill
    style={{
      background: "radial-gradient(circle at top left, #1E293B 0%, #0F172A 60%, #020617 100%)",
      color: "#F8FAFC",
      fontFamily: "Inter, -apple-system, BlinkMacSystemFont, sans-serif",
      padding: "64px 80px 130px",
      display: "flex",
      flexDirection: "column",
      justifyContent: "center",
      gap: 24,
    }}
  >
    {audioFile ? <Audio src={staticFile(audioFile)} /> : null}
    <div
      style={{
        display: "inline-flex",
        alignSelf: "flex-start",
        padding: "8px 16px",
        borderRadius: 999,
        backgroundColor: "rgba(56, 189, 248, 0.16)",
        border: "1px solid rgba(56, 189, 248, 0.4)",
        color: "#38BDF8",
        fontSize: 16,
        fontWeight: 700,
        letterSpacing: 1.2,
        textTransform: "uppercase",
      }}
    >
      Cartograph Change Explanation
    </div>
    <h1
      style={{
        margin: 0,
        fontSize: title.length > 52 ? 36 : 48,
        lineHeight: 1.18,
        fontWeight: 800,
        color: "#FFFFFF",
        overflowWrap: "anywhere",
      }}
    >
      {title}
    </h1>
    <p style={{ margin: 0, fontSize: 26, lineHeight: 1.45, color: "#CBD5E1", maxWidth: 1020 }}>{summary}</p>
    <Subtitles cues={subtitles} />
  </AbsoluteFill>
);

const SceneSlide: React.FC<{
  relevance: string;
  scene: RenderedScene;
  evidenceMap?: Record<string, EvidenceRef>;
}> = ({ relevance, scene, evidenceMap }) => {
  const badgeColor = LAYER_COLORS[scene.layer] ?? "#38BDF8";

  return (
    <AbsoluteFill
      style={{
        background: "linear-gradient(160deg, #0F172A 0%, #0B1120 65%, #020617 100%)",
        color: "#F8FAFC",
        fontFamily: "Inter, -apple-system, BlinkMacSystemFont, sans-serif",
        padding: "36px 56px 128px",
        display: "flex",
        flexDirection: "column",
        gap: 20,
      }}
    >
      {scene.audioFile ? <Audio src={staticFile(scene.audioFile)} /> : null}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 20 }}>
        <div style={{ fontSize: 22, fontWeight: 700, color: "#E2E8F0", flex: 1 }}>{relevance}</div>
        <div
          style={{
            padding: "6px 14px",
            borderRadius: 999,
            border: `1px solid ${badgeColor}`,
            color: badgeColor,
            fontSize: 14,
            fontWeight: 700,
            textTransform: "uppercase",
            letterSpacing: 1.1,
            flexShrink: 0,
          }}
        >
          {scene.layer}
        </div>
      </div>

      <div
        style={{
          flex: 1,
          backgroundColor: "rgba(15, 23, 42, 0.85)",
          border: "1px solid rgba(148, 163, 184, 0.22)",
          borderRadius: 18,
          overflow: "hidden",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <SceneVisual
          visual={scene.visual}
          evidenceIds={scene.evidence_ids}
          evidenceMap={evidenceMap}
        />
      </div>

      {(() => {
        const labels: string[] = [];
        for (const id of scene.evidence_ids) {
          const file = evidenceMap?.[id]?.file;
          const label = file || id;
          if (!labels.includes(label)) {
            labels.push(label);
          }
        }
        if (labels.length === 0) return null;
        return (
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <span style={{ fontSize: 13, color: "#64748B", fontWeight: 600, textTransform: "uppercase" }}>
              Files:
            </span>
            {labels.slice(0, 3).map((label) => (
              <span
                key={label}
                style={{
                  fontSize: 13,
                  color: "#94A3B8",
                  backgroundColor: "rgba(30, 41, 59, 0.9)",
                  border: "1px solid rgba(148, 163, 184, 0.2)",
                  padding: "3px 10px",
                  borderRadius: 6,
                  fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                  maxWidth: 340,
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                {label}
              </span>
            ))}
            {labels.length > 3 ? (
              <span
                style={{
                  fontSize: 13,
                  color: "#64748B",
                  padding: "3px 6px",
                  fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                }}
              >
                +{labels.length - 3} more
              </span>
            ) : null}
          </div>
        );
      })()}

      <Subtitles cues={scene.subtitles} />
    </AbsoluteFill>
  );
};

export const ChangeVideo: React.FC<ChangeVideoProps> = ({ title, opening, sections, evidenceMap }) => {
  let offset = 0;
  const openingFrom = offset;
  offset += opening.durationInFrames;

  const sceneEntries: Array<{ from: number; duration: number; relevance: string; scene: RenderedScene }> = [];
  for (const section of sections) {
    for (const scene of section.scenes) {
      sceneEntries.push({
        from: offset,
        duration: scene.durationInFrames,
        relevance: section.relevance,
        scene,
      });
      offset += scene.durationInFrames;
    }
  }

  return (
    <AbsoluteFill style={{ backgroundColor: "#020617" }}>
      <Sequence from={openingFrom} durationInFrames={opening.durationInFrames}>
        <OpeningSlide
          title={title}
          summary={opening.summary}
          audioFile={opening.audioFile}
          subtitles={opening.subtitles}
        />
      </Sequence>
      {sceneEntries.map((entry, idx) => (
        <Sequence key={idx} from={entry.from} durationInFrames={entry.duration}>
          <SceneSlide relevance={entry.relevance} scene={entry.scene} evidenceMap={evidenceMap} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
