Reply with exactly one JSON object and nothing else. Fields:
- "reasoning": a one-sentence note to yourself about your choice (other players never see it).
- "action": required. The action to take now: {"type": "<an allowed action type>", "args": {...}}, using only the actions and arg values listed under "Allowed actions".
- "say": optional. A free message that does not use your action: {"to": "<a player id from the say action's list, or null for everyone here>", "private": false, "text": "<what you say>"}. Set "private" to true only with a "to"; others then see that you whispered, not what. It uses up one of your free messages and is cut to ${message_max} characters. If you have none left, use the say action instead.
- "plan": optional. A short note on what you intend to do next.
- "beliefs": optional. Your current opinion of other players by id: {"<id>": {"suspicion": 0-100, "trust": 0-100, "note": "..."}}. Include only players you have an opinion about.

Example:
{"reasoning": "<short note>", "action": {"type": "do_task", "args": {"station": "<station id from Allowed actions>"}}, "say": {"to": null, "private": false, "text": "<what you say>"}, "plan": "<what you will do next>", "beliefs": {"<player>": {"suspicion": 20, "trust": 60, "note": "<why>"}}}
