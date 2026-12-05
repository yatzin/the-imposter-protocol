// Roughly when something happened, the way a person remembers it, anchored on the meetings (the
// same bands as the AI players' memory: event_text.yaml _time_*). From the viewer's own events.
//   const when = roughTime(events); when(tick, phase) -> "right after the first meeting"
const ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth"];

export function roughTime(events) {
  const meetings = [];
  for (const e of [...(events || [])].sort((a, b) => a.seq - b.seq)) {
    if (e.type === "meeting_started") meetings.push([e.tick, null]);
    else if (e.type === "meeting_ended" && meetings.length && meetings[meetings.length - 1][1] == null) meetings[meetings.length - 1][1] = e.tick;
  }
  return (tick, phase) => {
    const before = meetings.filter((m) => m[0] <= tick);
    if (!before.length) return tick <= 3 ? "at the very start" : tick <= 10 ? "early in the game" : "well into the game, before any meeting";
    const n = before.length;
    const which = n <= ORDINALS.length ? ORDINALS[n - 1] : String(n);
    const [, end] = before[before.length - 1];
    if (phase === "meeting" || phase === "voting" || end == null || tick < end) return `during the ${which} meeting`;
    const gap = tick - end;
    return gap <= 2 ? `right after the ${which} meeting` : gap <= 8 ? `a while after the ${which} meeting` : `long after the ${which} meeting`;
  };
}
