# Character keywords — design

Status: agreed with the owner in conversation on 2026-12-02 ("should be fine. Go with twice the
number of words in each .. and throw a few curve balls in that will surprise me. like
psychopath... schizo, cry baby... etc"). Short design for a small change.

## Why

The local model picks the same names every match (Marcus Thorne, Vance, Vane, Blake...) and
similar characters. The naming prompt is the same for every player and every game, so the model
falls back on its habits. Names follow origin more than personality, so variety needs an origin
as well as personality words.

## Goals

1. Each player gets a private set of keywords, drawn at random from a large list at match start,
   and builds its name and backstory from them in the existing naming step.
2. The draw is seeded by the match seed (same seed, same words) and balanced across categories.
3. Curve balls: odd, extreme or funny traits that surprise the owner, drawn with a chance.
4. The word list is editable text in the app, like the other prompt texts.
5. The review shows each player's keywords with their backstory.

## Non-goals

- Keywords never touch roles, abilities or win conditions. No job suggestions, no motives.
- No slurs or stereotypes about real groups in the list. Clinical or extreme traits are fine
  (psychopathic, paranoid, crybaby, compulsive liar) because they are character colour.

## Decided

- Word file: `data/prompts/defaults/character_words.yaml` (editable through the prompt store;
  custom overrides layered as for the other prompt texts). Categories, each a list; at least this
  many words (twice the original plan): `temperament` 120, `wants` 100, `fears` 100, `quirks`
  120, `hobbies` 100, `origins` 100 (regions or cultures: cities, islands, colony names, home
  regions across the world, not only Earth-sounding), `curveballs` 100.
- Draw per player: one word from each of temperament, wants, fears, quirks, hobbies, origins (6
  words), plus one curveball with chance `curveball_chance` (default 35, whole percent, 0 turns
  curveballs off). Seeded with the match rng child `words:<agent>`; no word repeats inside a
  match across players where the list allows (draw without replacement per category across the
  match).
- Settings (RulesConfig): `character_words` True ("Character keywords": give each player random
  keywords to build their character from; needs "Players invent characters"), `curveball_chance`
  35 ("Curveball chance (%)").
- Binding rules, in prompt text: the origin must shape the name (the name and family name should
  fit where they come from) and the backstory; the other words are inspiration: use them freely,
  a mix that seems odd is welcome, blend or bend them but let them show. Keywords are private
  like the backstory; they give no abilities.
- Event: private `character_seeded {words: {category: word, ...}}` (visible to the agent; world
  log has it for the review), emitted before the naming decision, only for prompted seats when
  `backstories` and `character_words` are on. State: `GameState.character_words` (agent -> dict)
  via reducer.
- Prompt: `character_backstory.md` (or a new `character_words.md` inserted into the name
  response) shows the player's words; the review (`#/review/<id>/secrets`) and the end card show
  them next to the backstory.

## Approaches considered

1. Seeded category draw + AI builds name and backstory (chosen).
2. A single starting letter: too thin; same word returns.
3. The game picks the names: loses the AI's own character.
4. An avoid-list of overused names: needs constant upkeep.

## Left to the builder

Exact word lists (quality matters: vivid, varied, no duplicates across categories), the prompt
wording (plain US English, open, no example answers), bots (a RandomSeat player has no
keywords), preflight checks for the new yaml file, docs, and re-pinning the bots-classic hash
only after checking the diff comes from the new event.
