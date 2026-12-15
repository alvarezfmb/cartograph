import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import type { VisualType } from "./types";

interface VisualProps {
  type: VisualType;
  description: string;
  evidenceIds: string[];
}

function splitPhrases(description: string, maxItems = 5): string[] {
  const parts = description
    .split(/(?:\s*->\s*|\s*→\s*|[;\n]+|,\s+|\s+(?:then|into|and)\s+)/i)
    .map((s) => s.trim().replace(/\.$/, ""))
    .filter((s) => s.length > 2);
  if (parts.length > 0) {
    return parts.slice(0, maxItems);
  }
  return [description.trim()];
}

function truncateLabel(text: string, maxLen = 34): string {
  if (text.length <= maxLen) return text;
  return text.slice(0, maxLen - 1).trimEnd() + "…";
}

function extractMetrics(description: string): Array<{ label: string; value: number }> {
  const matches = [...description.matchAll(/([A-Za-z][A-Za-z0-9 _/-]{1,24})\s*[:=]?\s*(\d+(?:\.\d+)?)\s*%?/g)];
  if (matches.length >= 2) {
    const raw = matches.slice(0, 5).map((m) => ({
      label: truncateLabel(m[1].trim(), 22),
      value: Math.max(1, Number(m[2])),
    }));
    const maxVal = Math.max(...raw.map((r) => r.value), 1);
    return raw.map((r) => ({ label: r.label, value: Math.round((r.value / maxVal) * 100) }));
  }
  const phrases = splitPhrases(description, 4);
  return phrases.map((phrase, idx) => ({
    label: truncateLabel(phrase, 24),
    value: Math.max(35, 92 - idx * 14),
  }));
}

const GraphicVisual: React.FC<{ description: string }> = ({ description }) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 12], [0, 1], { extrapolateRight: "clamp" });
  const items = splitPhrases(description, 4);

  return (
    <div
      style={{
        opacity,
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        gap: 18,
        padding: "16px 28px",
      }}
    >
      <div
        style={{
          fontSize: 15,
          textTransform: "uppercase",
          letterSpacing: 1.6,
          color: "#38BDF8",
          fontWeight: 700,
        }}
      >
        Visual Overview
      </div>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: items.length > 1 ? "1fr 1fr" : "1fr",
          gap: 16,
        }}
      >
        {items.map((item, i) => (
          <div
            key={i}
            style={{
              backgroundColor: "rgba(30, 41, 59, 0.9)",
              border: "1px solid rgba(56, 189, 248, 0.35)",
              borderRadius: 14,
              padding: "18px 20px",
              display: "flex",
              alignItems: "flex-start",
              gap: 14,
            }}
          >
            <div
              style={{
                width: 32,
                height: 32,
                borderRadius: 8,
                backgroundColor: "rgba(56, 189, 248, 0.18)",
                color: "#38BDF8",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontWeight: 700,
                fontSize: 16,
                flexShrink: 0,
              }}
            >
              {i + 1}
            </div>
            <div style={{ color: "#E2E8F0", fontSize: 20, lineHeight: 1.38 }}>{item}</div>
          </div>
        ))}
      </div>
    </div>
  );
};

const ChartVisual: React.FC<{ description: string }> = ({ description }) => {
  const frame = useCurrentFrame();
  const progress = interpolate(frame, [0, 18], [0, 1], { extrapolateRight: "clamp" });
  const bars = extractMetrics(description);

  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        padding: "18px 32px",
      }}
    >
      <div style={{ fontSize: 15, textTransform: "uppercase", letterSpacing: 1.6, color: "#34D399", fontWeight: 700 }}>
        Change Metrics &amp; Breakdown
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 16, flex: 1, justifyContent: "center" }}>
        {bars.map((bar, idx) => (
          <div key={idx} style={{ display: "flex", alignItems: "center", gap: 18 }}>
            <div style={{ width: 240, color: "#CBD5E1", fontSize: 18, fontWeight: 500, textAlign: "right" }}>
              {bar.label}
            </div>
            <div
              style={{
                flex: 1,
                height: 28,
                backgroundColor: "rgba(30, 41, 59, 0.95)",
                borderRadius: 8,
                overflow: "hidden",
                border: "1px solid rgba(52, 211, 153, 0.25)",
              }}
            >
              <div
                style={{
                  width: `${bar.value * progress}%`,
                  height: "100%",
                  background: "linear-gradient(90deg, #10B981, #38BDF8)",
                  borderRadius: 8,
                }}
              />
            </div>
          </div>
        ))}
      </div>
      <div style={{ color: "#94A3B8", fontSize: 16, lineHeight: 1.35 }}>{truncateLabel(description, 140)}</div>
    </div>
  );
};

