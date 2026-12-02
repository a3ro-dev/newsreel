// newsreel raea template: reads timeline.json written by `newsreel.py raea`. Render: raea render vertical.tsx -o out.mp4
import { AbsoluteFill, Audio, Composition, Mix, Sequence, Video, interpolate, registerRoot, staticFile, useCurrentFrame } from "raea";
import timeline from "./timeline.json";

const VO_LEAD = timeline.vo_lead ?? 6; // frames of picture before each line's voice starts

/** The script line as a small white subtitle, under a square picture, above the 9:16 caption zone. */
function Subtitle({ text, dur }: { text: string; dur: number }) {
  const f = useCurrentFrame();
  const opacity = interpolate(f, [0, 4, dur - 4, dur], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ justifyContent: "flex-start", alignItems: "center", paddingTop: 1404, paddingLeft: 60, paddingRight: 84 }}>
      <div style={{ opacity, maxWidth: 880, textAlign: "center", color: "#fff", fontFamily: "Helvetica, Arial, sans-serif", fontSize: 48, lineHeight: 1.25, fontWeight: 500, textShadow: "0 0 6px rgba(0,0,0,0.95), 0 2px 3px rgba(0,0,0,0.9)" }}>
        {text}
      </div>
    </AbsoluteFill>
  );
}

function RoughCut() {
  return (
    <AbsoluteFill style={{ background: "#000" }}>
      {timeline.clips.map((c, i) => (
        <Sequence key={i} from={c.from} durationInFrames={c.dur} name={c.src}>
          <AbsoluteFill style={{ top: 300, height: 1080, bottom: "auto", overflow: "hidden" }}>
            <Video src={staticFile(c.src)} muted startFrom={0} endAt={c.dur} style={{ width: 1080, height: 1080, objectFit: "cover" }} />
          </AbsoluteFill>
        </Sequence>
      ))}
      {timeline.lines.map((l) => (
        <Sequence key={"s" + l.n} from={l.from} durationInFrames={l.dur} name={"line " + l.n}>
          <Subtitle text={l.text} dur={l.dur} />
        </Sequence>
      ))}
      {timeline.lines.map((l) => (
        <Sequence key={"v" + l.n} from={l.from + VO_LEAD} layout="none" name={"vo " + l.n}>
          <Audio src={staticFile(l.vo)} bus="voice" fadeIn={0.012} fadeOut={0.03} />
        </Sequence>
      ))}
      {timeline.music && (<Sequence from={0} layout="none" name="music">
        <Audio src={staticFile(timeline.music.file)} bus="music" gainDb={timeline.music.gain_db ?? -19} endAt={timeline.total} fadeIn={1.5} fadeOut={3} />
      </Sequence>)}
      <Mix lufs={-14} ceiling={-1.5} />
    </AbsoluteFill>
  );
}

registerRoot(() => (
  <Composition id="vertical" component={RoughCut} width={1080} height={1920} fps={24} durationInFrames={timeline.total} />
));
