"""Ganadores reales de los premios individuales (votación de cada temporada y MVP de las Finales, Basketball-Reference).

No es `/awards/{award}/{season}` (F2/F3, T-20/T-21): esa ruta será el ranking del modelo con su reparto de pesos.
"""
from __future__ import annotations

from typing import Annotated, get_args

from fastapi import APIRouter, Query

from src.api.db import rows, scalar
from src.api.routes import Db, PageParams
from src.api.schemas import AwardCode, AwardWinner, Page

router = APIRouter(tags=["premios"])

# lista cerrada (FastAPI rechaza el resto con 422) y, en este orden, el de cada temporada en la respuesta
AWARDS = list(get_args(AwardCode))

# Los votados que ganaron y el MVP de las Finales, sin votación (Basketball-Reference no la recoge) y con el equipo
# con el que jugó la final, que manda sobre los de la temporada regular. Solo constantes en el SQL.
WINNERS = """
    SELECT season, award, player_id, player_name, award_share, first_place_votes, NULL::VARCHAR[] AS finals_team
    FROM fact_award_vote WHERE winner
    UNION ALL
    SELECT season, 'finals_mvp', player_id, player_name, NULL, NULL, [team_abbr] FROM fact_finals_mvp"""

# El 2.º y el 3.º de cada votación: puesto como en Basketball-Reference, los empatados lo comparten y se saltan los
# siguientes (DPOY 1983: cuatro 3.º; MIP 2010: tres 2.º y ningún 3.º). Primero el ganador (con empate en el 1.º, mejor
# novato de 2000, el siguiente es 3.º) y luego por puntos, no por cuota: viene redondeada a tres decimales y daría
# empates falsos (MVP 2002: 17 y 16 puntos, los dos con 0,013). Necesita el CTE `teams`.
PODIUM = """
    SELECT r.season, r.award,
           list({'rank': r.rank, 'player_id': r.player_id, 'player_name': r.player_name,
                 'teams': COALESCE(t.teams, []), 'first_place_votes': r.first_place_votes}
                ORDER BY r.rank, r.player_name, r.player_id) AS runners_up
    FROM (SELECT season, award, player_id, player_name, first_place_votes, points_won, COALESCE(winner, FALSE) AS won,
                 rank() OVER (PARTITION BY season, award ORDER BY won DESC, points_won DESC NULLS LAST) AS rank
          FROM fact_award_vote) r
    LEFT JOIN teams t USING (season, player_id)
    WHERE r.rank BETWEEN 2 AND 3 AND NOT r.won AND r.points_won IS NOT NULL
    GROUP BY r.season, r.award"""


@router.get("/award-winners", response_model=Page[AwardWinner])
def award_winners(page: PageParams, db: Db,
                  award: Annotated[AwardCode | None, Query(description="Solo este premio")] = None,
                  season: Annotated[int | None, Query(ge=1947, le=2100, description="Solo esta temporada")] = None):
    """Ganadores de MVP, MVP de las Finales, mejor defensor, mejor novato, sexto hombre, más mejorado y Clutch, de la
    temporada más reciente a la más antigua y, dentro de cada una, en ese orden. Con empate (mejor novato de 2000), los
    dos. Traspasados: `teams[]` con sus equipos reales de esa temporada regular, en orden (Mutombo 2001: ATL y PHI).
    MVP de las Finales: `teams[]` es el equipo con el que jugó la final (Jerry West 1969: LAL, que la perdió).
    `runners_up`: el 2.º y el 3.º de esa votación, con sus equipos y sus votos al primer puesto (los empatados
    comparten puesto)."""
    filters, params = "", []
    if award is not None:
        filters, params = filters + " AND award = ?", [*params, award]
    if season is not None:
        filters, params = filters + " AND season = ?", [*params, season]
    items = rows(db, f"""
        WITH teams AS (  -- equipos de cada temporada regular: los de un traspasado en orden (stint) o el único
            SELECT season, player_id,
                   COALESCE(list(team_abbr ORDER BY stint) FILTER (WHERE NOT is_season_total),
                            list(team_abbr) FILTER (WHERE is_season_total)) AS teams
            FROM fact_player_season WHERE season_type = 'regular' GROUP BY season, player_id
        ), w AS ({WINNERS}), podium AS ({PODIUM})
        SELECT w.season, w.award, w.player_id, w.player_name, COALESCE(w.finals_team, t.teams, []) AS teams,
               w.award_share, w.first_place_votes, COALESCE(p.runners_up, []) AS runners_up
        FROM w LEFT JOIN teams t USING (season, player_id) LEFT JOIN podium p USING (season, award)
        WHERE TRUE{filters}
        ORDER BY w.season DESC, list_position(?, w.award), w.player_name, w.player_id
        LIMIT ? OFFSET ?""", [*params, AWARDS, page.limit, page.offset])
    total = scalar(db, f"SELECT COUNT(*) FROM ({WINNERS}) WHERE TRUE{filters}", params)
    return {"items": items, "total": total}
