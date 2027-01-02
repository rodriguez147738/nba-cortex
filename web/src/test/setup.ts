import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'

import { clearApiCache } from '../api/useApi'

beforeEach(() => {
  // jsdom no implementa el desplazamiento; el Layout sube al principio al cambiar de página y el chat baja al final
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  Element.prototype.scrollIntoView = () => {}
})

afterEach(() => {
  cleanup()
  clearApiCache()
})
