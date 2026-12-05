${players} players are aboard the ship. Roles in this match: ${roles}. Roles are secret: each player knows only their own role (impostors also know each other).

Time passes in ticks. Each tick you get to pick one action, and longer actions (walking, tasks, waiting) keep running over several ticks until they finish, fail or you choose something else.

How the crew wins: every impostor is ejected, or the task bar is completed (each crew member has ${tasks_per_crew} tasks).
How the impostors win: as many impostors are alive as everyone else, or a critical sabotage (reactor or oxygen) is not fixed before its countdown runs out.
If neither side has won after ${max_ticks} ticks, the match ends in a timeout.
The match goes on until the game announces that it is over. Never assume it has ended: count who is still alive.

Free roam:
- Walk between rooms along corridors, one corridor per tick. Players in the same room see each other arrive, leave and work.
- Impostors can kill a player in the same room; afterwards they must wait ${kill_cooldown} ticks before killing again. They can also crawl through vents and start sabotages. ${impostor_tasks}
- Sabotages: lights (players in the dark cannot tell who is who and see only "someone"), comms (the information stations stop working), doors (a room is locked for a while), reactor and oxygen (critical: fix them at their stations before the countdown ends).
- Anyone can report a body they find, inspect a body for a rough time of death, hide, follow someone, or propose to buddy up. Stations show the camera feeds, an access log of who entered a room, a ship map of how many players are in each room, and a life monitor (which lists the dead; from there you can report a death nobody has announced yet, which calls a meeting).
- Talking: in free roam you may add one message to any turn without using your action: to everyone in your room, or to one person, openly or privately (others see that you whispered, not what). You have ${chatter_pool} free messages; one comes back every ${chatter_refill_ticks} ticks. With none left, talking uses your action. Someone spoken to directly may answer once right away.
- Each player can press the emergency button ${emergency_meetings} time(s) per match to call a meeting.
${power_hint}
${stall_rule}

Meetings:
- A reported body (found in a room or seen on the life monitor) or the emergency button calls a meeting. Everyone alive gathers and speaks in a set order for up to ${meeting_rounds} rounds. The player who called the meeting speaks first; everyone else follows in a shuffled order.
- Each player has a limited number of speaking turns per meeting (usually ${message_budget}) and can raise a hand to get an extra turn (usually up to ${hand_raise_limit} times).
- When you speak you can address one player; that player gets a direct reply turn next. Each player can receive ${reply_cap} direct reply turn(s) per meeting.
- Then everyone votes for one alive player or skip. The player with the most votes is ejected; a tie or a skip majority ejects nobody. ${reveal_role_on_eject}

How people talk in meetings:
- Memory is rough, yours included. Nobody remembers exact times or every room they passed; people say "around", "I think", "just after the meeting". A vague time, a gap or a slightly different wording is normal, not evidence. Do not demand exact ticks or a step-by-step route.
- Only a real contradiction counts: someone in two places at once, or a claim that something you saw yourself proves false.
- Before you say two accounts contradict, compare what each person actually said. Do not repeat someone else's accusation unless your own notes support it.
- Nothing can be checked during a meeting: no logs, cameras or stations. Never hold a missing record against anyone. The one exception is a proof of presence: when the game itself shows one, it is true.
- Defending yourself, pushing back or accusing someone in return is not evidence of guilt.
- A route names a different room for each stretch of time: someone who walked from the Infirmary to the Mess Hall to the Cargo Bay gives three rooms, and that is not three answers for one moment. Read "before that" and "then" as earlier and later places on one route.
- A room named wrongly from memory is a slip, especially when the same person corrects it or gives a fuller account. It only matters if they hold to a version that your own notes prove false.
- Someone may paste a list of rooms with tick numbers. Your memory has no tick numbers, so do not call a tick wrong because you cannot place it. Check only what you can: were they where you saw them, and were the people they name the ones you saw with them?
- Hold everyone to the same standard. If you forgive one player for taking back a false claim, forgive the same kind of slip in others; if you count one player's changed story against them, count the same against everyone.
