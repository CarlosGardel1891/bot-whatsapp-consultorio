# bot-whatsapp-consultorio

Bot de WhatsApp para un consultorio médico: responde preguntas frecuentes y saca turnos. Hecho con n8n y Google Gemini, con RAG sobre pgvector en Supabase, tool calling para los turnos, evals automáticas y observabilidad con Langfuse.

Proyecto personal. El consultorio ("Centro Médico Demo") es ficticio hasta que se sume uno real.

## Estado

| Etapa | Qué | Estado |
| --- | --- | --- |
| 0 | Datos del consultorio y set de evals | Hecha |
| 1 | RAG de preguntas frecuentes (pgvector + n8n) | Hecha |
| 2 | Turnos con tool calling | Hecha |
| 3 | Evals automáticas y Langfuse | Pendiente |
| 4 | Conexión a WhatsApp (Cloud API) | Hecha |
| 5 | MCP server propio | Hecha |
| 6 | Usuarios reales | Pendiente |
| 7 | README final, demo y resultados | Pendiente |

## Estructura

- `data/faq.md`: 40 preguntas frecuentes del consultorio, cada una con un ID (`F01`–`F40`). Es la fuente del RAG.
- `evals/preguntas.jsonl`: 50 preguntas de prueba con la respuesta esperada y los IDs de FAQ que el RAG tendría que encontrar.
- `supabase/migrations/`: tabla `faq_chunks` con pgvector y función `buscar_faq` (similitud coseno).
- `rag/`: chunking, embeddings con Gemini (`gemini-embedding-001`, 768 dimensiones) y carga en Supabase.
- `evals/recall.py`: mide recall@k del RAG.
- `prompts/sistema.md`: instrucciones del bot (solo responde con el contexto, no da consejos médicos, deriva urgencias al 911).
- `rag/responder.py`: el flujo completo en Python (embedding, pgvector, Gemini `gemini-3.5-flash-lite`).
- `n8n/faq_rag.json`: el mismo flujo en n8n, para importar.
- `supabase/migrations/002_turnos.sql`: profesionales, horarios y turnos, con funciones para ver disponibilidad, reservar, listar y cancelar.
- `rag/agente.py`: agente con tool calling de Gemini (FAQ + turnos).
- `evals/turnos.py`: 20 conversaciones de prueba de punta a punta.
- `n8n/agente_turnos.json`: el agente en n8n (AI Agent + Gemini + memoria por sesión + 5 herramientas HTTP).
- `n8n/whatsapp.json`: conexión con WhatsApp Cloud API (webhook de Meta → agente → respuesta).
- `mcp_server/servidor.py`: MCP server propio con las herramientas de turnos y FAQ.
- `evals/mcp_prueba.py`: prueba del MCP server de punta a punta.

## Set de evals

Cada línea de `evals/preguntas.jsonl` tiene:

- `id`: `Q01`–`Q50`.
- `categoria`: `faq` (30), `turnos` (10), `fuera_de_alcance` (6) o `urgencia` (4).
- `pregunta`: escrita como la escribiría un paciente (sin tildes, en minúscula, etc.).
- `respuesta_esperada`: lo que tiene que decir o hacer el bot.
- `faq_ids`: fragmentos de `data/faq.md` que tendría que recuperar el RAG. Sirve para medir recall@3 en la etapa 1.

Reglas que el bot nunca rompe: no da diagnósticos ni indica medicación, y ante una urgencia deriva al 911 o a la guardia antes que nada.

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

### Flujo en n8n

`n8n/faq_rag.json`: Webhook `POST /faq` con `{"pregunta": "..."}` → embedding de la pregunta (Gemini) → `buscar_faq` en Supabase → arma el contexto → Gemini responde → devuelve `{respuesta, fuentes, tokens}`.

Para importarlo: en n8n, *Import from file*, y cargar dos credenciales: *Google Gemini (PaLM) API* con la API key y *Supabase API* con la URL del proyecto y la service role key.

## Turnos (etapa 2)

El agente (`rag/agente.py`) usa function calling de Gemini con 6 herramientas: `buscar_faq`, `ver_disponibilidad`, `reservar_turno`, `mis_turnos`, `cambiar_turno` y `cancelar_turno`. Las reglas de negocio viven en la base, no en el prompt:

- Una restricción de exclusión (`turnos_sin_superposicion`) impide dos turnos activos superpuestos del mismo profesional, aunque lleguen dos reservas al mismo tiempo.
- `reservar_turno` solo acepta horarios que devuelve `ver_disponibilidad` (días y horas de atención, hasta 30 días adelante).
- Un paciente no puede tener dos turnos activos con el mismo profesional.

```bash
python -m rag.agente          # chatear con el bot en la terminal
python -m evals.turnos        # 20 conversaciones de prueba contra Supabase
```

