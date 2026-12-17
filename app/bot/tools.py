"""Tools the bot agent can call during a turn.

Each tool reads the game (or acts in it) and returns a small JSON-able dict that
is sent back to the model. Players are referred to by nickname, because that's
all the model ever sees.
"""

import re
from typing import TYPE_CHECKING

from app.game.models import Game, Phase
from app.llm.base import ToolCall, ToolSpec

if TYPE_CHECKING:
    from app.game.room import Room

RECENT_MESSAGES = 15


def mentions_player(text: str, nickname: str) -> bool:
    """True if `text` names the player, by full nickname or just the animal ("fox")."""
    animal = nickname.split()[-1]
    pattern = rf"\b({re.escape(nickname)}|{re.escape(animal)})\b"
    return re.search(pattern, text, re.IGNORECASE) is not None


# ---------------------------------------------------------------- read-only tools

def get_game_state(game: Game, bot_id: str) -> dict:
    by_id = game.players
    state = {
        "phase": game.phase.value,
        "round": game.round,
        "your_nickname": by_id[bot_id].nickname,
        "players_still_in": [p.nickname for p in game.alive_players],
        "eliminated": [{"nickname": p.nickname, "round": p.eliminated_round}
                       for p in game.players.values() if not p.alive],
        "question_this_round": game.prompt_question,
        "recent_messages": [{"from": by_id[m.player_id].nickname, "text": m.text}
                            for m in game.messages[-RECENT_MESSAGES:]],
    }
    if game.phase in {Phase.DISCUSSION, Phase.VOTE} and game.minigame_answers:
        state["rapid_fire_answers"] = {
            by_id[pid].nickname: dict(zip(game.minigame_questions, answers))
            for pid, answers in game.minigame_answers.items()
        }
    return state


def recall_persona_facts(game: Game, bot_id: str) -> dict:
    """Everything the bot has said so far, so it doesn't contradict itself."""
    said = [{"round": m.round, "text": m.text} for m in game.messages if m.player_id == bot_id]
    return {"things_you_already_said": said or "nothing yet"}


def get_suspicion(game: Game, bot_id: str) -> dict:
    """How much the other players suspect the bot so far.

    Return a dict like:
        {"times_mentioned": 3,
         "votes_against_you": 1,
         "recent_mentions": [{"from": "Red Owl", "text": "fox is sus"}]}

    - times_mentioned: messages from OTHER players that mention the bot.
    - votes_against_you: votes aimed at the bot in all past rounds.
    - recent_mentions: the last 3 of those messages (who said it, and what).
    """
    nickname = game.players[bot_id].nickname
    mentions = [m for m in game.messages
                if m.player_id != bot_id and mentions_player(m.text, nickname)]
    votes_against = sum(
        1 for elimination in game.eliminations
        for target in elimination.votes.values() if target == bot_id
    )
    return {
        "times_mentioned": len(mentions),
        "votes_against_you": votes_against,
        "recent_mentions": [{"from": game.players[m.player_id].nickname, "text": m.text}
                            for m in mentions[-3:]],
    }


# ---------------------------------------------------------------- the toolbox

SPECS = {
    "get_game_state": ToolSpec(
        "get_game_state",
        "Get the current phase, round, who is still in, who was eliminated, recent chat, "
        "and (after the rapid-fire round) everyone's yes/no answers.",
        {"type": "object", "properties": {}},
    ),
    "get_suspicion": ToolSpec(
        "get_suspicion",
        "Check how suspicious the other players are of you: how often they mention you, "
        "how many votes you've had, and their latest comments about you.",
        {"type": "object", "properties": {}},
    ),
    "recall_persona_facts": ToolSpec(
        "recall_persona_facts",
        "Recall everything you've already said in this game, so you stay consistent.",
        {"type": "object", "properties": {}},
    ),
    "cast_vote": ToolSpec(
        "cast_vote",
        "Vote to eliminate a player. Only works during the vote. You can't vote for yourself.",
        {"type": "object",
         "properties": {"nickname": {"type": "string", "description": "Exact nickname, e.g. 'Red Owl'"}},
         "required": ["nickname"]},
    ),
}


class BotTools:
    """The tools available to one bot in one room."""

    def __init__(self, room: "Room", bot_id: str):
        self.room = room
        self.bot_id = bot_id

    def specs(self) -> list[ToolSpec]:
        names = ["get_game_state", "get_suspicion", "recall_persona_facts"]
        if self.room.game.phase == Phase.VOTE:
            names.append("cast_vote")
        return [SPECS[n] for n in names]

    async def run(self, call: ToolCall) -> dict:
        """Run one tool call. Errors go back to the model as data, never crash the turn."""
        game = self.room.game
        try:
            match call.name:
                case "get_game_state":
                    return get_game_state(game, self.bot_id)
                case "get_suspicion":
                    return get_suspicion(game, self.bot_id)
                case "recall_persona_facts":
                    return recall_persona_facts(game, self.bot_id)
                case "cast_vote":
                    return await self._cast_vote(str(call.args.get("nickname", "")))
                case _:
                    return {"error": f"No tool called {call.name}."}
        except Exception as error:  # a buggy tool must not break the bot's turn
            return {"error": f"{type(error).__name__}: {error}"}

    async def _cast_vote(self, nickname: str) -> dict:
        target = next((p for p in self.room.game.alive_players
                       if p.nickname.lower() == nickname.strip().lower()), None)
        if target is None:
            return {"error": f"No player still in called '{nickname}'."}
        error = await self.room.act(self.bot_id, {"type": "vote", "target": target.id})
        return {"error": error} if error else {"ok": True, "voted_for": target.nickname}
