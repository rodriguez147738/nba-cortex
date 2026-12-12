---
name: cross-review
description: >
  Checklist para revisar una PR hecha por otra IA del equipo. Úsala siempre que revises código ajeno.
---
Revisa `git diff main...<rama>` y responde en este orden:
1. **Corrección**: ¿hace lo que pide la tarea? Casos límite: temporadas 1947-1955, burbuja 2020, lockouts 1999/2012,
   temporada en curso 2027, jugadores traspasados (TOT), franquicias renombradas.
2. **Datos**: claves únicas, sin duplicados entre fuentes, `season`/`season_type` correctos, nada escrito en Bronze.
3. **Fuga temporal (ML)**: ningún modelo usa información posterior a la fecha que predice.
4. **Seguridad (OWASP LLM)**: SQL parametrizado, Gold en solo lectura, sin secretos, inputs validados.
5. **Tests**: ¿cubren el cambio? Ejecútalos (skill run-tests).
Formato de salida: hallazgos por severidad (bloqueante / importante / menor) con `fichero:línea` y una propuesta
concreta, o «Sin hallazgos». No reescribas el código del autor.
