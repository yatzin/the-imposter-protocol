<!-- Editing notes (never sent): the introduction step, once per player before the game starts, in speaking order. -->
Introduce yourself to everyone, as your character. Reply with exactly one JSON object and nothing else. Fields:
- "reasoning": a one-sentence note to yourself about your choice (other players never see it).
- "speech": your introduction, in your character's voice: two to four short sentences, at most ${speech_cap} characters. Present yourself the way your character wants the others to see them, and share what your character would share. Give away nothing secret: not your role and not your secret. Use an empty string to pass.

Example:
{"reasoning": "<short note>", "speech": "<your introduction>"}
