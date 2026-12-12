from app.game.votes import tally_votes


def test_clear_winner_is_eliminated():
    votes = {"p1": "p3", "p2": "p3", "p4": "p1"}
    assert tally_votes(votes) == "p3"


def test_two_way_tie_eliminates_nobody():
    votes = {"p1": "p3", "p2": "p3", "p3": "p1", "p4": "p1"}
    assert tally_votes(votes) is None


def test_no_votes_eliminates_nobody():
    assert tally_votes({}) is None


def test_tie_below_the_top_does_not_matter():
    votes = {"p1": "p3", "p2": "p3", "p3": "p1", "p4": "p2"}
    assert tally_votes(votes) == "p3"


def test_single_vote_eliminates_its_target():
    assert tally_votes({"p1": "p2"}) == "p2"
