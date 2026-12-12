"""Vote counting for the vote phase."""

from collections import Counter


def tally_votes(votes: dict[str, str]) -> str | None:
    """Return the id of the player to eliminate, or None if nobody is.

    `votes` maps voter id -> the id they voted for, e.g.
        {"p1": "p3", "p2": "p3", "p4": "p1"}  ->  "p3"   (2 votes beats 1)
        {"p1": "p3", "p3": "p1"}              ->  None   (tie: 1 vs 1)
        {}                                    ->  None   (nobody voted)

    Rules: most votes is eliminated; a tie for the most votes means nobody is.
    """
    if not votes:
        return None

    counts = Counter(votes.values())  # targets are the values; voters are the keys
    top = max(counts.values())
    leaders = [target for target, count in counts.items() if count == top]

    return leaders[0] if len(leaders) == 1 else None
