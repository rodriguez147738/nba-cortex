---
trigger: glob
globs: ["web/**"]
---
La web solo consume la API (docs/contratos_api.md) o `data/gold/exports/*.json`. Sin claves en el cliente.
Toda vista nueva pasa por el subagente browser-qa antes de abrir la PR.
