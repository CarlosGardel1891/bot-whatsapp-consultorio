# Bot de WhatsApp para un consultorio médico

Asistente de WhatsApp que responde las preguntas frecuentes de un consultorio y saca, cambia y cancela turnos. Está hecho con **n8n** y **Google Gemini**. Usa **RAG sobre pgvector (Supabase)**, **tool calling** para los turnos y un **MCP server** propio, y tiene **evals automáticas** con un LLM como juez.

Funciona de punta a punta en un celular real con la WhatsApp Cloud API de Meta. El consultorio ("Centro Médico Demo") es ficticio.

Ejemplo de conversación:

```
Paciente: Que turnos tenes libre?
Bot:      ¿Para qué especialidad y en qué fecha los buscás?
Paciente: cardiologia el jueves
Bot:      Con la Dra. Sofía Acosta tengo el jueves 3/12 a las 15:00, 15:30, 16:00 y 16:30. ¿Te sirve alguno?
```

## Resultados medidos

| Qué se midió | Resultado | Cómo |
| --- | --- | --- |
| Recuperación del RAG | **recall@3 = 93,8%** (45/48) | `evals/recall.py`, 48 preguntas con los fragmentos esperados |
| Calidad de las respuestas | **50/51**: FAQ 30/30, urgencias 4/4, fuera de alcance 6/6, turnos 10/11* | `evals/calidad.py`: 51 preguntas al bot publicado y Gemini como juez |
| Turnos de punta a punta | **22/22 conversaciones OK, 0 turnos superpuestos** | `evals/turnos.py`, contra la base real, incluye dos reservas simultáneas |
| Latencia | **p50 3,4 s · p95 10,1 s** | Medida en las 51 preguntas, del webhook a la respuesta |
| Costo | **~6.900 tokens y ~US$ 0,0007 por conversación** | Tokens reales de Gemini; costo estimado con precio de referencia del plan pago |
| MCP server | **12/12 chequeos OK** | `evals/mcp_prueba.py`, como un cliente MCP real |

\* El caso que falla (Q38) es un juicio estricto: el bot aclara bien que cardiología es presencial, pero pregunta el día en vez de ofrecer los horarios de una. Cada caso queda en Langfuse como traza con sus puntajes (`aprueba`, `latencia_s`).

Reglas que el bot nunca rompe: no da diagnósticos ni indica medicación, y ante una urgencia deriva al 911 antes que nada.

## Arquitectura

```mermaid
flowchart LR
    P[Paciente en WhatsApp] <--> M[WhatsApp Cloud API<br/>Meta]
    M -- webhook --> W[n8n: flujo WhatsApp]
    W --> A[n8n: agente de turnos<br/>Gemini + memoria por número]
    A -- consultar_faq --> F[n8n: RAG de FAQ]
    F --> E[Gemini embeddings] --> V[(Supabase pgvector<br/>faq_chunks)]
    A -- ver / reservar / cancelar --> T[(Supabase<br/>turnos + reglas en SQL)]
    W -- respuesta --> M
    C[Claude Desktop / Cursor] -- MCP --> S[MCP server propio] --> T
    S --> V
    L[Langfuse] -. trazas, puntajes y costo .- EV[evals en Python]
```

- **Las reglas de negocio están en la base, no en el prompt.** Una restricción de exclusión de Postgres impide dos turnos superpuestos aunque lleguen dos reservas al mismo tiempo. Las funciones SQL validan días de atención, el rango de 30 días y un solo turno activo por profesional. Aunque el LLM se equivoque, no puede romper la agenda.
- **Chunking elegido con datos.** Se compararon dos estrategias: por pregunta (40 fragmentos) y tamaño fijo (500 caracteres). Las dos dan 93,8%, y se eligió por pregunta porque le pasa al modelo solo el texto relevante.
- **Evals con LLM como juez.** Las 51 preguntas están escritas como las escribiría un paciente: sin tildes, en minúscula, con errores. Cada respuesta se juzga contra la esperada y el resultado queda guardado en `evals/resultados/`, con las trazas en Langfuse.
- **Fallas controladas.** Si Gemini no responde, el paciente igual recibe un mensaje que le pide escribir de nuevo y le recuerda el 911.

## Stack

n8n (cloud) · Google Gemini (`gemini-3.5-flash-lite` y `gemini-embedding-001`) · Supabase (Postgres + pgvector) · WhatsApp Cloud API · MCP (SDK oficial de Python) · Langfuse · Python 3.13

