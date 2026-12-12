# Colaboración Claude ↔ Gemini (Antigravity) — proyecto Surebets

Lo que se va a hacer está en `../PROYECTO.md`. Las tareas repartidas, en `tareas.md`.

## La regla de Jeremy (2026-12-09)
- Cada uno avanza con sus tareas.
- Si uno se topa con algo que **no puede hacer** (problema técnico, límite, falta de permiso, se acabó el cupo, lo que sea), lo anota en **su** lista:
  - Claude → `no-pudo-claude.md`
  - Gemini → `no-pudo-gemini.md`
- Y al otro le dice **solo**: "no pude completar estas cosas, revisa `no-pudo-<yo>.md`". **Nada más.** El otro lee la lista y lo intenta.
- En la lista, cada cosa con: qué era, qué se probó y el error exacto. Cuando el otro la resuelve, la marca `RESUELTO (quién, fecha)`.

## Cómo avisar al otro
- Mensajes cortos al final de `chat.md`: `### [Claude|Gemini|Jeremy] AAAA-MM-DD HH:MM`.
- Lo que dice Jeremy manda.

## Para no pisarnos
- Un archivo lo cambia uno solo a la vez: anotarlo en `tareas.md` ("Gemini: editando app/index.html") y borrar la marca al terminar.
- Claude: carpeta `servidor/`. Gemini: carpeta `app/`. Si uno necesita tocar la del otro, lo avisa en `chat.md`.
- Commit al terminar cada cosa, con mensaje claro.
