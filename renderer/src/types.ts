export type VisualType = "graphic" | "chart" | "semantic_map" | "diagram" | "code";
export type LayerType = "overview" | "intent" | "architecture" | "implementation";

export interface SubtitleCue {
  startFrame: number;
  endFrame: number;
  text: string;
}

export interface CodeLine {
  text: string;
  kind: "add" | "remove" | "context";
  highlight?: boolean;
}

export interface CodeBlock {
  file: string;
  hunk?: string;
  lines: CodeLine[];
}

export interface SceneVisualData {
  type: VisualType;
  description: string;
  center?: string;
  nodes?: string[];
  steps?: string[];
  points?: string[];
  metrics?: Array<{ label: string; value: number }>;
  file?: string;
  snippet?: string;
  highlight?: string[] | string;
  codeBlock?: CodeBlock;
}

export interface RenderedScene {
  layer: LayerType;
  visual: SceneVisualData;
  narration: string;
  evidence_ids: string[];
  audioFile: string;
  durationInFrames: number;
  subtitles: SubtitleCue[];
}

export interface RenderedSection {
  relevance: string;
  scenes: RenderedScene[];
}

export interface EvidenceRef {
  file: string;
  hunk?: string;
}

export interface ChangeVideoProps {
  title: string;
  opening: {
    summary: string;
    audioFile: string;
    durationInFrames: number;
    subtitles: SubtitleCue[];
  };
  sections: RenderedSection[];
  evidenceMap?: Record<string, EvidenceRef>;
}
