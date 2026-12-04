Discussion is over: cast your vote. Reply with exactly one JSON object and nothing else. Fields:
- "reasoning": a one-sentence note to yourself about your choice (other players never see it).
- "vote": the id of an alive player to eject, or "skip". Vote someone out only for something specific: what you saw yourself, or a real contradiction you checked against what they actually said. "Their story is hard to prove" or "the others suspect them" is not enough: then vote skip.
${vote_power_field}
${meeting_power_field}
- "beliefs": optional. Your current opinion of other players by id: {"<id>": {"suspicion": 0-100, "trust": 0-100, "note": "..."}}.

Example:
{"reasoning": "<short note>", "vote": "<player, or skip>", "beliefs": {}}
