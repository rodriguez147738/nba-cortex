import { BrowserRouter, Route, Routes } from 'react-router'

import { Layout } from './components/Layout'
import { AwardsPage } from './pages/AwardsPage'
import { DayPage } from './pages/DayPage'
import { DraftPage } from './pages/DraftPage'
import { FranchisePage } from './pages/FranchisePage'
import { FranchisesPage } from './pages/FranchisesPage'
import { GamePage } from './pages/GamePage'
import { HistoryPage } from './pages/HistoryPage'
import { HistoryPhasePage } from './pages/HistoryPhasePage'
import { HomePage } from './pages/HomePage'
import { LeadersPage } from './pages/LeadersPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { PlayerPage } from './pages/PlayerPage'
import { PlayoffsPage } from './pages/PlayoffsPage'
import { LatestDayRedirect, LatestDraftRedirect, LatestLeadersRedirect } from './pages/Redirects'
import { SearchPage } from './pages/SearchPage'
import { SeasonPage } from './pages/SeasonPage'
import { SeriesPage } from './pages/SeriesPage'
import { TeamSeasonPage } from './pages/TeamSeasonPage'

/** Rutas de la web (las direcciones se construyen en lib/routes.ts). */
export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<HomePage />} />
        <Route path="temporada/:season" element={<SeasonPage />} />
        <Route path="dia" element={<LatestDayRedirect />} />
        <Route path="dia/:date" element={<DayPage />} />
        <Route path="partido/:gameId" element={<GamePage />} />
        <Route path="jugador/:playerId" element={<PlayerPage />} />
        <Route path="equipo/:teamAbbr/:season" element={<TeamSeasonPage />} />
        <Route path="playoffs/:season" element={<PlayoffsPage />} />
        <Route path="playoffs/:season/:seriesId" element={<SeriesPage />} />
        <Route path="lideres" element={<LatestLeadersRedirect />} />
        <Route path="lideres/:season" element={<LeadersPage />} />
        <Route path="draft" element={<LatestDraftRedirect />} />
        <Route path="draft/:season" element={<DraftPage />} />
        <Route path="premios" element={<AwardsPage />} />
        <Route path="historicos" element={<HistoryPage />} />
        <Route path="historicos/:phase" element={<HistoryPhasePage />} />
        <Route path="equipos" element={<FranchisesPage />} />
        <Route path="equipos/:teamAbbr" element={<FranchisePage />} />
        <Route path="buscar" element={<SearchPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  )
}
