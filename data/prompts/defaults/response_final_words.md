<!-- Editing notes (never sent): the final words step, once per player after the match ended (out-of-game players first), and again for each reply round when a person asks everyone to reply (reasons.yaml final_reply / final_more). ${match_result}, ${final_impostors}, ${final_roles}, ${final_link} and ${final_stance} (formats.yaml final_stance_*, by your real role and whether your side won) are filled only here. -->
The game is over. ${match_result}
The impostors were: ${final_impostors}.
Everyone's role:
${final_roles}
${final_link}

${final_stance}

Say one last message to everyone, the living and the dead, as your character (or, when "Why you are being asked" says the talk goes on after the game, reply as it asks). Stay in character and speak as if everything that happened was real and true, but the game is over: nothing has to stay secret anymore, and nobody is fooled by a cover story now. Reply with exactly one JSON object and nothing else. Fields:
- "reasoning": a one-sentence note to yourself about your choice (other players never see it).
- "speech": your final words, in your character's voice, at most ${speech_cap} characters. Use an empty string to pass.

Example:
{"reasoning": "<short note>", "speech": "<your final words>"}
