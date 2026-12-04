<!-- Editing notes (never sent): this text is sent on every turn after the first one of an ongoing conversation. ${new_events} lists what happened since the player's last turn; the earlier turns are already in the conversation. ${name} placeholders are filled in; a line is dropped entirely if any placeholder on it is empty, and a heading whose section ends up empty is dropped too. -->
## Since your last turn
${new_events}

## Right now
Tick ${tick}. Phase: ${phase}. You are in ${room}.
Players: ${roster}
Also here: ${here}
Tasks still to do: ${tasks_todo}
Tasks finished: ${tasks_done}
Current action in progress: ${intent}
Your kill is ready in ${kill_ready_in} tick(s) (0 means ready now).
Emergency meetings you can still call: ${emergency_left}
Free messages left: ${chatter_left} (next one in ${chatter_next} tick(s))
Free messages left: ${chatter_full} (the most you can hold)

## Your powers
${powers}

## Your notes on players (from your earlier answers)
${beliefs}

## Meeting
Called by ${meeting_caller} (${meeting_reason}).
Body found: ${meeting_body}
Discussion round: ${meeting_round}
Alive players (valid vote targets): ${meeting_alive}
Speaking order: ${meeting_rotation}
Raised hands waiting to speak: ${meeting_hands}

## Why you are being asked
${reason}
Names other players have already chosen: ${taken_names}
${words_instructions}

## Allowed actions (each line: action type, what it does, and its args with the allowed values)
${actions}

## How to answer
${response_format}

${retry}
