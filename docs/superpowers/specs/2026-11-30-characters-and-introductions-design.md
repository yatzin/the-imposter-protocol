# Characters, introductions and a messages panel — design

Status: approved by the owner on 2026-11-30 ("start with 1. secret side is nice"; "flavor only. But I don't want them picking jobs, I want back stories ... Don't give any suggestions").

## Why

The owner wants more role-play: every AI invents a character with a backstory, introduces
itself, believes its story and stays fully in character. Separately, a private reply to the
human player is buried in the Play screen's event feed (in match `20261130-142704-1247558293`
Blaze answered on the next tick, but the reply was lost among movement lines).

## Goals

- **Backstory** in the naming round: each prompted player writes a short backstory (who they
  are, why they are aboard, what they want). The prompt asks open questions only — no example
  answers, no suggested jobs or motives. Flavor only: no game effect.
- **Secret side** for impostor-team players: a private reason for turning on the crew, known
  only to them.
- **Introductions round** after naming, before free roam: each player, in seat order, speaks
  once to everyone, in character. Introductions are public and never summarized away.
- **In character**: a player's character, secret and every introduction go into its system
  text; it is told to believe its story and say everything other players hear in character.
  Private reasoning may still think about the game.
- **Human seat**: writes a backstory (and a secret when impostor) and an introduction.
- **Messages panel** on the Play screen: private messages to and from you, grouped by player,
  newest at the bottom, new ones highlighted; new messages since your last turn also show above
  the decision panel.
- Settings `rules.backstories` and `rules.introductions`, both on by default.

## Non-goals

Jobs/perks (flavor only); secret powers (a later design); changing bot behavior beyond passing
on the introduction.

## Approaches

1. **Character fields on the existing `name` decision + a new `introduce` decision** (chosen):
   one extra decision per player, reuses the naming round, retry and fallback.
2. A separate "character" decision before naming: one more call per player for no gain.
3. Introductions as a normal meeting: drags in budgets, hands and votes. Rejected.

## Design

- **Config** (`RulesConfig`): `backstories: bool = True` ("Players invent characters"),
  `introductions: bool = True` ("Players introduce themselves"). Backstories ride on the naming
  round, so they need `self_naming`.
- **Decision**: `DecisionResponse.backstory`, `.secret` (str | None, non-text coerced like
  `name`); kind `introduce` (uses `speech`; empty = pass; fallback = pass).
  `DecisionRequest.needs: list[str]` (default empty): the runner sets `["backstory"]`, plus
  `"secret"` for impostor-team players, on `name` requests of prompted seats when
  `rules.backstories`; validation requires each needed field as non-blank text. Bots get no
  needs, so they are unaffected.
- **Engine**: `create_character(state, agent, backstory, secret)` → private
  `character_created {agent, backstory, secret?}` (visible to the agent); `introduce(state,
  agent, text)` → public `introduction {who, text}` (none for empty text). State keeps
  `characters` and `introductions` (in order).
- **Runner**: naming round logs `character_created` after `agent_named` when a backstory was
  given; then, when `rules.introductions`, each seat in `cfg.seats` order makes one
  `introduce` decision (reason `introductions`), checkpoint `introduction` after each.
- **Memory** skips `character_created` and `introduction` events (they live in the system text);
  `record_decision` stores nothing for `introduce`.
- **Prompts** (all wording in `data/prompts/defaults/`, editable in the Library):
  - `character_backstory.md`: backstory instructions for the `name` response (open questions,
    no examples, about 80–150 words); inserted only when backstories are on.
  - `character_secret.md`: secret-side instructions, inserted only for impostor-team players.
  - `response_introduce.md`: introduce yourself in character, two to four sentences, at most
    `${speech_cap}` characters, give away nothing secret.
  - `character_rules.md`: believe this story completely; everything others hear from you is said
    as this character; inserted only when the player has a character.
  - `system.md`: new `## Your character` section (`${character}`, secret line, `${character_rules}`)
    and `## Introductions` section (`${introductions}`, one line per player), below `## You`.
  - `reasons.yaml`: `introductions` reason; `event_text.yaml`: `introduction` line,
    `character_created` hidden for others and for the agent (it is in the system text).
- **UI**: name form gets a backstory box (and a secret box when the request needs it);
  `introduce` form = speech box only; Transcript shows introductions like speeches; Play screen
  Messages panel as above. Seat API passes `needs`.
- **Docs**: user guide and running-ai-matches.

## Secret powers (parked for a later design)

Owner's ideas (technology themed): tracking bug, camera hack (see everything for 1–2 ticks),
cloak (seen as a shape, not a name), coercive nanobots (target knows you can kill them; expire
soon). More candidates: signal jammer, voice modulator (message appears from someone else),
holo-decoy alibi, biometric scan of a room's last visitors, data spike (read someone's private
messages), stim (two rooms in one tick), emergency beacon, EMP (disables powers and cameras),
neural scrambler (target forgets recent notes).

Owner decision (2026-11-30): a crew member may hold the nanobots power (so a crew member can kill
with it).
