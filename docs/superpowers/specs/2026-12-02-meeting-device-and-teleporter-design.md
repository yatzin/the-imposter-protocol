# Portable meeting device and portable teleporter — design

Status: chosen by the owner on 2026-12-02 ("new power: portable emergency meeting device. Does not
dispose when used (can reuse). Can be used anywhere, can be used at any time"; "Reuse cooldown of
5 ticks. Critical sabotage blocks. New power: Portable Teleporter Device with 2 uses. Teleports you
to any room."). Short design for two small additions to the power deck. Builds on
`2026-12-01-secret-powers-design.md` and `2026-12-02-more-powers-design.md`.

## Why

More variety. The owner also hit a case where the emergency button was unavailable (critical
sabotage) and wants a way to call a meeting from anywhere. The owner's rule still holds: each
power gives exactly one of information, uncertainty, opportunity, leverage.

## The powers

| Power | Kind | Use | Effect |
|---|---|---|---|
| Portable meeting device (`meeting_device`) | leverage | free (does not use the turn), free roam, any room, mid-task is fine | Calls an emergency meeting, publicly named: "<name> called a meeting with a portable device". Does not use the holder's normal emergency meetings. Not consumed: it can be used again after `meeting_device_cooldown` ticks (default 5) since its last use. Blocked while a critical sabotage (reactor or oxygen) runs, like the emergency button, with the same refusal reason. |
| Portable teleporter (`teleporter`) | opportunity | action, free roam | Moves the holder to any other room at once, ignoring locked doors. `teleporter_uses` charges (default 2); the power ends when they are spent. |

## Builder's calls (stated to the owner, can be changed)

- The teleporter uses the holder's action for the tick (like a move) and is not free.
- It is not silent: players in the room the holder leaves see "<name> vanished in a flash" and
  players in the room they arrive in see "<name> appeared in a flash" (names redacted in the dark
  and under a cloak as for other perception events). Followers lose the holder ("lost").
- A hiding player cannot use it; a player playing dead cannot use it.
- It also works during a critical sabotage (it can help reach a fix station).
- The meeting device works while the holder is hiding (a meeting ends hiding anyway), but not
  while playing dead.
- A held power counts as the holder's one power (`powers_per_player`); both are granted from the
  deck like the others (default deck becomes seventeen powers).
- Meeting reason `device` (the caller is the holder; `emergency_left` is not spent).

## Settings (RulesConfig)

`meeting_device_cooldown` 5 ("Meeting device wait (ticks)"), `teleporter_uses` 2 ("Teleporter
uses"). Both in the "Secret powers" group of the new-game screen.

## Notes for the builder

- The power registry treats a power as spent after one use (`power_used`). Add a way for a power to
  declare reuse (unlimited, or a charge count with a remaining counter kept in events/state) and
  keep every existing power unchanged.
- Meeting device: a free action that emits the same `meeting_requested` marker as the button with
  reason `device`; the `meeting_start` hook applies the critical-sabotage check to it exactly as
  for emergency requests. Cooldown through an event-sourced last-use tick.
- Teleporter room choice: `ActionOption.choices` like `move`, all other rooms. The map UI/cards
  need no new component.
- Transcript, review, event texts, `powers.yaml` found/how texts, docs, help text, the
  "Your powers" box and the default deck all gain the two powers.
- Determinism: bots-classic hash re-pinned only after checking the diff.
