// The replay scrubber. Renders only; the parent fetches the match picture for the chosen point.
//   <Timeline events seq last onSeek />
// - events: the replay's events (markers come from `killed`, `meeting_started`, `ejected`,
//   `match_ended`);
// - seq: the current point (0 = before anything happened), last: the final seq;
// - onSeek(seq, playing): move to that point; `playing` is true for the steps of Play.
// Play/pause moves one event at a time (1× = 5 events a second); previous/next jump between key
// moments; the left and right arrow keys step one event (anywhere on the page but text fields).
import { html, useEffect, useRef, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";

const MARKS = { killed: "Kill", meeting_started: "Meeting", ejected: "Ejection",
                match_ended: "End of the match" };
const SPEEDS = [0.5, 1, 2, 4];
const BASE_MS = 200; // one event every 200 ms at 1×

function keyMoments(events) {
  return (events || []).filter((e) => MARKS[e.type]).map((e) => ({ seq: e.seq, tick: e.tick, type: e.type }));
}

function typing(target) {
  const tag = target?.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target?.isContentEditable;
}

export function Timeline({ events, seq, last, onSeek }) {
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const now = useRef(seq);
  now.current = seq;
  const marks = keyMoments(events);
  const seek = (to) => onSeek(Math.max(0, Math.min(last, to)));
  const prev = [...marks].reverse().find((m) => m.seq < seq);
  const next = marks.find((m) => m.seq > seq);

  useEffect(() => {
    if (!playing) return undefined;
    const t = setInterval(() => {
      if (now.current >= last) { setPlaying(false); return; }
      onSeek(now.current + 1, true);
    }, BASE_MS / speed);
    return () => clearInterval(t);
  }, [playing, speed, last]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey || typing(e.target)) return;
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      setPlaying(false);
      seek(now.current + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 10 : 1));
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [last]);

  const toggle = () => {
    if (!playing && seq >= last) seek(0); // at the end: play again from the start
    setPlaying(!playing);
  };
  const pct = (s) => (last > 0 ? (s / last) * 100 : 0);
  return html`<div class="timeline" role="group" aria-label="Replay timeline">
    <div class="actions timeline-controls">
      <button type="button" class="btn btn-small" disabled=${!prev}
        title=${prev ? `${MARKS[prev.type]} at tick ${prev.tick}` : "No earlier key moment"}
        onClick=${() => { setPlaying(false); seek(prev.seq); }}>Previous key moment</button>
      <button type="button" class="btn btn-small btn-primary" onClick=${toggle}
        disabled=${last === 0}>${playing ? "Pause" : "Play"}</button>
      <label class="timeline-speed">Speed
        <select value=${String(speed)} onChange=${(e) => setSpeed(Number(e.currentTarget.value))}>
          ${SPEEDS.map((s) => html`<option key=${s} value=${String(s)}>${s}×</option>`)}
        </select>
      </label>
      <button type="button" class="btn btn-small" disabled=${!next}
        title=${next ? `${MARKS[next.type]} at tick ${next.tick}` : "No later key moment"}
        onClick=${() => { setPlaying(false); seek(next.seq); }}>Next key moment</button>
      <span class="note">Event ${seq} of ${last}</span>
    </div>
    <div class="timeline-track">
      <input type="range" min="0" max=${last} step="1" value=${seq}
        aria-label="Point in the match" aria-valuetext=${`Event ${seq} of ${last}`}
        onInput=${(e) => { setPlaying(false); seek(Number(e.currentTarget.value)); }} />
      <div class="timeline-marks">
        ${marks.map((m) => html`<button key=${m.seq} type="button"
            class=${"timeline-mark mark-" + m.type + (m.seq === seq ? " is-current" : "")}
            style=${`left: ${pct(m.seq)}%`} title=${`${MARKS[m.type]} at tick ${m.tick}`}
            aria-label=${`Go to: ${MARKS[m.type]} at tick ${m.tick}`}
            onClick=${() => { setPlaying(false); seek(m.seq); }}></button>`)}
      </div>
    </div>
    <p class="note timeline-key">
      <span class="timeline-mark mark-killed" aria-hidden="true"></span> kill
      <span class="timeline-mark mark-meeting_started" aria-hidden="true"></span> meeting
      <span class="timeline-mark mark-ejected" aria-hidden="true"></span> ejection
      <span class="timeline-mark mark-match_ended" aria-hidden="true"></span> end.
      Left and right arrow keys step one event (hold Shift for ten).</p>
  </div>`;
}