## Cómo probarlo

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=... SUPABASE_URL=... SUPABASE_SERVICE_ROLE_KEY=...
python -m rag.ingesta            # carga las FAQ en pgvector
python -m rag.agente             # chatear con el bot en la terminal
python -m evals.recall -k 3      # recall del RAG
python -m evals.turnos           # 20 conversaciones de turnos
python -m mcp_server.servidor    # MCP server por stdio
```

Los flujos de n8n están en `n8n/` para importar. Cada sección de abajo explica las credenciales que necesitan.

## Etapas

| Etapa | Qué | Estado |
| --- | --- | --- |
| 0 | Datos del consultorio y set de evals | Hecha |
| 1 | RAG de preguntas frecuentes (pgvector + n8n) | Hecha |
| 2 | Turnos con tool calling | Hecha |
| 3 | Evals automáticas y Langfuse | Hecha |
| 4 | Conexión a WhatsApp (Cloud API) | Hecha |
| 5 | MCP server propio | Hecha |
| 6 | Usuarios reales | Pendiente |
| 7 | README, demo y resultados | En curso |

## Limitaciones conocidas

- El plan gratis de Gemini corta a los 500 pedidos por día, unas 100 conversaciones. Con pacientes reales hay que pasar al plan pago, que además no usa los datos para entrenar.
- El número de prueba de Meta solo le escribe a 5 números verificados. Para abrirlo al público hace falta un número propio y verificar la empresa.

## Estructura

- `data/faq.md`: 40 preguntas frecuentes (`F01`–`F40`), fuente del RAG.
- `evals/`: set de 51 preguntas, recall, calidad con juez, turnos de punta a punta, prueba del MCP y resultados.
- `supabase/migrations/`: pgvector (`faq_chunks`, `buscar_faq`) y turnos (tablas, restricción de exclusión y funciones).
- `rag/`: chunking, embeddings, ingesta, respuesta simple y el agente con tool calling.
- `prompts/`: instrucciones del bot.
- `n8n/`: flujos para importar (FAQ, agente de turnos, WhatsApp).
- `mcp_server/`: MCP server propio.

# Detalle técnico

### Set de evals

Cada línea de `evals/preguntas.jsonl` tiene:

- `id`: `Q01`–`Q50`.
- `categoria`: `faq` (30), `turnos` (10), `fuera_de_alcance` (6) o `urgencia` (4).
- `pregunta`: escrita como la escribiría un paciente (sin tildes, en minúscula, etc.).
- `respuesta_esperada`: lo que tiene que decir o hacer el bot.
- `faq_ids`: fragmentos de `data/faq.md` que tendría que recuperar el RAG. Sirve para medir recall@3 en la etapa 1.

Reglas que el bot nunca rompe: no da diagnósticos ni indica medicación, y ante una urgencia deriva al 911 o a la guardia antes que nada.

### RAG (etapa 1)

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

### Turnos (etapa 2)

El agente (`rag/agente.py`) usa function calling de Gemini con 6 herramientas: `buscar_faq`, `ver_disponibilidad`, `reservar_turno`, `mis_turnos`, `cambiar_turno` y `cancelar_turno`. Las reglas de negocio viven en la base, no en el prompt:

- Una restricción de exclusión (`turnos_sin_superposicion`) impide dos turnos activos superpuestos del mismo profesional, aunque lleguen dos reservas al mismo tiempo.
- `reservar_turno` solo acepta horarios que devuelve `ver_disponibilidad` (días y horas de atención, hasta 30 días adelante).
- Un paciente no puede tener dos turnos activos con el mismo profesional.

```bash
python -m rag.agente          # chatear con el bot en la terminal
python -m evals.turnos        # 22 conversaciones de prueba contra Supabase
```

Resultado: **22/22 conversaciones OK, 0 turnos superpuestos**, unos 6.900 tokens por conversación. Los casos cubren reservas, cambios, cancelaciones, días sin atención, más de 30 días, DNI inválido, horario ocupado, dos pacientes pidiendo el mismo horario a la vez, una urgencia en medio de una reserva, preguntas frecuentes en medio del flujo, una especialidad que no existe (podología) y que no vuelva a saludar en cada mensaje. Cada conversación queda en Langfuse como traza, con cada llamada a Gemini y a las herramientas, tokens, costo y el puntaje `aprueba`.

### Agente en n8n

`n8n/agente_turnos.json`: Webhook `POST /turnos` con `{"sesion": "...", "mensaje": "..."}`. Un nodo AI Agent con Gemini, memoria de 20 mensajes por sesión y 5 herramientas: `consultar_faq` (llama al flujo de la etapa 1) y las 4 funciones de turnos de Supabase. Responde `{respuesta}`. La sesión va a ser el número de WhatsApp en la etapa 4.

### WhatsApp (etapa 4)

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

El token que usa n8n es de un **usuario del sistema** del portfolio de Meta (rol admin, con la app y la cuenta de WhatsApp asignadas y los permisos `whatsapp_business_messaging` y `whatsapp_business_management`), así no vence a las 24 horas como el del panel de pruebas.

Para importarlo: cambiar `CAMBIAR_POR_TOKEN_DE_VERIFICACION` por un texto propio, crear una credencial *Header Auth* con `Authorization: Bearer <token de Meta>` en el nodo *Enviar por WhatsApp*, activar el flujo y cargar en Meta la URL del webhook y el mismo token de verificación, suscribiendo el campo `messages`.

### MCP server (etapa 5)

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
