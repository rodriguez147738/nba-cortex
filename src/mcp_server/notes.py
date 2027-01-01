"""Búsqueda en el glosario (el RAG de F5): qué significa una estadística, desde cuándo existe y qué límites tienen los
datos. Lo que se recupera son las fichas de `docs/glosario.md`, escritas por el equipo para quien pregunta; las cifras
salen de las demás herramientas, nunca de aquí. Las notas técnicas (`docs/arquitectura_datos.md`, cobertura) no entran:
hablan de tablas y de años de cierre, y daban respuestas confusas. Lo útil de ellas está contado en el glosario.

La búsqueda es léxica (TF-IDF de grupos de letras): son unas decenas de fichas llenas de siglas (TS%, VORP), la consulta
la escribe un modelo que ya conoce el vocabulario, y así no hay que mandar nada a otro servicio ni mantener un índice.
Los grupos de letras hacen que dé igual el plural, los acentos o una errata.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from src.common import paths
from src.common.text import strip_accents

GLOSSARY = paths.DOCS_DIR / "glosario.md"
MIN_SCORE = 0.06  # por debajo, el parecido es casualidad
WORD = re.compile(r"[\w%/+-]+")  # «TS%», «3P%» y «+/-» enteras; «(DPOY)», sin los paréntesis


@dataclass(frozen=True)
class Note:
    title: str
    text: str


def split(markdown: str) -> list[Note]:
    """Las fichas: cada título `###` con su texto, hasta el título siguiente."""
    _, *parts = re.split(r"^### +(.+?) *$", markdown, flags=re.MULTILINE)
    texts = (re.split(r"^## ", text, flags=re.MULTILINE)[0].strip() for text in parts[1::2])
    return [Note(title, text) for title, text in zip(parts[::2], texts, strict=True)]


def grams(text: str) -> Counter[str]:
    """Cuántas veces sale cada grupo de 2 a 5 letras, palabra a palabra, sin mayúsculas ni acentos."""
    words = (f" {word} " for word in WORD.findall(strip_accents(text).lower()))
    return Counter(word[i:i + n] for word in words for n in range(2, 6) for i in range(len(word) - n + 1))


Vector = dict[str, float]


def weigh(counts: Counter[str], idf: Vector) -> Vector:
    """TF-IDF de longitud 1: pesa más lo que se repite en el texto y sale en pocas fichas. Lo que no sale en ninguna,
    nada."""
    weights = {g: (1 + math.log(n)) * idf[g] for g, n in counts.items() if g in idf}
    length = math.sqrt(sum(w * w for w in weights.values()))
    return {g: w / length for g, w in weights.items()}


@lru_cache(maxsize=1)
def _index() -> tuple[list[Note], list[Vector], Vector]:
    """Las fichas, su vector y el peso de cada grupo de letras. Se hace una vez por proceso."""
    notes = split(GLOSSARY.read_text(encoding="utf-8"))
    # el título dos veces: es lo que mejor dice de qué va
    counts = [grams(f"{n.title}\n{n.title}\n{n.text}") for n in notes]
    found_in = Counter(g for c in counts for g in c)
    idf = {g: math.log((1 + len(notes)) / (1 + n)) + 1 for g, n in found_in.items()}
    return notes, [weigh(c, idf) for c in counts], idf


def search(query: str, limit: int = 4) -> list[Note]:
    """Las fichas que más se parecen a la consulta, de la mejor a la peor. Ninguna, si nada se parece."""
    notes, vectors, idf = _index()
    asked = weigh(grams(query), idf)
    scores = [sum(w * vector.get(g, 0.0) for g, w in asked.items()) for vector in vectors]
    best = sorted(range(len(notes)), key=lambda i: (-scores[i], i))[:limit]
    return [notes[i] for i in best if scores[i] >= MIN_SCORE]