Resultado: **20/20 conversaciones OK, 0 turnos superpuestos**, unos 7.400 tokens por conversación. Los casos cubren reservas, cambios, cancelaciones, días sin atención, más de 30 días, DNI inválido, horario ocupado, dos pacientes pidiendo el mismo horario a la vez, una urgencia en medio de una reserva y preguntas frecuentes en medio del flujo.

### Agente en n8n

`n8n/agente_turnos.json`: Webhook `POST /turnos` con `{"sesion": "...", "mensaje": "..."}`. Un nodo AI Agent con Gemini, memoria de 20 mensajes por sesión y 5 herramientas: `consultar_faq` (llama al flujo de la etapa 1) y las 4 funciones de turnos de Supabase. Responde `{respuesta}`. La sesión va a ser el número de WhatsApp en la etapa 4.

## WhatsApp (etapa 4)

`n8n/whatsapp.json` conecta el agente con la [WhatsApp Cloud API](https://developers.facebook.com/docs/whatsapp/cloud-api) de Meta, usando el número de prueba gratis (hasta 5 destinatarios verificados).

- `GET /webhook/whatsapp`: verificación de Meta. Devuelve `hub.challenge` solo si `hub.verify_token` coincide; si no, 403.
- `POST /webhook/whatsapp`: recibe los mensajes. Responde 200 enseguida (Meta reintenta si tarda), saca los mensajes entrantes del lote e ignora los avisos de entrega y lectura.
- Cada mensaje va al agente de turnos con el número del paciente como sesión, así la memoria es por persona.
- Si el agente falla (por ejemplo, Gemini sin cupo), el paciente igual recibe un mensaje que le pide escribir de nuevo y le recuerda el 911 si es una urgencia. Si manda audio o una foto, se le pide texto.
- La respuesta sale por `POST graph.facebook.com/v21.0/{phone_number_id}/messages`, con el `phone_number_id` que viene en el mismo webhook.

Pasos en Meta que no son obvios (sin ellos el webhook se verifica pero nunca llegan mensajes reales):

1. **Publicar la app.** Mientras está "sin publicar", Meta solo manda los webhooks de prueba del panel. Para publicarla pide URL de política de privacidad y categoría; la política la sirve otro flujo de n8n (`GET /webhook/privacidad`). Con el número de prueba, publicada o no, el bot solo puede escribirle a los 5 números verificados.
2. **Suscribir la cuenta de WhatsApp Business a la app:** `POST /{waba_id}/subscribed_apps` con el token. El panel no siempre lo hace solo.

Resultado: un "hola" desde un celular real llega al bot y vuelve la respuesta del agente por WhatsApp.

Para importarlo: cambiar `CAMBIAR_POR_TOKEN_DE_VERIFICACION` por un texto propio, crear una credencial *Header Auth* con `Authorization: Bearer <token de Meta>` en el nodo *Enviar por WhatsApp*, activar el flujo y cargar en Meta la URL del webhook y el mismo token de verificación, suscribiendo el campo `messages`.

## MCP server (etapa 5)

`mcp_server/servidor.py` expone el consultorio como un servidor [MCP](https://modelcontextprotocol.io), así cualquier cliente (Claude Desktop, Cursor, un agente propio) puede sacar turnos o consultar las FAQ sin pasar por WhatsApp. Usa el SDK oficial de Python (`mcp` 2.x) y las mismas funciones que el agente, así que las reglas de la base siguen valiendo.

- **Herramientas:** `buscar_faq`, `ver_disponibilidad`, `reservar_turno`, `mis_turnos`, `cambiar_turno` y `cancelar_turno`. Cada una dice si solo lee (`readOnlyHint`) o si borra algo (`destructiveHint`), para que el cliente pida confirmación antes de cancelar.
- **Recursos:** `consultorio://faq` (las 40 preguntas) y `consultorio://especialidades` (días de atención).
- **Prompt:** `asistente_consultorio`, con las mismas instrucciones del bot.

```bash
python -m mcp_server.servidor              # stdio
python -m mcp_server.servidor --http 8000  # streamable HTTP en http://localhost:8000/mcp
python -m evals.mcp_prueba                 # 12 chequeos de punta a punta
```

Para usarlo en Claude Desktop, en `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "consultorio": {
      "command": "python",
      "args": ["-m", "mcp_server.servidor"],
      "cwd": "/ruta/a/bot-whatsapp-consultorio",
      "env": {"SUPABASE_URL": "...", "SUPABASE_SERVICE_ROLE_KEY": "...", "GEMINI_API_KEY": "..."}
    }
  }
}
```

Resultado de `evals/mcp_prueba.py`: **12/12 chequeos OK**. Levanta el server por stdio como un cliente real, lista herramientas y recursos, busca en las FAQ, prueba un día sin atención y hace reservar, intentar un segundo turno con el mismo profesional (lo rechaza), cambiar y cancelar contra Supabase.
