It is your turn to speak in the meeting. Reply with exactly one JSON object and nothing else. Fields:
- "reasoning": a one-sentence note to yourself about your choice (other players never see it).
- "speech": what you say to everyone. Be concise: two or three short sentences, at most ${speech_cap} characters. Put your main point first. Talk like a person, not a report: plain words, rough times ("just after the meeting", not tick numbers), and say when you are unsure. Use an empty string to pass.
- "address": optional. The id of one player you speak to directly; they get to reply next.
- "raise_hand": optional. {"reason": "..."} to ask for an extra turn later.
${show_proof_field}
${meeting_power_field}
- "beliefs": optional. Your current opinion of other players by id: {"<id>": {"suspicion": 0-100, "trust": 0-100, "note": "..."}}.

Example:
{"reasoning": "<short note>", "speech": "<what you say>", "address": "<player>", "beliefs": {"<player>": {"suspicion": 65, "trust": 20, "note": "<why>"}}}
