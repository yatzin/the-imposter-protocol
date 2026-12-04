Your raised hand is up: you get an extra turn to speak. Reply with exactly one JSON object and nothing else. Fields:
- "reasoning": a one-sentence note to yourself about your choice (other players never see it).
- "speech": what you say to everyone. Be concise: two or three short sentences, at most ${speech_cap} characters. Put your main point first. Use an empty string to pass.
- "address": optional. The id of one player you speak to directly; they get to reply next.
${meeting_power_field}
- "beliefs": optional. Your current opinion of other players by id: {"<id>": {"suspicion": 0-100, "trust": 0-100, "note": "..."}}.

Example:
{"reasoning": "<short note>", "speech": "<what you say>", "beliefs": {"<player>": {"suspicion": 40, "note": "<why>"}}}
