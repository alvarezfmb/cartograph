import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import type { CodeBlock, CodeLine, EvidenceRef, SceneVisualData } from "./types";

interface VisualProps {
  visual: SceneVisualData;
  evidenceIds: string[];
  evidenceMap?: Record<string, EvidenceRef>;
}

function splitArrowSteps(description: string, maxItems = 4): string[] {
  const arrowParts = description
    .split(/(?:\s*->\s*|\s*→\s*|[;\n]+)/)
    .map((s) => s.trim().replace(/\.$/, ""))
    .filter((s) => s.length > 1);
  if (arrowParts.length >= 2) {
    return arrowParts.slice(0, maxItems);
  }
  return splitPhrases(description, maxItems);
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

function resolveCenterLabel(
  visual: SceneVisualData,
  evidenceIds: string[],
  evidenceMap?: Record<string, EvidenceRef>,
): string {
  if (visual.center && visual.center.trim()) {
    return truncateLabel(visual.center.trim(), 24);
  }
  const files: string[] = [];
  for (const id of evidenceIds) {
    const f = evidenceMap?.[id]?.file;
    const base = f ? f.split("/").pop() || f : "";
    if (base && !files.includes(base)) {
      files.push(base);
    }
  }
  if (files.length === 1) return truncateLabel(files[0], 24);
  if (files.length >= 2) return truncateLabel(`${files[0]} + ${files.length - 1}`, 24);
  return "Core Architecture";
}

function extractMetrics(
  description: string,
  explicitMetrics?: Array<{ label: string; value: number }>,
): { isNumeric: boolean; bars: Array<{ label: string; value: number; raw?: number }> } {
  if (explicitMetrics && explicitMetrics.length >= 2) {
    const raw = explicitMetrics.slice(0, 5).map((m) => ({
      label: truncateLabel(String(m.label).trim(), 26),
      raw: Math.max(0, Number(m.value) || 0),
    }));
    const maxVal = Math.max(...raw.map((r) => r.raw), 1);
    return {
      isNumeric: true,
      bars: raw.map((r) => ({
        label: r.label,
        raw: r.raw,
        value: Math.max(8, Math.round((r.raw / maxVal) * 100)),
      })),
    };
  }

  const matches = [...description.matchAll(/([A-Za-z][A-Za-z0-9 _/-]{1,28})\s*[:=]\s*(\d+(?:\.\d+)?)/g)];
  if (matches.length >= 2) {
    const raw = matches.slice(0, 5).map((m) => ({
      label: truncateLabel(m[1].trim(), 26),
      raw: Math.max(0, Number(m[2])),
    }));
    const maxVal = Math.max(...raw.map((r) => r.raw), 1);
    return {
      isNumeric: true,
      bars: raw.map((r) => ({
        label: r.label,
        raw: r.raw,
        value: Math.max(8, Math.round((r.raw / maxVal) * 100)),
      })),
    };
  }

  const phrases = splitPhrases(description, 4);
  return {
    isNumeric: false,
    bars: phrases.map((phrase) => ({
      label: truncateLabel(phrase, 68),
      value: 100,
    })),
  };
}

const GraphicVisual: React.FC<{ visual: SceneVisualData }> = ({ visual }) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 12], [0, 1], { extrapolateRight: "clamp" });
  const items =
    visual.points && visual.points.length > 0
      ? visual.points.slice(0, 4)
      : splitPhrases(visual.description, 4);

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
        Key Takeaways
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