const SemanticMapVisual: React.FC<{ description: string; evidenceIds: string[] }> = ({
  description,
  evidenceIds,
}) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 15], [0, 1], { extrapolateRight: "clamp" });
  const nodes = splitPhrases(description, 5);
  const centerX = 480;
  const centerY = 175;
  const radiusX = 300;
  const radiusY = 115;

  return (
    <div style={{ width: "100%", height: "100%", opacity, display: "flex", flexDirection: "column", padding: "12px 24px" }}>
      <div style={{ fontSize: 15, textTransform: "uppercase", letterSpacing: 1.6, color: "#A78BFA", fontWeight: 700 }}>
        Semantic Concept Map
      </div>
      <svg viewBox="0 0 960 350" style={{ width: "100%", height: "100%" }}>
        {nodes.map((node, i) => {
          const angle = (i / Math.max(nodes.length, 1)) * Math.PI * 2 - Math.PI / 2;
          const nx = nodes.length === 1 ? centerX : centerX + Math.cos(angle) * radiusX;
          const ny = nodes.length === 1 ? centerY + 95 : centerY + Math.sin(angle) * radiusY;
          return (
            <g key={i}>
              <line x1={centerX} y1={centerY} x2={nx} y2={ny} stroke="#6366F1" strokeWidth="2.5" strokeDasharray="6 4" />
              <rect
                x={nx - 125}
                y={ny - 26}
                width={250}
                height={52}
                rx={12}
                fill="#1E293B"
                stroke="#818CF8"
                strokeWidth="2"
              />
              <text
                x={nx}
                y={ny + 6}
                textAnchor="middle"
                fill="#F1F5F9"
                fontSize="16"
                fontWeight="600"
                fontFamily="Inter, -apple-system, sans-serif"
              >
                {truncateLabel(node, 28)}
              </text>
            </g>
          );
        })}
        <rect x={centerX - 110} y={centerY - 30} width={220} height={60} rx={30} fill="#312E81" stroke="#A78BFA" strokeWidth="2.5" />
        <text
          x={centerX}
          y={centerY + 6}
          textAnchor="middle"
          fill="#FFFFFF"
          fontSize="17"
          fontWeight="700"
          fontFamily="Inter, -apple-system, sans-serif"
        >
          {evidenceIds.length > 0 ? `Change (${evidenceIds.slice(0, 2).join(", ")})` : "Core Change"}
        </text>
      </svg>
    </div>
  );
};

const DiagramVisual: React.FC<{ description: string }> = ({ description }) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 15], [0, 1], { extrapolateRight: "clamp" });
  const steps = splitPhrases(description, 4);
  const boxWidth = 200;
  const gap = 36;
  const totalWidth = steps.length * boxWidth + (steps.length - 1) * gap;
  const startX = (960 - totalWidth) / 2;

  return (
    <div style={{ width: "100%", height: "100%", opacity, display: "flex", flexDirection: "column", padding: "12px 24px" }}>
      <div style={{ fontSize: 15, textTransform: "uppercase", letterSpacing: 1.6, color: "#F59E0B", fontWeight: 700 }}>
        Architecture &amp; Flow Diagram
      </div>
      <svg viewBox="0 0 960 320" style={{ width: "100%", flex: 1 }}>
        <defs>
          <marker id="arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto">
            <path d="M0,0 L0,6 L9,3 z" fill="#F59E0B" />
          </marker>
        </defs>
        {steps.map((step, i) => {
          const x = startX + i * (boxWidth + gap);
          const y = 105;
          return (
            <g key={i}>
              <rect x={x} y={y} width={boxWidth} height={104} rx={14} fill="#1E293B" stroke="#F59E0B" strokeWidth="2.2" />
              <text
                x={x + boxWidth / 2}
                y={y + 34}
                textAnchor="middle"
                fill="#FCD34D"
                fontSize="13"
                fontWeight="700"
                fontFamily="Inter, -apple-system, sans-serif"
              >
                STEP {i + 1}
              </text>
              <foreignObject x={x + 12} y={y + 42} width={boxWidth - 24} height={54}>
                <div
                  style={{
                    color: "#F8FAFC",
                    fontSize: 15,
                    lineHeight: 1.25,
                    textAlign: "center",
                    fontFamily: "Inter, -apple-system, sans-serif",
                    overflow: "hidden",
                  }}
                >
                  {truncateLabel(step, 46)}
                </div>
              </foreignObject>
              {i < steps.length - 1 && (
                <line
                  x1={x + boxWidth + 4}
                  y1={y + 52}
                  x2={x + boxWidth + gap - 6}
                  y2={y + 52}
                  stroke="#F59E0B"
                  strokeWidth="2.5"
                  markerEnd="url(#arrow)"
                />
              )}
            </g>
          );
        })}
      </svg>
      <div style={{ color: "#94A3B8", fontSize: 16, lineHeight: 1.35 }}>{truncateLabel(description, 150)}</div>
    </div>
  );
};

export const SceneVisual: React.FC<VisualProps> = ({ type, description, evidenceIds }) => {
  switch (type) {
    case "graphic":
      return <GraphicVisual description={description} />;
    case "chart":
      return <ChartVisual description={description} />;
    case "semantic_map":
      return <SemanticMapVisual description={description} evidenceIds={evidenceIds} />;
    case "diagram":
      return <DiagramVisual description={description} />;
  }
};
