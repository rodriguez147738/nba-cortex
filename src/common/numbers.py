"""Conversión de texto a número compartida por Silver y por el control de sustitución de Bronze.

Que las dos capas usen las MISMAS funciones garantiza que "valor conocido" signifique lo mismo al proteger Bronze
(src/ingestion/scrape_bbref.py) y al construir Silver (5ª revisión de Codex: '82%' o '8 2' pasaban el control de
Bronze como números pero Silver los convertía en nulos).
"""
from __future__ import annotations

import pandas as pd


def to_number(s: pd.Series) -> pd.Series:
    """Estadísticas: solo números tal cual ('82', '.380', '-0.2'). '82%', '8 2' o '82,' son nulos."""
    return pd.to_numeric(s, errors="coerce")


def money(s: pd.Series) -> pd.Series:
    """Importes de BBRef y Kaggle: '$30,666,666' -> 30666666. '20%' o '--' son nulos."""
    return pd.to_numeric(s.astype(str).str.replace(r"[$,\s]", "", regex=True), errors="coerce")
