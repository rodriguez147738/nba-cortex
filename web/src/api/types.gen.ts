// Generado por `python -m src.api.typescript` desde src/api/schemas.py (el contrato de la API).
// No editar a mano: regenerar tras cambiar la API.

export interface Page<T> {
  items: T[];
  total: number;
}

export interface Absence {
  player_id: string | null;
  nba_person_id: number;
  player_name: string;
  team_abbr: string | null;
  franchise_id: number;
  status: string;
  category: string;
  reason: string | null;
}

export interface AwardVote {
  season: number;
  award: string;
  award_share: number | null;
  first_place_votes: number | null;
  winner: boolean;
}

export interface AwardWinner {
  season: number;
  award: "mvp" | "finals_mvp" | "dpoy" | "roy" | "smoy" | "mip" | "clutch_poy";
  player_id: string;
  player_name: string;
  teams: string[];
  award_share: number | null;
  first_place_votes: number | null;
  runners_up: RunnerUp[];
}

export interface CareerLeader {
  rank: number;
  player_id: string;
  player_name: string;
  value: number;
  g: number | null;
  n_seasons: number;
  first_season: number;
  last_season: number;
  games_missing: number | null;
}

export interface CareerLeadersPage {
  items: CareerLeader[];
  total: number;
  stat: string;
  season_type: string;
  tied_after: number;
  since: number | null;
}

export interface CareerLeadersSummary {
  season_type: string;
  stats: CareerLeadersPage[];
}

export type CareerStat = "pts" | "g" | "wins" | "mp" | "fg" | "fga" | "fg2" | "fg2a" | "fg3" | "fg3a" | "ft" | "fta" | "trb" | "orb" | "drb" | "ast" | "stl" | "blk" | "tov" | "pf" | "triple_doubles" | "double_doubles";

export interface Championship {
  season: number;
  team_abbr: string;
}

export interface ChatDone {
  type: "done";
  model: string;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
}

export interface ChatError {
  type: "error";
  code: "busy" | "unavailable" | "incomplete";
  message: string;
}

export type ChatEvent = ChatText | ChatToolCall | ChatToolResult | ChatDone | ChatError;

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatRequest {
  messages: ChatMessage[];
}

export interface ChatText {
  type: "text";
  delta: string;
}

