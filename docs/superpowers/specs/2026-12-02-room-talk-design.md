# Room talk: open speech, free messages and one chat box — design

Status: agreed with the owner on 2026-12-02, part by part ("I like your suggestions", pool "1",
mechanics "good", chat box "good"). Waiting for approval of this document.

## Why

The owner wants more role play outside meetings without talk taking over the game. Today every
message costs the player's whole tick, every message is private, nobody can speak openly in a
room, and the UI offers four separate message actions (talk, share, ask, accuse privately) that
are hard to tell apart.

## Goals

1. **Open speech in a room.** A message to the room, or to one person openly, is heard by
   everyone in the room. A private message is heard only by its target; the others in the room
   see "X whispered to Y" without the words (as `seen_talking` does today).
2. **A free message each turn.** Every free-roam decision may carry one message besides the
   action. It does not use the action.
3. **A rolling chatter pool** limits free talk: `chatter_pool` messages (default 3), refilling one
   every `chatter_refill_ticks` ticks (default 2), never above the pool size. A free message or a
   quick reply takes one. With an empty pool a player can still talk, but the message is then
   their action for the tick (the `say` action).
4. **Quick replies.** A player spoken to directly (open or private) may answer once right away,
   before the next tick, from their pool. A quick reply never earns a quick reply in return. Room
   messages not aimed at you show on your next turn and wake nobody.
5. **One chat box** in the play screen replaces the four message cards and the separate private
   message display.
6. Same rules for AI and human seats. The end-of-match review shows every message.

## Non-goals

- Meetings do not change (speaking order, budgets, replies, hands).
- Buddy proposals, follow and the other social actions stay as they are.
- No talking across rooms; no new powers here (a separate design).

## Anti-goals

- Chatter that slows ticks noticeably or crowds out play: the pool, the no-loop rule for quick
  replies and "only a direct message wakes you" are there to prevent it.
- A UI where the player has to know message "types".

## Decided rules (owner, unless marked "builder's call")

