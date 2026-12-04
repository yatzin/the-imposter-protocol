// Pure helper for how a meeting's discussion round is shown to a person (no page code, so Node can
// run it in tests).
//   roundLabel({round, rounds, phase})  "Round 2 of 3", "Round 3 of 3 — last round, voting is next",
//                                       or "Voting" once discussion is over.
// `round` is the game's 0-based counter (past the last round once voting starts), `rounds` the
// number of discussion rounds, `phase` "meeting" (discussion) or "voting". Without `rounds` the
// total is left out. Returns "" when there is no meeting.
export function roundLabel(meeting) {
  if (!meeting) return "";
  const { round, rounds, phase } = meeting;
  if (phase === "voting" || (Number.isInteger(rounds) && rounds < 1)) return "Voting";
  const n = (Number.isInteger(round) ? round : 0) + 1;
  if (!Number.isInteger(rounds)) return `Round ${n}`;
  // the counter passes the last round when its last speaker has spoken, while a reply or raised
  // hand can still follow: never show more than the total
  return n >= rounds ? `Round ${rounds} of ${rounds} — last round, voting is next` : `Round ${n} of ${rounds}`;
}
