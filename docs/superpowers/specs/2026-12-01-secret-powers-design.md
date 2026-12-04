# Secret powers and real-vs-fake task work — design

Status: approved by the owner on 2026-12-01 ("powers are good. I think the % should be
configurable. I think a hint in the game setup towards completing real task work can sometimes
provide real benefits"). Earlier owner decisions: powers are technology themed; a power is
granted when someone completes a task; limits per game and per player (both); powers are a
surprise; a crew member may hold the nanobots; impostors may get powers ("yes maybe"), via the
real-vs-fake task idea below.

## Why

More surprise and stakes, and a reason for real task work beyond the task bar. Today a fake task
takes as long as a real one, looks identical and can never be spotted.

## Goals

1. **Fake tasks** are quicker (setting `fake_task_time`, % of the real time, default 50) and can be
   noticed: each tick of faking, each other player in the room has a chance (`fake_notice_chance`,
   %, default 10) to privately see "X's work at <station> looked fake".
2. **Impostors may do one of their tasks for real** (`impostor_real_tasks`, default on): full time,
   it counts toward the crew's task bar, and it can earn a power. Their fake option stays.
3. **Powers**: finishing a whole real task (final step) grants a power with chance `power_chance`
   (%, default 30) while `powers_per_game` (default 2) and `powers_per_player` (default 1) allow.
   The power is drawn from `power_deck` (default all five) with the match RNG; a player never gets
   the same power twice. Master switch `powers` (default on).
4. **Surprise**: the rules never name powers. Only a hint, shown when powers are on: "Finishing
   real task work can sometimes bring unexpected benefits." The player who gets one is told
   privately what it is and how to use it; from then on it is an action on their turn.
5. **Each power is used once.** Durations are settings.

## The first deck

| Power (action) | Use | Effect |
|---|---|---|
| Tracking bug (`plant_bug`) | target: a player in your room | For `bug_ticks` (default 5) ticks, at the end of each tick you privately learn the target's room and what they are doing (their current action). The target is not told. |
| Camera hack (`camera_hack`) | — | For `camera_hack_ticks` (default 2) ticks, at the end of each tick you privately see every room's occupants and bodies, and every kill that tick (killer, victim, room). |
| Cloak (`cloak`) | — | For `cloak_ticks` (default 3) ticks, everyone who perceives you sees "a cloaked figure" instead of your name (same mechanism as the lights redaction). Your actions are still seen. |
| Nanobots (`inject_nanobots`, then `trigger_nanobots`) | target: a player in your room | You send the target a message (your demand) with the injection; the target is told privately, with the timing. After a wait (`nanobot_delay`, default 3 ticks) you have a window (`nanobot_window`, default 3 ticks) in which you may `trigger_nanobots` from anywhere: the target dies where they are (a body; players in that room see them collapse, no killer seen). No kill cooldown applies. Crew may hold it. Then the nanobots die. |
| Last words (`record_last_words`) | text | You record a short message. If you die before the match ends, it is played publicly at the start of the next meeting. |

## Non-goals

Other parked powers; powers changing win conditions; showing others that powers exist.

## Approaches

1. **Powers as action plug-ins plus small state** (chosen): each power is a registered action
   whose `option` shows only to its holder; effects via tick hooks and the existing perception
   redaction. Fits the engine's plug-in pattern; the UI and AIs get action cards for free.
2. A separate "power phase" each tick: new loop, more UI. Rejected.

## Design notes

- `RulesConfig` fields (labels/help in plain words): `powers` (bool), `power_chance`,
  `powers_per_game`, `powers_per_player`, `power_deck` (list of power names), `bug_ticks`,
  `camera_hack_ticks`, `cloak_ticks`, `nanobot_delay`, `nanobot_window`, `fake_task_time`, `fake_notice_chance`,
  `impostor_real_tasks`. Percentages are whole numbers 0–100.
- Power registry `POWERS` (plug-in, like roles); each power names its actions and flavor text keys.
- Events: `power_granted {power}` (private), `power_used {power, ...}` (world), plus effect events:
  `bug_report`, `camera_hack_feed`, `nanobots_injected` (private to target and holder),
  `nanobots_triggered`, `collapsed` (perception), `seen_faking` (perception),
  `last_words_recorded` (private), `last_words_played` (public). Wording in `event_text.yaml`.
- Flavor text when granted lives in the prompt texts (e.g. `powers.yaml`: one entry per power: how
  it is found and how to use it).
- Determinism: all chances through the match RNG; the bots-classic sha changes (fake task timing,
  grants), checked and re-pinned.
- Rules text: the impostor-task sentence is updated to match settings; the hint line appears only
  when powers are on.
- Review/end card: power events show in the full view like other events.

## Added 2026-12-01: Shield pulse (owner)

| Shield pulse (`shield_pulse`, passive) | — | Works on its own, no action. The first time someone tries to kill you (a kill, or a nanobots trigger), the kill fails and you survive. You privately learn who tried (as you perceive them: under lights or a cloak, "someone" / "a cloaked figure"); nobody else sees anything, so you have no evidence. The attacker learns only that the kill failed; their kill wait starts as if it had worked. One use, then it is gone. |

`power_deck` default gains `shield_pulse` (six powers).

## Changed 2026-12-01: nanobots wait and window (owner)

Injecting takes a target and a message (the holder's demand), which the target receives with the
notice. Then a wait (`nanobot_delay`, default 3 ticks) during which the nanobots cannot be set off,
so the target can react. Then a short window (`nanobot_window`, default 3 ticks) in which the
holder may set them off or not, regardless of what the target did. After the window the nanobots
die and both are told. Replaces `nanobot_ticks`.

## Changed 2026-12-01: cloak at meetings (owner)

A cloak still running when a meeting starts ends, and everyone is told publicly who walked into
the meeting cloaked ("<name> arrives at the meeting with a cloak still flickering around them"),
so the wearer has to explain it.
