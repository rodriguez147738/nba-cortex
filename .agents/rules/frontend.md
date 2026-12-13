---
trigger: glob
globs: ["web/**"]
---
La web la hace Claude (T-14) y solo consume la API (docs/contratos_api.md). Sin claves en el cliente.
Toda vista nueva pasa por el subagente browser-qa antes de abrir la PR.