- A message has `to` (null = everyone in the room, or one player in the room), `private`
  (only with a person) and `text` (at most 400 characters, as today's `TEXT_MAX`).
- Message types go away: talk, share, ask and accuse privately become one `say`. Their `topic`
  and `suspect` fields are dropped; players say it in words.
- The per-person cap (`talk_cap_per_target`) no longer applies to messages; it stays for buddy
  proposals.
- Dark room (lights): open speech is heard as "someone"; a speaker in the dark cannot address a
  named person (today's rule). Cloak: a cloaked speaker shows as "a cloaked figure", using the
  existing name redaction and room-target aliasing.
- A hiding player cannot speak (free message, quick reply or `say` action); they still hear the
  room.
- Being spoken to directly interrupts a long action (the existing `addressed` wake-up reason).

## Approaches considered

1. **Rolling chatter pool** (chosen by the owner): short bursts free, a steady stream costs your
   action. Settings for size and refill.
2. Fixed caps only (one free message and one quick reply per tick): simple, but a room of five
   still floods the log every tick and silence earns nothing.
3. Room airtime (words per room per tick, talking over each other truncates): flavorful but
   confusing, hard for AIs to plan around.

How to hear a message: (A) on your next turn, or (B) a quick reply right away. Chosen: A for
everything, plus B for messages aimed at you.

## How it works

### Engine

- Event `said {from, to, private, text, quick}` replaces `private_message` for new matches.
  - Open: one perception event per distinct perceived speaker name, to everyone in the room
    (hidden players included), `from` redacted via `perceived_name`; the speaker's own copy names
    them.
  - Private: visible to speaker and target (the target in the dark gets the redacted form, as
    `message_received` today); others in the room get `seen_talking {a, b}` (whispered).
  - `quick: true` marks a quick reply.
- The free message is resolved at the start of the tick, before any action bucket, in tick
  order (builder's call: so everyone in the room at tick start hears it, before anyone walks out).
- Action `say {to, private, text}` (SOCIAL bucket) for talking when the pool is empty (also
  allowed with a full pool). It replaces `talk`, `share`, `ask`, `accuse_privately`.
- Pool state per agent: messages left and the refill clock, changed only through events and
  reducers (event-sourced like the rest). Refill happens at the end of the tick.
- Quick replies: after a free-roam tick resolves, every player who received a direct message that
  tick (alive, not hiding, pool not empty) gets one `quick_reply` decision. Its answer can carry
  a message (to the speaker by default, any person in the room or everyone allowed) and,
  optionally, a new action that replaces their current one from the next tick. Quick replies
  are stamped with the same tick and never trigger quick replies (builder's call: the optional
  new action means a player woken by a direct message needs no second decision).
- Old match logs keep rendering: `private_message` keeps its event text and transcript display.

### AI answer format and prompts

- `DecisionResponse` gains `say: {to, private, text} | null` (free roam and quick reply).
- The free-roam prompt shows the pool ("Free messages left: 2 (next one in 1 tick)") and how to
  add a message; `response_free_roam.md` explains it in a few lines.
- New prompt text `response_quick_reply.md`, reason text "Someone spoke to you directly".
- Rules text (classic): a short paragraph on open speech, whispers, the pool and quick replies,
  with the numbers from settings.
- Event text: `said` variants (open to all, open to a person, private, quick), wording in
  `event_text.yaml`.

### Settings (RulesConfig, shown in the new-game screen)

- `chatter_pool` (default 3, "Free messages"): how many free messages a player can save up.
- `chatter_refill_ticks` (default 2, "Free message refill"): ticks to get one back.
- `quick_replies` (default on, "Quick replies"): whether a player spoken to directly may answer
  right away.

### Chat box (play screen)

```
┌ Mess Hall · here: Owen, Juniper, Arthur ─────── [All|To me|Private] ┐
│ t12  Owen → everyone: Anyone seen the reactor logs?                 │
│ t12  Juniper whispered to Arthur                                    │
│ t13  You → Owen (private): I was in Cargo the whole time.           │
│ t13  Owen → you (private): Prove it.                                │
├─────────────────────────────────────────────────────────────────────┤
│ To [Everyone ▾]   ☐ Private          Free messages ●●○  +1 in 2 ticks│
│ [ Say something…                                          ] [Say]   │
└─────────────────────────────────────────────────────────────────────┘
```

- "To": Everyone, plus the people in the room. "Private" can be ticked only with a person.
- On your turn, Say holds the message ("goes out with your action"); it is sent with the action
  you pick. To only talk, pick Wait.
- Between turns (owner: "A"): the human may press Say at any time, for example halfway through a
  long task. That asks the human seat for a decision at the next tick (a new wake-up reason,
  `wants_to_talk`, human seats only); the message goes out as that tick's free message and the
  current action keeps running unless the human picks another. AI seats are unchanged: they are
  asked whenever something happens anyway.
- Empty pool: the button reads "Say (uses your turn)" and the message becomes your action.
- Spoken to directly: a strip above the box, "Owen asked you something. Reply now (free) / Skip",
  with To preset to the speaker and Private matching how they spoke.
- The conversation shows everything you heard, newest last, filters All / To me / Private.
- Dark room: To offers only Everyone ("too dark to see who's here"); lines show "someone".
- The message cards for talk/share/ask/accuse disappear from the action list.

### Review and transcript

- Transcript, live view and review show `said` lines; the full review shows private ones too.
- The "private conversations" view of the review groups `said` private messages by pair
  (replacing today's `private_message` grouping; old logs still group as before).

## Left to the builder

- Exact field names of the pool state, the refill mechanics, and the event used to spend from it.
- Whether the free message and `say` share one validation path (they should).
- How the RandomSeat (bots) uses `say` and free messages (seeded; the bots-classic hash changes
  and is re-pinned after checking).
- The CLI agent client (`docs/playing-as-a-cli-agent.md`) gains the `say` field and quick reply
  turns; docs and help texts updated.
