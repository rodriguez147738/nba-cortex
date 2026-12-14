"""Normalización de nombres para cruzar jugadores y equipos entre fuentes."""
from __future__ import annotations

import re
import unicodedata

# Sufijos detrás del nombre ("Gary Payton II"); al principio es un nombre de pila ("J.R. Smith" -> "jr smith")
_SUFFIXES = re.compile(r"(?<=[\s,])(jr|sr|ii|iii|iv|v)\b\.?", re.I)
_NON_ALNUM = re.compile(r"[^a-z0-9 ]+")
_SPACES = re.compile(r"\s+")
# Letras que NFKD no descompone en letra + acento ("Pleiß" quedaría "plei" y "Aşık", "as k"; T-05). También las usa
# la búsqueda de jugadores de la API (src/api/routes/players.py).
SPECIAL_LETTERS = {"ß": "ss", "ẞ": "SS", "ı": "i", "ð": "d", "Ð": "D", "đ": "d", "Đ": "D", "þ": "th", "Þ": "Th",
                   "ø": "o", "Ø": "O", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "ł": "l", "Ł": "L"}
_LETTERS = str.maketrans(SPECIAL_LETTERS)


def strip_accents(text: str) -> str:
    text = text.translate(_LETTERS)
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_name(name: str | None) -> str:
    """'Nikola Jokić' -> 'nikola jokic'; 'Gary Payton II' -> 'gary payton'; "D'Angelo" -> 'dangelo'."""
    if not name or not isinstance(name, str):
        return ""
    text = strip_accents(name).lower().replace("*", "")
    # sin espacios delante: "J.R." al principio tiene que seguir siendo el nombre de pila
    text = text.replace("'", "").replace("’", "").replace(".", "").strip()
    text = _SUFFIXES.sub(" ", text)
    text = _NON_ALNUM.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def season_from_game_id(game_id: str) -> int:
    """ID oficial NBA '0022400123': dígitos 4-5 = año de inicio de temporada (24 -> 2024-25 -> season 2025)."""
    yy = int(str(game_id).zfill(10)[3:5])
    return 1901 + yy if yy >= 46 else 2001 + yy


GAME_TYPE_BY_PREFIX = {"2": "regular", "4": "playoffs", "5": "play_in"}


def season_type_from_game_id(game_id: str) -> str | None:
    """Tercer dígito del ID NBA: 1 pretemporada, 2 regular, 3 All-Star, 4 playoffs, 5 play-in, 6 final NBA Cup.
    Devuelve None para los tipos que no cuentan en las estadísticas oficiales."""
    return GAME_TYPE_BY_PREFIX.get(str(game_id).zfill(10)[2])
