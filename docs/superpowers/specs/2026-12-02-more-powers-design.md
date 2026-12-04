# More secret powers — design

Status: powers chosen by the owner on 2026-12-02 ("ones I want: Overclock, Double Vote, Dossier,
Echo Recorder"; "My ideas, keep them and implement them now"; "Echo Recorder ... not use a
tick"). Waiting for approval of this document. Builds on
`2026-12-01-secret-powers-design.md` (granting, caps, deck, one use, surprise) and needs
`2026-12-02-room-talk-design.md` first (Echo Recorder and Proof of Presence use room talk).

## Why

More variety and surprise. Owner's design rule: **each power creates exactly one of
information, uncertainty, opportunity or leverage, never several at once.** Some powers can be
used outside a turn, or give an extra turn.

## Goals

Nine new powers, each used once, granted like the existing six (finishing real task work,
chance, caps), all added to the default `power_deck` (fifteen powers). Wording in
`powers.yaml` / `event_text.yaml`; durations are settings.

## The powers

"Free" = using it does not take the player's action for the tick: after using it the player
picks their action as usual (builder's call on the mechanism; a second decision in the same tick
is fine).

| Power | Kind | Use | Effect |
|---|---|---|---|
| Overclock (`overclock`) | opportunity | free, free roam | You take two actions this tick: pick one, then pick a second; both resolve this tick in that order. Kill wait, sabotage wait and every other limit still apply (no double kill). |
| Double Vote (`double_vote`) | leverage | with your vote (outside your turn) | Your vote counts twice in this vote. When the votes are shown everyone is told "someone's vote counted twice", not whose. |
| Dossier (`dossier`) | information | free, free roam, target: any player anywhere | You privately learn that player's true role. Nothing public is created: you can never prove it. |
| Echo Recorder (`echo_recorder`) | information | free (owner), free roam | Planted in your room. For `echo_ticks` ticks (default 5) you receive everything said in that room, whispers included, as someone standing there would hear it (dark: "someone"; cloak: "a cloaked figure"). Nobody is told. |
| Dead Switch (`dead_switch`) | uncertainty | passive | When you are killed (kill or nanobots; not when ejected), a small sabotage starts at once (`dead_switch_sabotage`, default `lights`; ignores the sabotage wait; nothing happens if that sabotage is already running). It is announced publicly as "an unusual system fault", not linked to you (builder's call from the design rule: tying it to you would add information). |
| Play Dead (`play_dead`) | uncertainty | action, free roam, ticks 1..`play_dead_ticks` (default 5) | You look like a body in your room for the chosen ticks: players who see the room get the normal body sighting; you cannot act, speak or be targeted. The life monitor still shows you alive (counterplay). Inspecting you privately shows "still breathing". If someone reports you, the meeting starts and everyone is told publicly "<name> was only playing dead" (like the cloak at meetings), so you must explain. |
| Omniscient Window (`omniscient_window`) | information | free, free roam (not in meetings) | At the end of this tick you privately see every alive player's room. Cost: everyone is told publicly where you are ("<name> is in <room>"), with your true name even under a cloak or in the dark. |
| Proof of Presence (`proof_of_presence`) | information | free, free roam | At the end of this tick the game makes a verified record: tick, your room and who is in it (true names). Only you get it. You may show it once, to everyone present: in free roam to your room (a public "verified record" line), or in a meeting when you speak. A shown record is marked as verified by the game; it cannot be faked. |
| Emergency Veto (`emergency_veto`) | leverage | with your vote (outside your turn) | Armed with your vote. If the vote would eject someone, the ejection is cancelled and everyone is told "<name> vetoed the vote with a one-time emergency veto". If nobody would be ejected, the veto is not used and you keep it. |

## Non-goals

- Powers that change win conditions.
- Telling players in advance which powers exist (the surprise rule stays).

## Decided by the owner

- The four chosen powers and the five owner ideas are all built now.
- Echo Recorder does not use a tick.
- Each power used once; granted as today.

## Builder's calls (stated to the owner, can be changed)

- Dead Switch announcement not linked to the holder; ejection does not trigger it.
- Play Dead: reporting the fake body starts a meeting and exposes the player publicly; an
  impostor cannot target them while they play dead; inspecting privately shows they are alive.
- Omniscient Window and Proof of Presence are free (no action).
- Emergency Veto is spent only when it actually cancels an ejection.
- Double Vote does not reveal who.

## Approaches

1. **More plug-ins on the existing power registry** (chosen): each power registers in `POWERS`
   with its action(s); passive ones hook the kill path (like shield pulse) or the vote; effects
   through tick hooks and existing perception. Free use needs one shared engine mechanism ("free
   action": resolves at once, then the player picks their action).
2. A separate power phase each tick: rejected earlier for the first six; still rejected.

## Notes for the builder

- Free use: one generic mechanism shared by Overclock, Dossier, Echo Recorder, Omniscient Window
  and Proof of Presence; the UI shows these as action cards marked "free".
- Vote-time powers (Double Vote, Emergency Veto) extend the vote answer (`vote` decision) with an
  optional power flag; the meeting tally applies them.
- Proof of Presence in a meeting: the speak answer gains an optional "show my record" flag.
- Play Dead touches body sighting, reporting, inspection, perception of "who is here" (the
  player must not appear alive to observers) and the life monitor (stays truthful).
- Determinism: all through the match RNG; bots-classic hash re-pinned after checking.
- Settings: `echo_ticks` 5, `play_dead_ticks` 5, `dead_switch_sabotage` "lights".
- Review/transcript: all new events shown in the full view.