const ChartVisual: React.FC<{ visual: SceneVisualData }> = ({ visual }) => {
  const frame = useCurrentFrame();
  const progress = interpolate(frame, [0, 18], [0, 1], { extrapolateRight: "clamp" });
  const { isNumeric, bars } = extractMetrics(visual.description, visual.metrics);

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
        {isNumeric ? "Change Metrics & Breakdown" : "Change Breakdown"}
      </div>
      {isNumeric ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 16, flex: 1, justifyContent: "center" }}>
          {bars.map((bar, idx) => (
            <div key={idx} style={{ display: "flex", alignItems: "center", gap: 18 }}>
              <div style={{ width: 250, color: "#CBD5E1", fontSize: 18, fontWeight: 500, textAlign: "right" }}>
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
              <div style={{ width: 64, color: "#34D399", fontSize: 18, fontWeight: 700 }}>
                {bar.raw}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 12, flex: 1, justifyContent: "center" }}>
          {bars.map((item, idx) => (
            <div
              key={idx}
              style={{
                backgroundColor: "rgba(30, 41, 59, 0.9)",
                border: "1px solid rgba(52, 211, 153, 0.3)",
                borderRadius: 10,
                padding: "12px 18px",
                color: "#E2E8F0",
                fontSize: 19,
              }}
            >
              {item.label}
            </div>
          ))}
        </div>
      )}
      <div style={{ color: "#94A3B8", fontSize: 16, lineHeight: 1.35 }}>{truncateLabel(visual.description, 140)}</div>
    </div>
  );
};

const SemanticMapVisual: React.FC<{
  visual: SceneVisualData;
  evidenceIds: string[];
  evidenceMap?: Record<string, EvidenceRef>;
}> = ({ visual, evidenceIds, evidenceMap }) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 15], [0, 1], { extrapolateRight: "clamp" });
  const nodes =
    visual.nodes && visual.nodes.length > 0
      ? visual.nodes.slice(0, 5)
      : splitPhrases(visual.description, 5);
  const centerLabel = resolveCenterLabel(visual, evidenceIds, evidenceMap);
  const centerX = 480;
  const centerY = 175;
  const radiusX = 300;
  const radiusY = 115;

  return (
    <div style={{ width: "100%", height: "100%", opacity, display: "flex", flexDirection: "column", padding: "12px 24px" }}>
      <div style={{ fontSize: 15, textTransform: "uppercase", letterSpacing: 1.6, color: "#A78BFA", fontWeight: 700 }}>
        Component Relationships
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
                {truncateLabel(node, 26)}
              </text>
            </g>
          );
        })}
        <rect x={centerX - 125} y={centerY - 30} width={250} height={60} rx={30} fill="#312E81" stroke="#A78BFA" strokeWidth="2.5" />
        <text
          x={centerX}
          y={centerY + 6}
          textAnchor="middle"
          fill="#FFFFFF"
          fontSize="17"
          fontWeight="700"
          fontFamily="Inter, -apple-system, sans-serif"
        >
          {centerLabel}
        </text>
      </svg>
    </div>
  );
};

const DiagramVisual: React.FC<{ visual: SceneVisualData }> = ({ visual }) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 15], [0, 1], { extrapolateRight: "clamp" });
  const steps =
    visual.steps && visual.steps.length > 0
      ? visual.steps.slice(0, 4)
      : splitArrowSteps(visual.description, 4);
  const boxWidth = 200;
  const gap = 36;
  const totalWidth = steps.length * boxWidth + (steps.length - 1) * gap;
  const startX = (960 - totalWidth) / 2;

  return (
    <div style={{ width: "100%", height: "100%", opacity, display: "flex", flexDirection: "column", padding: "12px 24px" }}>
      <div style={{ fontSize: 15, textTransform: "uppercase", letterSpacing: 1.6, color: "#F59E0B", fontWeight: 700 }}>
        Execution &amp; Data Flow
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
      <div style={{ color: "#94A3B8", fontSize: 16, lineHeight: 1.35 }}>{truncateLabel(visual.description, 150)}</div>
    </div>
  );
};

function buildFallbackCodeBlock(
  visual: SceneVisualData,
  evidenceIds: string[],
  evidenceMap?: Record<string, EvidenceRef>,
): CodeBlock {
  const firstEv = evidenceIds.map((id) => evidenceMap?.[id]).find((e) => e?.file);
  const file = visual.file || firstEv?.file || "diff";
  const hunk = firstEv?.hunk || "";
  const rawLines = (visual.snippet || visual.description).split("\n").slice(0, 10);
  const lines: CodeLine[] = rawLines.map((text) => ({
    text,
    kind: text.startsWith("+") ? "add" : text.startsWith("-") ? "remove" : "context",
    highlight: true,
  }));
  return { file, hunk, lines };
}

