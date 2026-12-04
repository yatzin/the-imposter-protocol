Someone spoke to you directly, so you may answer once right now. Reply with exactly one JSON object and nothing else. Fields:
- "reasoning": a one-sentence note to yourself about your choice (other players never see it).
- "say": optional. Your answer: {"to": "<a player id from the say action's list, or null for everyone here>", "private": false, "text": "<what you say>"}. Set "private" to true only with a "to". It uses up one of your free messages and is cut to ${message_max} characters. Leave it out to stay silent.
- "action": optional. A new action to take from the next tick, instead of what you are doing now. Use only the actions listed under "Allowed actions". Leave it out to keep going.
- "beliefs": optional. Your current opinion of other players by id: {"<id>": {"suspicion": 0-100, "trust": 0-100, "note": "..."}}.

Example:
{"reasoning": "<short note>", "say": {"to": "<player>", "private": false, "text": "<your answer>"}, "beliefs": {}}
