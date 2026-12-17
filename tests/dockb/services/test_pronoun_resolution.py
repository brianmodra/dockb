"""The gender a pronoun agrees with."""

from dockb.services.speakers import pronoun_gender


def test_pronoun_gender_maps_known_pronouns() -> None:
    assert pronoun_gender("She") == "female"
    assert pronoun_gender("him") == "male"
    assert pronoun_gender("they") is None
