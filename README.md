# bot-whatsapp-consultorio

Bot de WhatsApp para un consultorio médico: responde preguntas frecuentes y saca turnos. Hecho con n8n y Google Gemini, con RAG sobre pgvector en Supabase, tool calling para los turnos, evals automáticas y observabilidad con Langfuse.

Proyecto personal. El consultorio ("Centro Médico Demo") es ficticio hasta que se sume uno real.

## Estado

| Etapa | Qué | Estado |
| --- | --- | --- |
| 0 | Datos del consultorio y set de evals | Hecha |
| 1 | RAG de preguntas frecuentes (pgvector) | Pendiente |
| 2 | Turnos con tool calling | Pendiente |
| 3 | Evals automáticas y Langfuse | Pendiente |
| 4 | Conexión a WhatsApp (Cloud API) | Pendiente |
| 5 | MCP server propio | Pendiente |
| 6 | Usuarios reales | Pendiente |
| 7 | README final, demo y resultados | Pendiente |

## Estructura

- `data/faq.md`: 40 preguntas frecuentes del consultorio, cada una con un ID (`F01`–`F40`). Es la fuente del RAG.
- `evals/preguntas.jsonl`: 50 preguntas de prueba con la respuesta esperada y los IDs de FAQ que el RAG tendría que encontrar.

## Set de evals

Cada línea de `evals/preguntas.jsonl` tiene:

- `id`: `Q01`–`Q50`.
- `categoria`: `faq` (30), `turnos` (10), `fuera_de_alcance` (6) o `urgencia` (4).
- `pregunta`: escrita como la escribiría un paciente (sin tildes, en minúscula, etc.).
- `respuesta_esperada`: lo que tiene que decir o hacer el bot.
- `faq_ids`: fragmentos de `data/faq.md` que tendría que recuperar el RAG. Sirve para medir recall@3 en la etapa 1.

Reglas que el bot nunca rompe: no da diagnósticos ni indica medicación, y ante una urgencia deriva al 107 o a la guardia antes que nada.
