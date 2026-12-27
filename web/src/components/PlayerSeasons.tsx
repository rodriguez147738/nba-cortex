import { useState, type ReactNode } from 'react'

import type { PlayerCareer, PlayerDetail, PlayerSeason } from '../api/types.gen'
import { int, num, pct, seasonLabel } from '../lib/format'
import { shots, shotsPerGame } from '../lib/games'
import { isTradedPart, isTradedTotal } from '../lib/players'
import { SeasonLink, TeamLink } from './links'
import { StatTable, type Column } from './StatTable'
import { Segmented } from './Tabs'

// lo que comparten una temporada y la carrera (la API los da con los mismos nombres): sus columnas sirven para las dos
type StatLine = Omit<PlayerCareer, 'season_type' | 'n_seasons'>
type Stat = keyof StatLine
type View = 'per_game' | 'totals'
type SeasonType = 'regular' | 'playoffs'

const stat = (key: string, field: Stat, label: string, title: string, format: (x: number | null) => string = num):
  Column<StatLine> => ({ key, label, title, numeric: true, value: (s) => s[field], render: (s) => format(s[field]) })
const percentages = (made: 'fg' | 'fg3' | 'ft', label: string, title: string) =>
  stat(`${made}_pct`, `${made}_pct`, label, title, pct)
/** Anotados-intentados: en totales (483-862) o por partido (10,3-18,3). */
const shot = (key: string, made: Stat, att: Stat, label: string, title: string, format: typeof shots): Column<StatLine> =>
  ({ key, label, title, numeric: true, value: (s) => s[made] ?? s[att], render: (s) => format(s[made], s[att]) })
/** Con tres decimales, como en Basketball-Reference (0,250). */
const thousandths = (x: number | null) => num(x, 3)

const season: Column<PlayerSeason>[] = [
  // las filas de cada equipo de un traspasado llevan la temporada y el equipo, más suaves: la primera columna queda
  // fija al desplazar la tabla y es la cabecera de la fila para los lectores de pantalla, así que debe distinguirlas
  { key: 'season', label: 'Temporada', value: (s) => s.season,
    render: (s) => (isTradedPart(s)
      ? <span className="muted">{seasonLabel(s.season)} · {s.team_abbr}</span>
      : <SeasonLink season={s.season} />) },
  { key: 'team', label: 'Equipo', value: (s) => s.team_abbr,
    render: (s) => (isTradedTotal(s)
      ? <span title="Temporada completa: suma de sus equipos">Total ({s.n_teams} eq.)</span>
      : <TeamLink abbr={s.team_abbr} season={s.season} />) },
]
const ageAndPosition: Column<PlayerSeason>[] = [
  { key: 'age', label: 'Edad', numeric: true, value: (s) => s.age, render: (s) => int(s.age) },
  { key: 'pos', label: 'Pos', title: 'Posición', value: (s) => s.pos },
]

const played = stat('g', 'g', 'PJ', 'Partidos jugados', int)
const started = stat('gs', 'gs', 'TIT', 'Partidos de titular', int)
const minutes: Record<View, Column<StatLine>> = {
  per_game: stat('mp', 'mp_per_g', 'MIN', 'Minutos por partido'),
  totals: stat('mp', 'mp', 'MIN', 'Minutos', int),
}

const effective = stat('efg_pct', 'efg_pct', 'eFG%',
  'Porcentaje efectivo de tiros de campo: un triple vale 1,5 canastas', pct)

/** Los tiros, con su porcentaje al lado. El eFG%, solo en promedios: es el mismo en los totales, que ya van justos. */
const shooting = (view: View): Column<StatLine>[] => {
  const [format, per, suffix] = view === 'totals'
    ? [shots, '', ''] as const : [shotsPerGame, '_per_g', ' por partido'] as const
  return [
    shot('fg', `fg${per}`, `fga${per}`, 'TC', `Tiros de campo${suffix}: anotados-intentados`, format),
    percentages('fg', 'TC%', 'Porcentaje de tiros de campo'),
    shot('fg3', `fg3${per}`, `fg3a${per}`, 'T3', `Triples${suffix}: anotados-intentados`, format),
    percentages('fg3', 'T3%', 'Porcentaje de triples'),
    ...(view === 'per_game' ? [effective] : []),
    shot('ft', `ft${per}`, `fta${per}`, 'TL', `Tiros libres${suffix}: anotados-intentados`, format),
    percentages('ft', 'TL%', 'Porcentaje de tiros libres'),
  ]
}

