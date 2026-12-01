"""Agente del consultorio: Gemini con tool calling sobre Supabase.

Herramientas: buscar_faq (RAG), ver_disponibilidad, reservar_turno, mis_turnos, cancelar_turno.
Uso interactivo: python -m rag.agente
"""
import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from rag import gemini, supabase_db

MODELO = "gemini-3.5-flash-lite"
ZONA = ZoneInfo("America/Montevideo")
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODELO}:generateContent"
RAIZ = Path(__file__).resolve().parent.parent
SISTEMA = (RAIZ / "prompts" / "sistema.md").read_text(encoding="utf-8") + (RAIZ / "prompts" / "turnos.md").read_text(encoding="utf-8")

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
DIAS_ATENCION = {
    "clinica_medica": ["lunes", "miércoles", "viernes"],
    "pediatria": ["martes", "jueves"],
    "cardiologia": ["lunes", "jueves"],
    "dermatologia": ["miércoles", "sábado"],
    "nutricion": ["martes", "viernes"],
}
ESPECIALIDADES = ["clinica_medica", "pediatria", "cardiologia", "dermatologia", "nutricion"]
HERRAMIENTAS = [{"functionDeclarations": [
    {"name": "buscar_faq",
     "description": "Busca en las preguntas frecuentes del consultorio (horarios, obras sociales, precios, estudios, trámites).",
     "parameters": {"type": "object", "properties": {"consulta": {"type": "string"}}, "required": ["consulta"]}},
    {"name": "ver_disponibilidad",
     "description": "Lista los turnos libres de una especialidad en una fecha. Solo hay turnos hasta 30 días adelante.",
     "parameters": {"type": "object", "properties": {
         "especialidad": {"type": "string", "enum": ESPECIALIDADES},
         "fecha": {"type": "string", "description": "YYYY-MM-DD"}},
         "required": ["especialidad", "fecha"]}},
    {"name": "reservar_turno",
     "description": "Reserva un turno libre. Usar solo después de ver_disponibilidad y con todos los datos del paciente confirmados.",
     "parameters": {"type": "object", "properties": {
         "especialidad": {"type": "string", "enum": ESPECIALIDADES},
         "inicio": {"type": "string", "description": "El valor 'inicio' exacto que devolvió ver_disponibilidad"},
         "nombre": {"type": "string", "description": "Nombre y apellido"},
         "dni": {"type": "string", "description": "Solo números"},
         "cobertura": {"type": "string", "description": "Obra social o 'particular'"}},
         "required": ["especialidad", "inicio", "nombre", "dni", "cobertura"]}},
    {"name": "mis_turnos",
     "description": "Lista los turnos activos de un paciente.",
     "parameters": {"type": "object", "properties": {"dni": {"type": "string"}}, "required": ["dni"]}},
    {"name": "cambiar_turno",
     "description": "Cambia un turno activo a otro horario libre de la misma especialidad, en un solo paso. "
                    "Usar el turno_id de mis_turnos y un 'inicio' de ver_disponibilidad.",
     "parameters": {"type": "object", "properties": {
         "dni": {"type": "string"}, "turno_id": {"type": "integer"},
         "nuevo_inicio": {"type": "string"}}, "required": ["dni", "turno_id", "nuevo_inicio"]}},
    {"name": "cancelar_turno",
     "description": "Cancela un turno activo. Usar el turno_id que devolvió mis_turnos.",
     "parameters": {"type": "object", "properties": {
         "dni": {"type": "string"}, "turno_id": {"type": "integer"}}, "required": ["dni", "turno_id"]}},
]}]


def _rpc(nombre: str, args: dict):
    url, h = supabase_db._cfg()
    r = requests.post(f"{url}/rest/v1/rpc/{nombre}", json=args, headers=h, timeout=30)
    r.raise_for_status()
    return r.json()


def ejecutar(nombre: str, a: dict):
    if nombre == "buscar_faq":
        v = gemini.embeddings([a["consulta"]], "RETRIEVAL_QUERY")[0]
        return [f["contenido"] for f in supabase_db.buscar(v, "por_pregunta", 3)]
    if nombre == "ver_disponibilidad":
        fecha = date.fromisoformat(a["fecha"])
        hoy = datetime.now(ZONA).date()
        if not hoy <= fecha <= hoy + timedelta(days=30):
            return {"error": "Solo se dan turnos desde hoy y con hasta 30 días de anticipación "
                             f"(hasta el {hoy + timedelta(days=30):%d/%m/%Y})."}
        libres = _rpc("ver_disponibilidad", {"p_especialidad": a["especialidad"], "p_fecha": a["fecha"]})
        if libres:
            return libres[:12]
        dias = DIAS_ATENCION[a["especialidad"]]
        if DIAS[fecha.weekday()] not in dias:
            return {"error": f"Esa especialidad no atiende los {DIAS[fecha.weekday()].rstrip('s')}s. Atiende: {', '.join(dias)}."}
        return {"error": "No quedan turnos libres ese día."}
    if nombre == "reservar_turno":
        return _rpc("reservar_turno", {"p_especialidad": a["especialidad"], "p_inicio": a["inicio"],
                                       "p_nombre": a["nombre"], "p_dni": a["dni"], "p_cobertura": a["cobertura"]})
    if nombre == "mis_turnos":
        turnos = _rpc("mis_turnos", {"p_dni": a["dni"]})
        if not turnos:
            return "No tiene turnos activos."
        url, h = supabase_db._cfg()
        datos = requests.get(f"{url}/rest/v1/turnos?id=in.({','.join(str(t['turno_id']) for t in turnos)})"
                             "&select=id,paciente_nombre,cobertura", headers=h, timeout=30).json()
        extra = {d["id"]: d for d in datos}
        return [{**t, "paciente_nombre": extra[t["turno_id"]]["paciente_nombre"],
                 "cobertura": extra[t["turno_id"]]["cobertura"]} for t in turnos]
    if nombre == "cambiar_turno":
        return cambiar_turno(a["dni"], int(a["turno_id"]), a["nuevo_inicio"])
    if nombre == "cancelar_turno":
        return _rpc("cancelar_turno", {"p_dni": a["dni"], "p_turno_id": int(a["turno_id"])})
    return {"error": f"herramienta desconocida {nombre}"}


