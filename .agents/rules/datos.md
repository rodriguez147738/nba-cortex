---
trigger: glob
globs: ["src/**", "tests/**"]
---
Antes de tocar código Python, aplica las convenciones de datos de AGENTS.md y la skill data-contracts.
`data/bronze/` es inmutable y `data/silver`/`data/gold` solo los escribe el pipeline.
