# Final words — design

Status: approved by the owner on 2026-12-03 ("After the game finishes, I would like everyone to
get an opportunity to make a message or statement to the crew. Even the eliminated players. crew
and imposters. They should stay in character and act as if it is real and true. Dead people should
feel like they have a neural link that allows them one message to give. Those messages should show
on the final screen and in the replay." then "good. build it."). Short design for a small change.

## Decided

- After the match outcome is set, every seat is asked once for a `final_words` message: a public
  statement to the crew, capped like a speech (`SPEECH_CAP`). Eliminated players first (seat
  order), then the survivors (seat order).
- AI prompt (new `response_final_words.md`, reason text `final_words`): the game is over; says who
  won and why and who the impostors were (builder's call: roles are known once it is over); stay in
  character, treat everything as real and true; if the player is dead, they speak through a one-
  message neural link. No secrets rule (the game is over). Empty string passes.
- Human seat: the same speech box as an introduction ("Say your last words" / "Pass").
- Bots pass (no event). A blank message emits no event.
- Event: public `final_words {who, text, dead}` (`dead` true when the speaker was out of the game).
  State: `GameState.final_words` agent -> text via reducer.
- Setting `final_words` (RulesConfig, default True, "Final words"). One extra model call per AI
  seat. Step mode: a checkpoint kind `final_words` after each message.
- Display: the end card lists each player's message under their role line, with "(neural link)" on
  the dead ones; the replay transcript shows each message as a row ("<who> (neural link): “...”").
- Never changes the outcome. Bots-classic hash must not change (bots pass).

## Left to the builder
Placement of the new decision kind next to `introduce` everywhere it is handled, prompt wording
(plain US English, no example answers beyond the JSON shape), docs, help text.
