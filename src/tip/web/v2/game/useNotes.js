// "Notes to self" for the seat's answers, as the classic DecisionPanel keeps them: the text lives
// in browser storage per match and seat (decisionHelpers.js), survives reloads and turns, and goes
// out as `reasoning` only when it changed since it was last sent.
//   useNotes(matchId, you, request) -> {notes, setNotes, send(onSubmit)(answer)}
import { useEffect, useRef, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { loadNotes, notesKey, prepareSend, saveNotes, settle } from "../../decisionHelpers.js";

function browserStorage() {
  try { return window.localStorage; } catch { return null; }
}

export function turnKey(request) {
  if (!request) return "";
  return `${request.kind}-${(request.request_id ?? 0) - ((request.attempt || 1) - 1)}`;
}

export function useNotes(matchId, you, request) {
  const key = notesKey(matchId, you);
  const store = useRef(null);
  if (store.current === null || store.current.key !== key) store.current = { key, state: loadNotes(browserStorage(), key) };
  const [notes, setText] = useState(store.current.state.text);
  const setNotes = (text) => {
    store.current.state = { ...store.current.state, text };
    saveNotes(browserStorage(), key, store.current.state);
    setText(text);
  };
  useEffect(() => { setText(store.current.state.text); }, [key]);
  const turn = turnKey(request);
  const retry = !!request && ((request.attempt || 1) > 1 || !!request.error);
  useEffect(() => {
    if (!request) return;
    store.current.state = settle(store.current.state, retry, turn);
    saveNotes(browserStorage(), key, store.current.state);
  }, [turn]);
  const wrap = (onSubmit) => (answer) => {
    const r = prepareSend(store.current.state, turn);
    store.current.state = r.state;
    saveNotes(browserStorage(), key, r.state);
    onSubmit({ ...answer, reasoning: r.reasoning });
  };
  return { notes, setNotes, wrap, turn };
}
