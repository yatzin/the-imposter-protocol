// Pure helpers for the human player's answer forms (no page code, so Node can run them in tests).
//   backstoryPrefill(backstory, cap)  the text the introduction box starts with
//   prefillFor({done, touched, speech, backstory, cap})  that text, only when the box may still take it
//   notesKey(matchId, color)          the browser storage key of a seat's notes
//   loadNotes(storage, key) / saveNotes(storage, key, state)   notes state in the browser, never throws
//   settle(state, retry) / prepareSend(state)                  what `reasoning` to send with an answer
// The notes state is {text, sent, tried, triedFor}: the box text, the text last sent with an accepted
// turn, the text sent with the answer now waiting for its verdict (null when none) and the turn it
// was sent with. Notes are also kept in memory for the life of the page, so blocked browser storage
// only loses them on a reload.

// The backstory cut to `cap` characters at the end of a sentence; with no sentence end that fits,
// at a word boundary; with no word boundary, at `cap`. Shorter text is returned whole (trimmed).
export function backstoryPrefill(backstory, cap) {
  const text = String(backstory ?? "").trim();
  if (!text) return "";
  if (!Number.isFinite(cap) || cap <= 0 || text.length <= cap) return text;
  let best = 0;
  for (const m of text.matchAll(/[.!?]+["')\]]*/g)) {
    const end = m.index + m[0].length;
    if (end <= cap && (end === text.length || /\s/.test(text[end]))) best = end;
  }
  if (best > 0) return text.slice(0, best).trim();
  if (/\s/.test(text[cap])) return text.slice(0, cap).trim();
  const space = text.slice(0, cap).search(/\s\S*$/);
  const cut = space > 0 ? text.slice(0, space) : text.slice(0, cap);
  return cut.replace(/[\s,;:\-]+$/, "");
}

// The introduction box starts from the backstory once per request, and only while it is untouched:
// "" when it was already done, the player typed, the box has text, or there is no backstory yet
// (the caller asks again when the backstory arrives).
export function prefillFor({ done, touched, speech, backstory, cap }) {
  if (done || touched || speech) return "";
  return backstoryPrefill(backstory, cap);
}

export function notesKey(matchId, color) {
  return `tip.notes.${matchId}.${color}`;
}

const EMPTY = () => ({ text: "", sent: "", tried: null, triedFor: null });
const MEMORY = new Map(); // key -> state, for the life of the page

function clean(o) {
  return {
    text: typeof o.text === "string" ? o.text : "",
    sent: typeof o.sent === "string" ? o.sent : "",
    tried: typeof o.tried === "string" ? o.tried : null,
    triedFor: typeof o.triedFor === "string" ? o.triedFor : null,
  };
}

export function loadNotes(storage, key) {
  if (MEMORY.has(key)) return clean(MEMORY.get(key));
  try {
    const raw = storage ? storage.getItem(key) : null;
    return raw ? clean(JSON.parse(raw)) : EMPTY();
  } catch {
    return EMPTY();
  }
}

// true when the browser kept it; false when it would not (the memory copy still holds it).
export function saveNotes(storage, key, state) {
  const copy = clean(state);
  MEMORY.set(key, copy);
  try {
    storage.setItem(key, JSON.stringify(copy));
    return true;
  } catch {
    return false;
  }
}

// A turn begins. Once the game has moved past the turn the notes were sent with (not a retry, and
// not the same turn again after a reload, when the answer may never have arrived), they count as sent.
export function settle(state, retry, turn) {
  if (retry || state.tried == null || state.triedFor === turn) return state;
  return { ...state, sent: state.tried, tried: null, triedFor: null };
}

// The `reasoning` for the answer now: the notes only if they changed since last sent, else "".
export function prepareSend(state, turn) {
  const changed = state.text.trim() !== "" && state.text !== state.sent;
  return { reasoning: changed ? state.text : "", state: { ...state, tried: state.text, triedFor: turn ?? null } };
}