const basic: Record<View, Column<StatLine>[]> = {
  per_game: [
    played, started, minutes.per_game,
    stat('pts', 'pts_per_g', 'PTS', 'Puntos por partido'),
    stat('trb', 'trb_per_g', 'REB', 'Rebotes por partido'),
    stat('ast', 'ast_per_g', 'AST', 'Asistencias por partido'),
    stat('stl', 'stl_per_g', 'ROB', 'Robos por partido'),
    stat('blk', 'blk_per_g', 'TAP', 'Tapones por partido'),
    ...shooting('per_game'),
  ],
  totals: [
    played, started, minutes.totals, ...shooting('totals'),
    stat('trb', 'trb', 'REB', 'Rebotes', int),
    stat('ast', 'ast', 'AST', 'Asistencias', int),
    stat('stl', 'stl', 'ROB', 'Robos', int),
    stat('blk', 'blk', 'TAP', 'Tapones', int),
    stat('tov', 'tov', 'PÉR', 'Pérdidas', int),
    stat('pf', 'pf', 'FP', 'Faltas personales', int),
    stat('pts', 'pts', 'PTS', 'Puntos', int),
  ],
}

// con las siglas y el orden de Basketball-Reference, que es como se conocen
const advanced: Record<View, Column<StatLine>[]> = {
  per_game: [
    played, minutes.per_game,
    stat('per', 'per', 'PER', 'Player Efficiency Rating'),
    stat('ts_pct', 'ts_pct', 'TS%', 'Porcentaje de tiro verdadero (true shooting)', pct),
    stat('fg3a_rate', 'fg3a_rate', '3PAr', 'Triples intentados por cada tiro de campo intentado', thousandths),
    stat('fta_rate', 'fta_rate', 'FTr', 'Tiros libres intentados por cada tiro de campo intentado', thousandths),
    stat('orb_pct', 'orb_pct', 'ORB%', 'Porcentaje de los rebotes ofensivos posibles que captura con él en pista', pct),
    stat('drb_pct', 'drb_pct', 'DRB%', 'Porcentaje de los rebotes defensivos posibles que captura con él en pista', pct),
    stat('trb_pct', 'trb_pct', 'TRB%', 'Porcentaje de los rebotes posibles que captura con él en pista', pct),
    stat('ast_pct', 'ast_pct', 'AST%', 'Porcentaje de las canastas de sus compañeros que asiste con él en pista', pct),
    stat('stl_pct', 'stl_pct', 'STL%', 'Porcentaje de las posesiones rivales que acaban en un robo suyo con él en pista', pct),
    stat('blk_pct', 'blk_pct', 'BLK%', 'Porcentaje de los tiros de dos del rival que tapona con él en pista', pct),
    stat('tov_pct', 'tov_pct', 'TOV%', 'Pérdidas por cada 100 jugadas suyas', pct),
    stat('usg_pct', 'usg_pct', 'USG%', 'Porcentaje de las jugadas de su equipo que acaba él cuando está en pista', pct),
    stat('off_rtg', 'off_rtg', 'ORtg', 'Rating ofensivo: puntos que produce por 100 posesiones', int),
    stat('def_rtg', 'def_rtg', 'DRtg', 'Rating defensivo: puntos que permite por 100 posesiones', int),
    stat('ws_per_48', 'ws_per_48', 'WS/48', 'Win Shares por 48 minutos', thousandths),
    stat('obpm', 'obpm', 'OBPM', 'Box Plus/Minus ofensivo'),
    stat('dbpm', 'dbpm', 'DBPM', 'Box Plus/Minus defensivo'),
    stat('bpm', 'bpm', 'BPM', 'Box Plus/Minus'),
    stat('on_court', 'on_court_plus_minus_per_100_poss', '+/-',
      'Diferencia de puntos de su equipo por 100 posesiones con él en pista (desde 1996-97)'),
    stat('net', 'net_plus_minus_per_100_poss', 'On-Off',
      'Diferencia de puntos por 100 posesiones con él en pista menos la de su equipo sin él (desde 1996-97)'),
  ],
  totals: [
    played, minutes.totals,
    stat('ows', 'ows', 'OWS', 'Win Shares ofensivos'),
    stat('dws', 'dws', 'DWS', 'Win Shares defensivos'),
    stat('ws', 'ws', 'WS', 'Win Shares'),
    stat('vorp', 'vorp', 'VORP', 'Value Over Replacement Player'),
  ],
}

/** Fila de la carrera al pie de la tabla, por clave de columna: con las mismas columnas que cada temporada. */
function careerRow(columns: Column<StatLine>[], c: PlayerCareer): Partial<Record<string, ReactNode>> {
  return {
    season: 'Carrera',
    team: `${c.n_seasons} ${c.n_seasons === 1 ? 'temporada' : 'temporadas'}`,
    ...Object.fromEntries(columns.map((col) => [col.key, col.render?.(c)])),
  }
}

/** Lo que distingue a cada tabla: sus columnas y sus textos. */
interface Table {
  id: string
  title: string
  /** Para que un lector de pantalla distinga sus selectores y su leyenda de los de la otra tabla */
  of: string
  columns: Record<View, Column<PlayerSeason>[]>
  stats: Record<View, Column<StatLine>[]>
  /** La vista con tantas columnas que hay que apretarlas */
  dense?: View
  note: (view: View, type: SeasonType, hasCareer: boolean, rows: PlayerSeason[]) => string
}

