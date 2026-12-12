---
name: deliver-task
description: >
  Lleva una tarea de docs/TAREAS.md hasta una PR lista para revisión cruzada.
disable-model-invocation: true
argument-hint: "[T-xx]"
---
Tarea: $ARGUMENTS
1. Marca la tarea `en curso (<tu IA>)` en docs/TAREAS.md.
2. Crea la rama `<ia>/<id>-<slug>` desde main actualizado (claude/, codex/ o ag/).
3. Localiza el código afectado (explorer) y lee el contrato que aplique (docs/contratos_*.md).
4. Implementa con tests (skill run-tests). Si toca datos, skill run-pipeline.
5. Autorrevisión rápida del diff; después marca `en revisión (<revisor de docs/plan_trabajo.md>)`.
6. Commit con Conventional Commits y PR con: qué cambia, cómo se ha probado y riesgos.
7. Nunca hagas merge tú: lo hace la persona tras la revisión cruzada.
