import React from "react";
import { Composition } from "remotion";
import { ChangeVideo } from "./ChangeVideo";
import type { ChangeVideoProps } from "./types";

const defaultProps: ChangeVideoProps = {
  title: "Change Overview",
  opening: {
    summary: "Summary of the analyzed repository changes.",
    audioFile: "",
    durationInFrames: 90,
    subtitles: [{ startFrame: 0, endFrame: 90, text: "Summary of the analyzed repository changes." }],
  },
  sections: [],
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="ChangeVideo"
      component={ChangeVideo as unknown as React.FC<Record<string, unknown>>}
      durationInFrames={90}
      fps={30}
      width={1280}
      height={720}
      defaultProps={defaultProps as unknown as Record<string, unknown>}
      calculateMetadata={({ props }) => {
        const typed = props as unknown as ChangeVideoProps;
        const openingFrames = typed.opening?.durationInFrames ?? 90;
        const sceneFrames = (typed.sections ?? []).reduce(
          (acc, sec) => acc + sec.scenes.reduce((sAcc, sc) => sAcc + sc.durationInFrames, 0),
          0,
        );
        return {
          durationInFrames: Math.max(1, openingFrames + sceneFrames),
        };
      }}
    />
  );
};
