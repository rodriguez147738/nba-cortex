---
name: data-contracts
description: >
  Convenciones de datos y cómo añadir o cambiar una tabla Silver/Gold con su contrato Pandera.
  Úsala al crear o modificar tablas, columnas o claves.
---
# Convenciones
- `season` = año de cierre (2026 = 2025-26). `season_type` ∈ {regular, playoffs, play_in}.
- `player_id` = ID Basketball-Reference; `nba_person_id` = ID NBA; cruce en `silver.player_xref`.
- `team_abbr` = abreviatura BBRef de esa temporada; `franchise_id` = ID NBA estable.
- Porcentajes en 0–1; columnas snake_case; solo NBA/BAA (sin ABA).

# Añadir una tabla Silver
1. Función `build_<tabla>(con) -> pd.DataFrame` en el módulo de `src/silver/` que corresponda.
2. Esquema `<TABLA>_SCHEMA` en `src/silver/schemas.py`: tipos, nulos, rangos y `unique=[clave]`.
3. Regístrala en `SILVER_TABLES` de `src/silver/build.py` (nombre, función, esquema).
4. Test unitario con datos sintéticos + test de datos (`@pytest.mark.data`) con sus invariantes.
5. Documenta la tabla en `docs/contratos_gold.md` si llega a Gold.

# Cambiar Gold
Gold es contrato con ML (Codex) y API: cualquier cambio de columnas o claves exige PR revisada por Codex.