const both = (intro: Column<PlayerSeason>[], stats: Record<View, Column<StatLine>[]>): Table['columns'] => ({
  per_game: [...intro, ...stats.per_game], totals: [...intro, ...stats.totals] })

const BASIC: Table = {
  id: 'temporadas', title: 'Temporadas', of: '', stats: basic, columns: both([...season, ...ageAndPosition], basic),
  note: (view, _, hasCareer) => `${view === 'per_game' ? 'Promedios por partido.' : 'Totales de cada temporada.'} Los \
traspasados tienen una fila con el total de la temporada y otra por equipo.${hasCareer ? ' En la carrera (solo NBA y \
BAA), cada dato cuenta solo las temporadas en las que se registró (los robos y los tapones, desde 1973-74).' : ''}`,
}

function advancedNote(view: View, type: SeasonType, hasCareer: boolean, rows: PlayerSeason[]): string {
  if (view === 'totals') {
    return 'Solo las que se pueden sumar; el resto, en Promedios.' + (hasCareer
      ? ' La carrera es la suma de sus temporadas (solo NBA y BAA; el VORP, desde 1973-74).' : '')
  }
  // en playoffs no los publica la fuente: se dice de dónde salen, a quien los tenga
  const ours = type === 'playoffs' && rows.some((s) => s.on_court_plus_minus_per_100_poss !== null)
  const since = type === 'regular' ? ' (el +/- y el On-Off, desde 1996-97)' : ''
  return 'Los Win Shares (OWS, DWS y WS) y el VORP se acumulan durante la temporada: están en Totales.' + (ours
    ? ' El +/- y el On-Off de los playoffs, desde 1996-97, están calculados con los quintetos de cada partido; el On-Off \
compara con lo que hace su equipo mientras él no juega, a veces muy pocos minutos.' : '') + (hasCareer
    ? ` En la carrera, cada dato cuenta solo las temporadas en las que se registró${since}, y los que no salen de los \
totales son la media de sus temporadas ponderada por minutos${ours ? ' (el +/- y el On-Off, por posesiones)' : ''}.` : '')
}

const ADVANCED: Table = {
  id: 'avanzadas', title: 'Estadísticas avanzadas', of: ' (avanzadas)', stats: advanced,
  columns: both(season, advanced), dense: 'per_game',
  note: advancedNote,
}

/** Una tabla de temporadas con la carrera al pie y sus dos selectores: temporada regular o playoffs, y qué vista. */
function SeasonStats({ p, table }: { p: PlayerDetail; table: Table }) {
  const { id, title, of, columns, stats, dense, note } = table
  const hasRegular = p.seasons.some((s) => s.season_type === 'regular')
  const hasPlayoffs = p.seasons.some((s) => s.season_type === 'playoffs')
  // hay quien solo jugó playoffs (Luca Vildoza): se empieza por lo que tenga
  const [type, setType] = useState<SeasonType>(hasRegular ? 'regular' : 'playoffs')
  const [view, setView] = useState<View>('per_game')
  const career = p.career.find((c) => c.season_type === type)
  const rows = p.seasons.filter((s) => s.season_type === type)
  return (
    <section aria-labelledby={id}>
      <div className="section-head">
        <h2 id={id}>{title}</h2>
        <div className="section-controls">
          {hasRegular && hasPlayoffs && (
            <Segmented label={`Tipo de temporada${of}`} value={type} onChange={setType}
              options={[{ key: 'regular', label: 'Temporada regular' }, { key: 'playoffs', label: 'Playoffs' }]} />
          )}
          {career && (
            <Segmented label={`Promedios o totales${of}`} value={view} onChange={setView}
              options={[{ key: 'per_game', label: 'Promedios' }, { key: 'totals', label: 'Totales' }]} />
          )}
        </div>
      </div>
      <p className="section-note">{note(view, type, career !== undefined, rows)}</p>
      <StatTable
        caption={`${type === 'regular' ? 'Temporada regular' : 'Playoffs'}${view === 'totals' ? ', totales' : ''}${of}`}
        hideCaption dense={dense === view} columns={columns[view]} rows={rows}
        sortable={false} rowKey={(s) => `${s.season}-${s.season_type}-${s.stint}`}
        rowClassName={(s) => (isTradedTotal(s) ? 'total-row' : isTradedPart(s) ? 'sub-row' : undefined)}
        footer={career && careerRow(stats[view], career)} />
    </section>
  )
}

/** Las temporadas de un jugador: las estadísticas básicas y, en otra tabla, las avanzadas. */
export function PlayerSeasons({ p }: { p: PlayerDetail }) {
  return (
    <>
      <SeasonStats p={p} table={BASIC} />
      {p.seasons.length > 0 && <SeasonStats p={p} table={ADVANCED} />}
    </>
  )
}
