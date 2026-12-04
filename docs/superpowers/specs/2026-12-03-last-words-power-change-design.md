# Last-words power: permanent, editable, broadcast at death — design

Status: chosen by the owner on 2026-12-03 ("the power up that lets you leave a dieing message
should change. it should not expire after a round and instead stay in use always. The user should
be able to update their message once every 5 ticks if desired. once they die, their message is
broadcasted to all immidiately upon death with a system confirmed message so people don't question
that person has died."). Changes the existing `last_words` power (see
`2026-12-01-secret-powers-design.md`); no new power.

## Decided
- The power is never spent: the holder keeps it for the whole match. `record_last_words` stays an
  action (uses the holder's turn, free roam only) and can be used again `last_words_cooldown` ticks
  (new RulesConfig setting, default 5, label "Last words update wait (ticks)", group "Secret
  powers") after its last use. Recording again replaces the stored message.
- When a holder with a recorded message dies (killed, nanobots or any other death, but NOT voted
  out, since an ejection is already public), the message is broadcast to everyone at once: in the
  same tick as the death (end-of-tick hook, replacing the current "next meeting start" timing), as
  a public system-confirmed event so nobody doubts the death. Text, e.g.: `SYSTEM: <name> is
  confirmed dead. Their last words: "<text>"`. Played once; a holder with no recorded message
  triggers nothing (builder's call: no bare death notice).
- Everyone who sees the event now knows that player is dead (the roster `known_out` already counts
  `last_words_played`; keep it so, and make sure the AI prompts' "alive" lists and the human map
  agree with that).
- The "power found" and "how to use" texts, the action hint, the docs and the help text change to
  match: always active, update every N ticks, broadcast the moment you die, system-confirmed.

## Builder's calls (state in the report)
- Cooldown kept in event-sourced state like the meeting device's cooldown; reuse that mechanism.
- Event name `last_words_played` kept (payload `{who, text}`), plus whatever flag the text needs;
  keep old replays rendering.
- Bots-classic hash: re-pin only after checking the diff cause (bots hold no powers by default? if
  the hash does not move, say so).