const CodeVisual: React.FC<{
  visual: SceneVisualData;
  evidenceIds: string[];
  evidenceMap?: Record<string, EvidenceRef>;
}> = ({ visual, evidenceIds, evidenceMap }) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 12], [0, 1], { extrapolateRight: "clamp" });
  const block = visual.codeBlock || buildFallbackCodeBlock(visual, evidenceIds, evidenceMap);
  const hasAnyHighlight = block.lines.some((l) => l.highlight);

  return (
    <div
      style={{
        opacity,
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        padding: "16px 24px",
        gap: 12,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
          <span
            style={{
              fontSize: 13,
              textTransform: "uppercase",
              letterSpacing: 1.4,
              color: "#38BDF8",
              fontWeight: 700,
              flexShrink: 0,
            }}
          >
            Code Diff
          </span>
          <span
            style={{
              fontSize: 14,
              fontWeight: 600,
              color: "#E2E8F0",
              backgroundColor: "rgba(30, 41, 59, 0.95)",
              border: "1px solid rgba(56, 189, 248, 0.35)",
              padding: "3px 10px",
              borderRadius: 6,
              fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
            }}
          >
            {block.file}
          </span>
          {block.hunk ? (
            <span
              style={{
                fontSize: 13,
                color: "#94A3B8",
                fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {truncateLabel(block.hunk, 64)}
            </span>
          ) : null}
        </div>
      </div>

      <div
        style={{
          flex: 1,
          backgroundColor: "#0D1117",
          border: "1px solid rgba(148, 163, 184, 0.25)",
          borderRadius: 12,
          padding: "12px 0",
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
          fontSize: block.lines.length > 9 ? 14 : 16,
          lineHeight: 1.45,
        }}
      >
        {block.lines.map((line, idx) => {
          const isHl = hasAnyHighlight ? Boolean(line.highlight) : line.kind !== "context";
          const bg =
            isHl && line.kind === "add"
              ? "rgba(34, 197, 94, 0.2)"
              : isHl && line.kind === "remove"
                ? "rgba(239, 68, 68, 0.2)"
                : isHl
                  ? "rgba(56, 189, 248, 0.16)"
                  : line.kind === "add"
                    ? "rgba(34, 197, 94, 0.07)"
                    : line.kind === "remove"
                      ? "rgba(239, 68, 68, 0.07)"
                      : "transparent";
          const accent =
            isHl && line.kind === "add"
              ? "#34D399"
              : isHl && line.kind === "remove"
                ? "#F87171"
                : isHl
                  ? "#38BDF8"
                  : "transparent";
          const color =
            line.kind === "add"
              ? "#BBF7D0"
              : line.kind === "remove"
                ? "#FECACA"
                : isHl
                  ? "#F8FAFC"
                  : "#94A3B8";

          return (
            <div
              key={idx}
              style={{
                backgroundColor: bg,
                borderLeft: `4px solid ${accent}`,
                padding: "2px 16px",
                color,
                opacity: hasAnyHighlight && !isHl ? 0.55 : 1,
                whiteSpace: "pre",
                overflow: "hidden",
                textOverflow: "ellipsis",
              }}
            >
              {truncateLabel(line.text, 96)}
            </div>
          );
        })}
      </div>

      <div style={{ color: "#94A3B8", fontSize: 16, lineHeight: 1.35 }}>
        {truncateLabel(visual.description, 150)}
      </div>
    </div>
  );
};

export const SceneVisual: React.FC<VisualProps> = ({ visual, evidenceIds, evidenceMap }) => {
  switch (visual.type) {
    case "graphic":
      return <GraphicVisual visual={visual} />;
    case "chart":
      return <ChartVisual visual={visual} />;
    case "semantic_map":
      return <SemanticMapVisual visual={visual} evidenceIds={evidenceIds} evidenceMap={evidenceMap} />;
    case "diagram":
      return <DiagramVisual visual={visual} />;
    case "code":
      return <CodeVisual visual={visual} evidenceIds={evidenceIds} evidenceMap={evidenceMap} />;
  }
};
