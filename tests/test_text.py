import pytest

from src.common.text import normalize_name, season_from_game_id, season_type_from_game_id


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Nikola Jokić", "nikola jokic"),
        ("Gary Payton II", "gary payton"),
        ("Larry Nance Jr.", "larry nance"),
        ("D'Angelo Russell", "dangelo russell"),
        ("Kareem Abdul-Jabbar*", "kareem abdul jabbar"),
        ("  Luka   Dončić ", "luka doncic"),
        ("Tibor Pleiß", "tibor pleiss"),
        ("Ömer Aşık", "omer asik"),
        ("Pétur Guðmundsson", "petur gudmundsson"),
        ("Nikola Đurišić", "nikola durisic"),
        ("TIBOR PLEIẞ", "tibor pleiss"),
        ("J.R. Smith", "jr smith"),              # al principio es el nombre de pila, no un sufijo
        ("  J.R. Smith", "jr smith"),
        ("Tim Hardaway Jr.", "tim hardaway"),
        ("Smith, Jr.", "smith"),
        (None, ""),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


@pytest.mark.parametrize(
    "game_id, season",
    [("0024600001", 1947), ("0029900001", 2000), ("0021900001", 2020), ("0042500101", 2026), ("22600231", 2027)],
)
def test_season_from_game_id(game_id, season):
    assert season_from_game_id(game_id) == season


@pytest.mark.parametrize(
    "game_id, kind",
    [("0022400001", "regular"), ("0042400101", "playoffs"), ("0052400101", "play_in"),
     ("0012400001", None), ("0032400001", None), ("0062400001", None)],
)
def test_season_type_from_game_id(game_id, kind):
    assert season_type_from_game_id(game_id) == kind