def cambiar_turno(dni: str, turno_id: int, nuevo_inicio: str) -> dict:
    """Cancela el turno viejo y reserva el nuevo; si la reserva falla, recupera el viejo."""
    url, h = supabase_db._cfg()
    filas = requests.get(f"{url}/rest/v1/turnos?id=eq.{turno_id}&paciente_dni=eq.{dni}&estado=eq.activo"
                         "&select=inicio,paciente_nombre,cobertura,profesionales(especialidad)", headers=h, timeout=30).json()
    if not filas:
        return {"ok": False, "error": "No encontré un turno activo con ese número para ese DNI."}
    viejo = filas[0]
    esp = viejo["profesionales"]["especialidad"]
    _rpc("cancelar_turno", {"p_dni": dni, "p_turno_id": turno_id})
    datos = {"p_especialidad": esp, "p_nombre": viejo["paciente_nombre"], "p_dni": dni, "p_cobertura": viejo["cobertura"]}
    nuevo = _rpc("reservar_turno", {**datos, "p_inicio": nuevo_inicio})
    if not nuevo.get("ok"):
        _rpc("reservar_turno", {**datos, "p_inicio": viejo["inicio"]})
        return {"ok": False, "error": nuevo.get("error", "No se pudo cambiar.") + " Tu turno anterior sigue igual."}
    return nuevo


# Precio de referencia por millón de tokens (USD) para estimar el costo con plan pago.
# El plan gratis no cobra; se puede ajustar con PRECIO_ENTRADA_USD / PRECIO_SALIDA_USD.
PRECIO_ENTRADA = float(os.environ.get("PRECIO_ENTRADA_USD", "0.10"))
PRECIO_SALIDA = float(os.environ.get("PRECIO_SALIDA_USD", "0.40"))


def _ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


class Conversacion:
    def __init__(self, ahora: datetime | None = None, langfuse=None, traza: str | None = None):
        self.historial: list[dict] = []
        self.llamadas: list[tuple[str, dict]] = []
        self.tokens = 0
        self.tokens_entrada = 0
        self.tokens_salida = 0
        self.ahora = ahora or datetime.now(ZONA)
        self.lf, self.traza = langfuse, traza

    @property
    def costo_usd(self) -> float:
        return (self.tokens_entrada * PRECIO_ENTRADA + self.tokens_salida * PRECIO_SALIDA) / 1_000_000

    def enviar(self, mensaje: str) -> str:
        self.historial.append({"role": "user", "parts": [{"text": mensaje}]})
        hoy = f"\n\nHoy es {DIAS[self.ahora.weekday()]} {self.ahora:%Y-%m-%d}, hora {self.ahora:%H:%M} (Montevideo)."
        for _ in range(8):
            cuerpo = {"systemInstruction": {"parts": [{"text": SISTEMA + hoy}]},
                      "contents": self.historial, "tools": HERRAMIENTAS,
                      "generationConfig": {"temperature": 0.2}}
            inicio = _ahora_utc()
            for intento in range(6):
                r = requests.post(URL, json=cuerpo, headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, timeout=90)
                if r.status_code not in (429, 500, 503):
                    break
                time.sleep(5 * 2 ** intento)
            r.raise_for_status()
            datos = r.json()
            uso = datos.get("usageMetadata", {})
            self.tokens += uso.get("totalTokenCount", 0)
            entrada = uso.get("promptTokenCount", 0)
            salida = uso.get("totalTokenCount", 0) - entrada
            self.tokens_entrada += entrada
            self.tokens_salida += salida
            contenido = datos["candidates"][0]["content"]
            if self.lf:
                self.lf.generacion(self.traza, MODELO, inicio, _ahora_utc(), self.historial[-1]["parts"],
                                   contenido.get("parts"), entrada, salida,
                                   (entrada * PRECIO_ENTRADA + salida * PRECIO_SALIDA) / 1_000_000)
            self.historial.append(contenido)
            llamadas = [p["functionCall"] for p in contenido.get("parts", []) if "functionCall" in p]
            if not llamadas:
                return "".join(p.get("text", "") for p in contenido.get("parts", [])).strip()
            respuestas = []
            for c in llamadas:
                args = c.get("args", {})
                self.llamadas.append((c["name"], args))
                t0 = _ahora_utc()
                try:
                    res = ejecutar(c["name"], args)
                except requests.HTTPError as e:
                    res = {"error": e.response.text[:300]}
                if self.lf:
                    self.lf.herramienta(self.traza, c["name"], t0, _ahora_utc(), args, res)
                respuestas.append({"functionResponse": {"name": c["name"], "response": {"resultado": res}}})
            self.historial.append({"role": "user", "parts": respuestas})
        return "Perdón, no pude resolverlo. Te paso con recepción."


if __name__ == "__main__":
    conv = Conversacion()
    while True:
        try:
            print("Bot:", conv.enviar(input("Vos: ")))
        except (EOFError, KeyboardInterrupt):
            break
