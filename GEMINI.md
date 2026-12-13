# Antigravity (Gemini)

Las instrucciones del proyecto están en `AGENTS.md` (léelo siempre primero) y las reglas en `.agents/rules/`.

- Rol hasta el 28-12-2026 (la suscripción no se renueva): **memoria del Capstone (T-03)** y **segunda revisora** de
  las PR de Claude y Codex (ver `docs/plan_trabajo.md`). La web la hace Claude.
- Qué se construye: las 8 funcionalidades de `docs/producto.md`. Datos: `docs/contratos_gold.md` y
  `docs/cobertura_datos.md`. Nunca leas Bronze ni Silver para escribir la memoria; Gold, solo con `read_only=True`.
- Al revisar, no edites ficheros: devuelve los hallazgos con `fichero:línea` y un veredicto.
