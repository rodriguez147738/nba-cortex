import { useEffect } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router'

import { to } from '../lib/routes'
import { ErrorBoundary } from './ErrorBoundary'
import { SearchBox } from './SearchBox'

export function BallIcon() {
  return (
    <svg className="ball" viewBox="0 0 32 32" aria-hidden="true">
      <circle cx="16" cy="16" r="14" fill="currentColor" />
      <g fill="none" stroke="var(--ball-lines)" strokeWidth="1.6">
        <path d="M2 16h28M16 2v28" />
        <path d="M6.5 6.5c4 3.5 4 15.5 0 19M25.5 6.5c-4 3.5-4 15.5 0 19" />
      </g>
    </svg>
  )
}

export function Layout() {
  const { pathname, search } = useLocation()
  // también al pasar de página en una lista (?desde=), aunque la dirección sea la misma
  const listPage = new URLSearchParams(search).get('desde')

  useEffect(() => {
    window.scrollTo(0, 0)
  }, [pathname, listPage])

  return (
    <>
      <a href="#main" className="skip-link">Saltar al contenido</a>
      <header className="site-header">
        <div className="container header-inner">
          <Link to={to.home()} className="brand" aria-label="NBA Cortex, inicio">
            <BallIcon />
            <span>NBA <b>Cortex</b></span>
          </Link>
          <nav aria-label="Principal" className="main-nav">
            <NavLink to={to.home()} end>Temporadas</NavLink>
            <NavLink to="/dia">Calendario</NavLink>
            <NavLink to="/lideres">Líderes</NavLink>
            <NavLink to="/draft">Draft</NavLink>
            <NavLink to={to.awards()}>Premios</NavLink>
            <NavLink to={to.history()}>Históricos</NavLink>
            <NavLink to={to.franchises()}>Equipos</NavLink>
            <NavLink to={to.chat()}>Chat</NavLink>
          </nav>
          <SearchBox />
        </div>
      </header>
      {/* key: cada página empieza de cero al cambiar de dirección (pestañas, filtros) */}
      <main id="main" className="container" key={pathname}>
        <ErrorBoundary><Outlet /></ErrorBoundary>
      </main>
      <footer className="site-footer">
        <div className="container">
          <p>
            NBA Cortex · proyecto académico (Capstone del programa Desarrollador 10X con IA), sin relación con la NBA.
            Datos de Basketball-Reference, NBA.com (nba_api), hoopR y Kaggle.
          </p>
        </div>
      </footer>
    </>
  )
}
