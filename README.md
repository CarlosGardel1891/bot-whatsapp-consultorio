# bot-whatsapp-consultorio

Bot de WhatsApp para un consultorio médico: responde preguntas frecuentes y saca turnos. Hecho con n8n y Google Gemini, con RAG sobre pgvector en Supabase, tool calling para los turnos, evals automáticas y observabilidad con Langfuse.

Proyecto personal. El consultorio ("Centro Médico Demo") es ficticio hasta que se sume uno real.

## Estado

| Etapa | Qué | Estado |
| --- | --- | --- |
| 0 | Datos del consultorio y set de evals | Hecha |
| 1 | RAG de preguntas frecuentes (pgvector) | Hecha (falta el flujo de n8n) |
| 2 | Turnos con tool calling | Pendiente |
| 3 | Evals automáticas y Langfuse | Pendiente |
| 4 | Conexión a WhatsApp (Cloud API) | Pendiente |
| 5 | MCP server propio | Pendiente |
| 6 | Usuarios reales | Pendiente |
| 7 | README final, demo y resultados | Pendiente |

## Estructura

- `data/faq.md`: 40 preguntas frecuentes del consultorio, cada una con un ID (`F01`–`F40`). Es la fuente del RAG.
- `evals/preguntas.jsonl`: 50 preguntas de prueba con la respuesta esperada y los IDs de FAQ que el RAG tendría que encontrar.
- `supabase/migrations/`: tabla `faq_chunks` con pgvector y función `buscar_faq` (similitud coseno).
- `rag/`: chunking, embeddings con Gemini (`gemini-embedding-001`, 768 dimensiones) y carga en Supabase.
- `evals/recall.py`: mide recall@k del RAG.

## Set de evals

Cada línea de `evals/preguntas.jsonl` tiene:

- `id`: `Q01`–`Q50`.
- `categoria`: `faq` (30), `turnos` (10), `fuera_de_alcance` (6) o `urgencia` (4).
- `pregunta`: escrita como la escribiría un paciente (sin tildes, en minúscula, etc.).
- `respuesta_esperada`: lo que tiene que decir o hacer el bot.
- `faq_ids`: fragmentos de `data/faq.md` que tendría que recuperar el RAG. Sirve para medir recall@3 en la etapa 1.

Reglas que el bot nunca rompe: no da diagnósticos ni indica medicación, y ante una urgencia deriva al 107 o a la guardia antes que nada.

## RAG (etapa 1)

Variables de entorno: `GEMINI_API_KEY`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`.

```bash
pip install -r requirements.txt
python -m rag.ingesta                       # corta las FAQ, calcula embeddings y las carga
python -m evals.recall --modo supabase -k 3 # recall@3 con búsqueda real en pgvector
python -m evals.recall --modo local         # lo mismo sin base de datos
```

Se comparan dos estrategias de chunking:

| Estrategia | Fragmentos | recall@3 |
| --- | --- | --- |
| `por_pregunta` (un fragmento por pregunta) | 40 | 93,8% (45/48) |
| `tamano_fijo` (500 caracteres, 100 de solapamiento) | 15 | 93,8% (45/48) |

Empatan, pero `por_pregunta` es la elegida: cada fragmento de `tamano_fijo` mezcla 3 o 4 preguntas, así que acierta más fácil con pocos fragmentos y le pasa al LLM texto que no viene al caso. Las 3 fallas de `por_pregunta` son preguntas fuera de lo que cubren las FAQ (un especialista que no hay, consultas médicas), que el bot tiene que resolver con sus reglas y no con el RAG.