export interface ChatToolCall {
  type: "tool_call";
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export interface ChatToolResult {
  type: "tool_result";
  id: string;
  ok: boolean;
}

export interface Draft {
  season: number;
  previous: number | null;
  next: number | null;
  years: number[];
  picks: DraftPick[];
}

export interface DraftPick {
  round: number | null;
  overall_pick: number | null;
  team_abbr: string;
  team_season: number | null;
  player_id: string | null;
  player_name: string;
  college: string | null;
}

export interface ErrorMessage {
  detail: string;
}

export interface Franchise {
  franchise_id: number;
  team_abbr: string;
  team_name: string;
  active: boolean;
  names: FranchiseName[];
  first_season: number;
  last_season: number;
  n_seasons: number;
  n_playoffs: number;
  championships: number[];
  conference_titles: number[];
  w: number | null;
  l: number | null;
  win_pct: number | null;
  playoff_w: number | null;
  playoff_l: number | null;
}

export interface FranchiseAward {
  season: number;
  kind: "mvp" | "finals_mvp" | "dpoy" | "roy" | "smoy" | "mip" | "clutch_poy" | "all_nba" | "all_defense" | "all_rookie" | "all_star";
  team_number: number | null;
  player_id: string;
  player_name: string;
  teams: string[];
}

export interface FranchiseDetail {
  franchise_id: number;
  team_abbr: string;
  team_name: string;
  active: boolean;
  names: FranchiseName[];
  first_season: number;
  last_season: number;
  n_seasons: number;
  n_playoffs: number;
  championships: number[];
  conference_titles: number[];
  w: number | null;
  l: number | null;
  win_pct: number | null;
  playoff_w: number | null;
  playoff_l: number | null;
  seasons: FranchiseSeason[];
  awards: FranchiseAward[];
}

export interface FranchiseName {
  team_abbr: string;
  team_name: string;
  first_season: number;
  last_season: number;
}

export interface FranchiseSeason {
  season: number;
  team_abbr: string;
  team_name: string;
  season_complete: boolean;
  conference: string | null;
  division: string | null;
  conference_rank: number | null;
  division_rank: number | null;
  league_rank: number | null;
  w: number | null;
  l: number | null;
  win_pct: number | null;
  playoff_w: number | null;
  playoff_l: number | null;
  played_play_in: boolean | null;
  last_series: TeamSeries | null;
}

export interface GameDays {
  date: string;
  previous: string | null;
  next: string | null;
}

export interface GameDetail {
  game_id: string;
  season: number;
  season_type: string;
  game_date: string;
  home: TeamScore;
  away: TeamScore;
  series_id: string | null;
  series_game_number: number | null;
  game_label: string | null;
  attendance: number | null;
  teams: TeamBox[];
  players: PlayerBox[];
  absences: Absence[];
}

export interface GameHigh {
  rank: number;
  player_id: string;
  player_name: string;
  value: number;
  game_id: string;
  season: number;
  game_date: string;
  team_abbr: string;
  opp_team_abbr: string;
  is_home: boolean;
  win: boolean | null;
  team_pts: number | null;
  opp_pts: number | null;
}

export interface GameHighsPage {
  items: GameHigh[];
  total: number;
  stat: string;
  season_type: string;
  tied_after: number;
  complete_since: number;
}

export interface GameHighsSummary {
  season_type: string;
  stats: GameHighsPage[];
}

export type GameStat = "pts" | "mp" | "plus_minus" | "fg" | "fga" | "fg2" | "fg2a" | "fg3" | "fg3a" | "ft" | "fta" | "trb" | "orb" | "drb" | "ast" | "stl" | "blk" | "tov";

export interface GameSummary {
  game_id: string;
  season: number;
  season_type: string;
  game_date: string;
  home: TeamScore;
  away: TeamScore;
  series_id: string | null;
  series_game_number: number | null;
  game_label: string | null;
}

export interface Leader {
  rank: number;
  player_id: string;
  player_name: string;
  teams: string[];
  g: number | null;
  mp: number | null;
  value: number;
}

export interface LeadersPage {
  items: Leader[];
  total: number;
  season: number;
  season_type: string;
  stat: string;
  per: string | null;
  ascending: boolean;
  min_games: number | null;
  min_minutes: number | null;
  min_off_minutes: number | null;
}

export interface OddsCutoff {
  game_id: string;
  game_date: string;
}

export interface OddsRound {
  round_num: number;
  round_name: string;
  depth_from_finals: number;
}

export interface PlayerBox {
  player_id: string | null;
  nba_person_id: number;
  player_name: string;
  team_abbr: string | null;
  franchise_id: number;
  starter: boolean | null;
  minutes: number | null;
  pts: number | null;
  fg: number | null;
  fga: number | null;
  fg3: number | null;
  fg3a: number | null;
  ft: number | null;
  fta: number | null;
  orb: number | null;
  drb: number | null;
  trb: number | null;
  ast: number | null;
  stl: number | null;
  blk: number | null;
  tov: number | null;
  pf: number | null;
  plus_minus: number | null;
}

export interface PlayerCareer {
  g: number | null;
  gs: number | null;
  mp: number | null;
  fg: number | null;
  fga: number | null;
  fg3: number | null;
  fg3a: number | null;
  ft: number | null;
  fta: number | null;
  trb: number | null;
  ast: number | null;
  stl: number | null;
  blk: number | null;
  tov: number | null;
  pf: number | null;
  pts: number | null;
  mp_per_g: number | null;
  pts_per_g: number | null;
  trb_per_g: number | null;
  ast_per_g: number | null;
  stl_per_g: number | null;
  blk_per_g: number | null;
  fg_per_g: number | null;
  fga_per_g: number | null;
  fg3_per_g: number | null;
  fg3a_per_g: number | null;
  ft_per_g: number | null;
  fta_per_g: number | null;
  fg_pct: number | null;
  fg3_pct: number | null;
  ft_pct: number | null;
  per: number | null;
  ts_pct: number | null;
  efg_pct: number | null;
  fg3a_rate: number | null;
  fta_rate: number | null;
  orb_pct: number | null;
  drb_pct: number | null;
  trb_pct: number | null;
  ast_pct: number | null;
  stl_pct: number | null;
  blk_pct: number | null;
  tov_pct: number | null;
  usg_pct: number | null;
  off_rtg: number | null;
  def_rtg: number | null;
  ws_per_48: number | null;
  obpm: number | null;
  dbpm: number | null;
  bpm: number | null;
  on_court_plus_minus_per_100_poss: number | null;
  net_plus_minus_per_100_poss: number | null;
  ows: number | null;
  dws: number | null;
  ws: number | null;
  vorp: number | null;
  season_type: string;
  n_seasons: number;
}

export interface PlayerDetail {
  player_id: string;
  player_name: string;
  nba_person_id: number | null;
  position: string | null;
  height_in: number | null;
  weight_lb: number | null;
  birth_date: string | null;
  country: string | null;
  colleges: string | null;
  from_season: number | null;
  to_season: number | null;
  hall_of_fame: boolean | null;
  draft_year: number | null;
  draft_round: number | null;
  draft_number: number | null;
  seasons: PlayerSeason[];
  career: PlayerCareer[];
  awards: AwardVote[];
  all_league: Selection[];
  all_star_seasons: number[];
  finals_mvp_seasons: number[];
  championships: Championship[];
}

export interface PlayerSearchItem {
  player_id: string;
  player_name: string;
  position: string | null;
  from_season: number | null;
  to_season: number | null;
  hall_of_fame: boolean | null;
}

export interface PlayerSeason {
  g: number | null;
  gs: number | null;
  mp: number | null;
  fg: number | null;
  fga: number | null;
  fg3: number | null;
  fg3a: number | null;
  ft: number | null;
  fta: number | null;
  trb: number | null;
  ast: number | null;
  stl: number | null;
  blk: number | null;
  tov: number | null;
  pf: number | null;
  pts: number | null;
  mp_per_g: number | null;
  pts_per_g: number | null;
  trb_per_g: number | null;
  ast_per_g: number | null;
  stl_per_g: number | null;
  blk_per_g: number | null;
  fg_per_g: number | null;
  fga_per_g: number | null;
  fg3_per_g: number | null;
  fg3a_per_g: number | null;
  ft_per_g: number | null;
  fta_per_g: number | null;
  fg_pct: number | null;
  fg3_pct: number | null;
  ft_pct: number | null;
  per: number | null;
  ts_pct: number | null;
  efg_pct: number | null;
  fg3a_rate: number | null;
  fta_rate: number | null;
  orb_pct: number | null;
  drb_pct: number | null;
  trb_pct: number | null;
  ast_pct: number | null;
  stl_pct: number | null;
  blk_pct: number | null;
  tov_pct: number | null;
  usg_pct: number | null;
  off_rtg: number | null;
  def_rtg: number | null;
  ws_per_48: number | null;
  obpm: number | null;
  dbpm: number | null;
  bpm: number | null;
  on_court_plus_minus_per_100_poss: number | null;
  net_plus_minus_per_100_poss: number | null;
  ows: number | null;
  dws: number | null;
  ws: number | null;
  vorp: number | null;
  season: number;
  season_type: string;
  team_abbr: string;
  is_season_total: boolean;
  n_teams: number | null;
  stint: number;
  age: number | null;
  pos: string | null;
}

export interface PlayoffBracket {
  season: number;
  season_complete: boolean;
  champion_abbr: string | null;
  series: Series[];
}

export interface PlayoffOdds {
  season: number;
  scenario: string;
  from_game: string | null;
  cutoff_date: string | null;
  n_sims: number;
  model_version: string;
  rounds: OddsRound[];
  teams: TeamOdds[];
  cutoffs: OddsCutoff[];
}

export interface RosterPlayer {
  player_id: string;
  player_name: string;
  season_type: string;
  pos: string | null;
  age: number | null;
  g: number | null;
  gs: number | null;
  mp_per_g: number | null;
  pts_per_g: number | null;
  trb_per_g: number | null;
  ast_per_g: number | null;
  per: number | null;
  ws: number | null;
}

export interface RunnerUp {
  rank: number;
  player_id: string;
  player_name: string;
  teams: string[];
  first_place_votes: number | null;
}

export interface Season {
  season: number;
  league: string;
  era: number;
  era_name: string;
  season_complete: boolean;
  n_teams: number;
  champion_abbr: string | null;
  runner_up_abbr: string | null;
  finals_result: string | null;
}

export interface SeasonDetail {
  season: number;
  league: string;
  era: number;
  era_name: string;
  season_complete: boolean;
  n_teams: number;
  champion_abbr: string | null;
  runner_up_abbr: string | null;
  finals_result: string | null;
  standings: Standing[];
}

export interface SeasonHigh {
  rank: number;
  player_id: string;
  player_name: string;
  value: number;
  season: number;
  teams: string[];
  g: number;
  games_missing: number | null;
}

export interface SeasonHighsPage {
  items: SeasonHigh[];
  total: number;
  stat: string;
  season_type: string;
  tied_after: number;
  since: number | null;
}

export interface SeasonHighsSummary {
  season_type: string;
  stats: SeasonHighsPage[];
}

export interface SeasonSelections {
  kind: "all_nba" | "all_defense" | "all_rookie" | "all_star";
  season: number;
  previous: number | null;
  next: number | null;
  years: number[];
  groups: SelectionGroup[];
}

export type SeasonStat = "pts" | "mp" | "fg" | "fga" | "fg2" | "fg2a" | "fg3" | "fg3a" | "ft" | "fta" | "trb" | "orb" | "drb" | "ast" | "stl" | "blk" | "tov" | "pf" | "triple_doubles" | "double_doubles";

export interface SelectedPlayer {
  player_id: string;
  player_name: string;
  position: string | null;
  teams: string[];
}

export interface Selection {
  season: number;
  selection_type: string;
  team_number: number | null;
}

export interface SelectionGroup {
  team_number: number | null;
  all_star_team: string | null;
  players: SelectedPlayer[];
}

export interface Series {
  series_id: string;
  stage: string;
  round_num: number;
  round_name: string;
  winner_abbr: string;
  loser_abbr: string;
  winner_wins: number | null;
  loser_wins: number | null;
  series_result: string | null;
  start_date: string | null;
  end_date: string | null;
  games: SeriesGame[];
}

export interface SeriesGame {
  game_id: string;
  game_date: string;
  series_game_number: number | null;
  home: TeamScore;
  away: TeamScore;
}

export interface SeriesGameOdds {
  game_id: string;
  game_date: string;
  series_game_number: number | null;
  p_winner: number | null;
}

export interface SeriesOdds {
  series_id: string;
  season: number;
  winner_abbr: string;
  loser_abbr: string;
  n_sims: number;
  model_version: string;
  games: SeriesGameOdds[];
}

export interface SeriesPlayer {
  player_id: string | null;
  nba_person_id: number;
  player_name: string;
  g: number;
  mp_per_g: number | null;
  pts_per_g: number | null;
  orb_per_g: number | null;
  drb_per_g: number | null;
  trb_per_g: number | null;
  ast_per_g: number | null;
  stl_per_g: number | null;
  blk_per_g: number | null;
  tov_per_g: number | null;
  pf_per_g: number | null;
  fg_per_g: number | null;
  fga_per_g: number | null;
  fg3_per_g: number | null;
  fg3a_per_g: number | null;
  ft_per_g: number | null;
  fta_per_g: number | null;
  fg_pct: number | null;
  fg3_pct: number | null;
  ft_pct: number | null;
  plus_minus_per_g: number | null;
}

export interface SeriesPlayers {
  series_id: string;
  season: number;
  games: number;
  teams: SeriesTeamPlayers[];
}

export interface SeriesTeamPlayers {
  team_abbr: string;
  franchise_id: number;
  won: boolean;
  games_with_box: number;
  players: SeriesPlayer[];
}

export interface Standing {
  team_abbr: string;
  team_name: string;
  franchise_id: number;
  conference: string | null;
  division: string | null;
  conference_rank: number | null;
  division_rank: number | null;
  league_rank: number | null;
  g: number | null;
  w: number | null;
  l: number | null;
  win_pct: number | null;
  srs: number | null;
  made_playoffs: boolean | null;
  played_play_in: boolean | null;
}

export type Stat = "ast" | "ast_pct" | "blk" | "blk_pct" | "bpm" | "dbpm" | "def_rtg" | "drb" | "drb_pct" | "dws" | "efg_pct" | "fg" | "fg3" | "fg3a_rate" | "ft" | "fta_rate" | "mp" | "net_plus_minus_per_100_poss" | "obpm" | "off_rtg" | "on_court_plus_minus_per_100_poss" | "orb" | "orb_pct" | "ows" | "per" | "pts" | "stl" | "stl_pct" | "tov" | "tov_pct" | "trb" | "trb_pct" | "ts_pct" | "usg_pct" | "vorp" | "ws" | "ws_per_48";

export interface TeamBox {
  team_abbr: string | null;
  franchise_id: number;
  is_home: boolean;
  win: boolean | null;
  pts: number | null;
  game_minutes: number | null;
  fg: number | null;
  fga: number | null;
  fg3: number | null;
  fg3a: number | null;
  ft: number | null;
  fta: number | null;
  orb: number | null;
  drb: number | null;
  trb: number | null;
  ast: number | null;
  stl: number | null;
  blk: number | null;
  tov: number | null;
  pf: number | null;
  filled_from_players: ("fg" | "fga" | "fg3" | "fg3a" | "ft" | "fta" | "orb" | "drb" | "trb" | "ast" | "stl" | "blk" | "pf")[];
}

export interface TeamOdds {
  team_abbr: string;
  p_win: (number | null)[];
}

export interface TeamRecord {
  g: number | null;
  w: number | null;
  l: number | null;
  win_pct: number | null;
  mov: number | null;
  srs: number | null;
  off_rtg: number | null;
  def_rtg: number | null;
  net_rtg: number | null;
  pace: number | null;
}

export interface TeamScore {
  team_abbr: string | null;
  franchise_id: number;
  pts: number | null;
}

export interface TeamSeasonDetail {
  season: number;
  team_abbr: string;
  team_name: string;
  franchise_id: number;
  season_complete: boolean;
  conference: string | null;
  division: string | null;
  conference_rank: number | null;
  division_rank: number | null;
  league_rank: number | null;
  made_playoffs: boolean | null;
  played_play_in: boolean | null;
  regular: TeamRecord | null;
  playoffs: TeamRecord | null;
  roster: RosterPlayer[];
  series: TeamSeries[];
}

export interface TeamSeries {
  series_id: string;
  stage: string;
  round_num: number;
  round_name: string;
  opponent_abbr: string;
  won: boolean;
  series_result: string | null;
}
