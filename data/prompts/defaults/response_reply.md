You were addressed directly and get a reply turn. Reply with exactly one JSON object and nothing else. Fields:
- "reasoning": a one-sentence note to yourself about your choice (other players never see it).
- "speech": your reply to everyone. Be concise: two or three short sentences, at most ${speech_cap} characters. Put your main point first. Use an empty string to pass.
- "address": optional. The id of one player you speak to directly.
${meeting_power_field}
- "beliefs": optional. Your current opinion of other players by id: {"<id>": {"suspicion": 0-100, "trust": 0-100, "note": "..."}}.

Example:
{"reasoning": "<short note>", "speech": "<your reply>", "beliefs": {}}
