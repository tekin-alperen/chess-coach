import pytest

from app.tempo import GROUPS, ORDER, RULES, TIPS, group_of, in_time_trouble


@pytest.mark.parametrize("time_class, group", [
    ("ultraBullet", "bullet"),
    ("bullet", "bullet"),
    ("blitz", "blitz"),
    ("rapid", "rapid"),
    ("classical", "rapid"),
    ("daily", "daily"),
    ("correspondence", "daily"),
])
def test_group_of_maps_site_time_classes(time_class, group):
    assert group_of(time_class) == group


@pytest.mark.parametrize("time_class", [None, "", "unknown"])
def test_group_of_falls_back_to_blitz(time_class):
    assert group_of(time_class) == "blitz"


def test_every_group_has_rules_and_tips_for_every_category():
    categories = set(TIPS["blitz"])
    for group in ORDER:
        assert group in RULES
        assert set(TIPS[group]) == categories
    assert set(GROUPS.values()) == set(ORDER)


def test_stricter_time_controls_count_only_bigger_mistakes():
    drops = [RULES[g]["min_drop"] for g in ("bullet", "blitz", "rapid")]
    assert drops == sorted(drops, reverse=True)


@pytest.mark.parametrize("group, clock, start, expected", [
    ("bullet", 9.9, 60, True),      # under the 10 s floor
    ("bullet", 10, 60, False),      # exactly at the floor, and above 15% of 60 s
    ("bullet", 12, 120, True),      # above 10 s but under 15% of 120 s
    ("blitz", 19, 180, True),
    ("blitz", 25, 180, False),
    ("blitz", 25, 300, True),       # 10% of 300 s is 30 s
    ("rapid", 59, 600, True),
    ("rapid", 61, 600, False),
    ("rapid", 61, None, False),     # unknown start: only the absolute floor applies
])
def test_in_time_trouble(group, clock, start, expected):
    assert in_time_trouble(group, clock, start) is expected


def test_no_time_trouble_without_a_clock():
    assert in_time_trouble("daily", 1, 86400) is False
    assert in_time_trouble("blitz", None, 180) is False
