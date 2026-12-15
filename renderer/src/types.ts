export type VisualType = "graphic" | "chart" | "semantic_map" | "diagram";
export type LayerType = "overview" | "intent" | "architecture" | "implementation";

export interface SubtitleCue {
  startFrame: number;
  endFrame: number;
  text: string;
}

export interface RenderedScene {
  layer: LayerType;
  visual: {
    type: VisualType;
    description: string;
  };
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
