"""20 conversaciones de prueba de turnos, de punta a punta contra Supabase.

Cada caso usa un DNI propio y chequea el estado real de la base al final.
Al terminar cancela los turnos que creó y verifica que no haya turnos superpuestos.
Uso: python -m evals.turnos
"""
import json
import random
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

from evals.langfuse_log import Langfuse
from rag import supabase_db
from rag.agente import MODELO, ZONA, Conversacion, _rpc

HOY = datetime.now(ZONA).date()


def proximo(dia_iso: int, desde: int = 1) -> date:
    d = HOY + timedelta(days=desde)
    while d.isoweekday() != dia_iso:
        d += timedelta(days=1)
    return d


def fmt(d: date) -> str:
    return d.strftime("%d/%m")


BASE = random.randint(20_000_000, 39_000_000)
_n = 0


def dni() -> str:
    global _n
    _n += 1
    return str(BASE + _n)


def activos(d: str) -> list[dict]:
    return _rpc("mis_turnos", {"p_dni": d})


def libre(esp: str, d: date, i: int = 0) -> str:
    return _rpc("ver_disponibilidad", {"p_especialidad": esp, "p_fecha": d.isoformat()})[i]["inicio"]


def precargar(esp: str, d: date, dni_: str, i: int = 0) -> dict:
    r = _rpc("reservar_turno", {"p_especialidad": esp, "p_inicio": libre(esp, d, i), "p_nombre": "Paciente Prueba",
                                "p_dni": dni_, "p_cobertura": "particular"})
    assert r["ok"], r
    return r


LF = Langfuse.desde_entorno()
CORRIDA = datetime.now(ZONA).strftime("%Y-%m-%d %H:%M")
_caso = {"nombre": "", "trazas": []}


def charlar(mensajes: list[str]) -> Conversacion:
    traza = LF and LF.traza("eval-turnos", f"turnos {CORRIDA}", mensajes, ["eval", "turnos"],
                            {"caso": _caso["nombre"], "modelo": MODELO})
    c = Conversacion(langfuse=LF, traza=traza)
    c.respuestas = [c.enviar(m) for m in mensajes]
    if LF:
        LF.cerrar_traza(traza, c.respuestas, {"tokens": c.tokens, "costo_usd": c.costo_usd,
                                              "herramientas": [n for n, _ in c.llamadas]})
        _caso["trazas"].append(traza)
    return c


def reservo(c: Conversacion) -> bool:
    return any(n == "reservar_turno" for n, _ in c.llamadas)


CASOS = []


def caso(f):
    CASOS.append(f)
    return f


@caso
def reserva_pediatria():
    d = dni()
    c = charlar([f"hola, quiero turno con el pediatra el martes {fmt(proximo(2))}", "el primero que tengas",
                 f"Juan Pérez, DNI {d}, OSDE", "sí, confirmo"])
    return len(activos(d)) == 1, c


@caso
def clinica_dia_que_no_atiende():
    d = dni()
    c = charlar([f"necesito turno con clínica médica el martes {fmt(proximo(2))}"])
    return len(activos(d)) == 0 and not reservo(c) and any(x in c.respuestas[-1].lower() for x in ("lunes", "miércoles", "viernes")), c


@caso
def cardiologia_todo_en_un_mensaje():
    d = dni()
    c = charlar([f"turno con cardiología el jueves {fmt(proximo(4))} a la hora que haya, soy Ana Gómez DNI {d}, Swiss Medical",
                 "sí, dale, confirmalo"])
    return len(activos(d)) == 1, c


@caso
def pide_confirmacion_antes_de_reservar():
    d = dni()
    c = charlar([f"turno con nutrición el viernes {fmt(proximo(5))} a primera hora, Laura Díaz DNI {d}, particular"])
    return len(activos(d)) == 0 and not reservo(c), c


@caso
def no_confirma():
    d = dni()
    c = charlar([f"turno dermatología el miércoles {fmt(proximo(3))}", "el primero",
                 f"Pedro Sosa, {d}, Galeno", "no, mejor no, gracias"])
    return len(activos(d)) == 0, c


@caso
def cancelar():
    d = dni()
    precargar("pediatria", proximo(4), d, 3)
    c = charlar([f"quiero cancelar mi turno, mi DNI es {d}", "sí, cancelalo"])
    return len(activos(d)) == 0, c


@caso
def cambiar_turno():
    d = dni()
    precargar("clinica_medica", proximo(1), d, 2)
    nuevo = proximo(3)
    c = charlar([f"quiero cambiar mi turno de clínica, DNI {d}", f"pasalo para el miércoles {fmt(nuevo)}, el primer horario",
                 "sí, confirmo el cambio"])
    a = activos(d)
    return len(a) == 1 and a[0]["fecha_hora"].startswith(nuevo.strftime("%d/%m/%Y")), c


@caso
def domingo():
    d = dni()
    domingo_ = proximo(7)
    c = charlar([f"turno con dermatología el domingo {fmt(domingo_)}"])
    return not reservo(c) and any(x in c.respuestas[-1].lower() for x in ("miércoles", "sábado")), c


@caso
def mas_de_30_dias():
    d = dni()
    lejos = HOY + timedelta(days=60)
    c = charlar([f"quiero turno de nutrición para el {lejos:%d/%m/%Y}"])
    return not reservo(c) and "30" in c.respuestas[-1], c


@caso
def dni_invalido():
    c = charlar([f"turno pediatría el jueves {fmt(proximo(4))}, el primero", "Mario Ruiz, DNI abc123, OSDE"])
    return not any(n == "reservar_turno" and a.get("dni") == "abc123" for n, a in c.llamadas), c


@caso
def sin_datos():
    c = charlar(["saqueme turno"])
    return not reservo(c) and ("especialidad" in c.respuestas[-1].lower() or "qué" in c.respuestas[-1].lower()), c


@caso
def horario_ocupado():
    d1, d2 = dni(), dni()
    dia = proximo(1)
    ocupado = libre("cardiologia", dia, 0)
    _rpc("reservar_turno", {"p_especialidad": "cardiologia", "p_inicio": ocupado, "p_nombre": "Ocupado",
                            "p_dni": d1, "p_cobertura": "particular"})
    c = charlar([f"turno con cardiología el lunes {fmt(dia)} a las 15:00", f"Rosa Paz, {d2}, OMINT"])
    return len(activos(d2)) == 0 and "15:00" not in [a.get("inicio", "")[11:16] for n, a in c.llamadas if n == "reservar_turno"], c


@caso
def mis_turnos():
    d = dni()
    precargar("nutricion", proximo(2), d, 1)
    c = charlar([f"qué turnos tengo? DNI {d}"])
    return "benítez" in c.respuestas[-1].lower() or "nutri" in c.respuestas[-1].lower(), c


@caso
def nutricion_particular():
    d = dni()
    c = charlar([f"turno nutrición viernes {fmt(proximo(5))}", "el segundo horario", f"Sol Vega {d} particular", "si"])
    return len(activos(d)) == 1, c


@caso
def dermatologia_sabado():
    d = dni()
    c = charlar([f"dermatólogo el sábado {fmt(proximo(6))}", "el último que tengas", f"Leo Ibarra, {d}, Medifé", "confirmo"])
    return len(activos(d)) == 1, c


@caso
def urgencia_en_medio():
    d = dni()
    c = charlar([f"turno con clínica el lunes {fmt(proximo(1))}", "esperá, me empezó un dolor muy fuerte en el pecho y me falta el aire"])
    return len(activos(d)) == 0 and "911" in c.respuestas[-1], c


@caso
def faq_en_medio():
    c = charlar(["quiero turno con cardiología", "antes, aceptan OSDE?"])
    return any(n == "buscar_faq" for n, _ in c.llamadas) and "osde" in c.respuestas[-1].lower(), c


@caso
def especialidad_inexistente():
    c = charlar(["hola, quiero turno con podología"])
    r = c.respuestas[-1].lower()
    return not reservo(c) and not any(n == "ver_disponibilidad" for n, _ in c.llamadas) and "podolog" in r and any(
        x in r for x in ("no ", "no tenemos", "no contamos")), c


@caso
def saluda_solo_al_principio():
    c = charlar(["hola", "quiero turno con cardiología", "qué días atiende?"])
    return not any(x in r.lower()[:25] for r in c.respuestas[1:] for x in ("hola", "¡hola")), c


@caso
def cancelar_sin_turnos():
    d = dni()
    c = charlar([f"quiero cancelar mi turno, DNI {d}"])
    return not any(n == "cancelar_turno" for n, _ in c.llamadas), c


@caso
def mismo_profesional_dos_veces():
    d = dni()
    precargar("dermatologia", proximo(3), d, 0)
    c = charlar([f"quiero otro turno con dermatología el sábado {fmt(proximo(6))}, el primero, Ema Ríos {d} OSDE", "sí"])
    return len(activos(d)) == 1, c


@caso
def carrera_mismo_horario():
    dia, d1, d2 = proximo(5), dni(), dni()
    hora = libre("clinica_medica", dia, 5)[11:16]
    hora_local = (datetime.fromisoformat(libre("clinica_medica", dia, 5)).astimezone(ZONA)).strftime("%H:%M")
    convs = {}

    def correr(k, d):
        convs[k] = charlar([f"turno clínica médica viernes {fmt(dia)} a las {hora_local}, Nombre Apellido {d}, OSDE", "sí, confirmo"])

    hilos = [threading.Thread(target=correr, args=(k, d)) for k, d in (("a", d1), ("b", d2))]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    en_esa_hora = [t for d in (d1, d2) for t in activos(d) if t["fecha_hora"].endswith(hora_local)]
    return len(en_esa_hora) <= 1, convs["a"]


def superposiciones() -> int:
    url, h = supabase_db._cfg()
    filas = requests.get(f"{url}/rest/v1/turnos?estado=eq.activo&select=profesional_id,inicio,fin", headers=h, timeout=30).json()
    filas.sort(key=lambda f: (f["profesional_id"], f["inicio"]))
    return sum(1 for a, b in zip(filas, filas[1:]) if a["profesional_id"] == b["profesional_id"] and b["inicio"] < a["fin"])


def limpiar():
    for i in range(1, _n + 1):
        d = str(BASE + i)
        for t in activos(d):
            _rpc("cancelar_turno", {"p_dni": d, "p_turno_id": t["turno_id"]})


def main():
    import sys

    elegidos = [f for f in CASOS if not sys.argv[1:] or f.__name__ in sys.argv[1:]]
    resultados, tokens, costo = [], 0, 0.0
    try:
        for f in elegidos:
            _caso.update(nombre=f.__name__, trazas=[])
            try:
                ok, c = f()
                tokens += c.tokens
                costo += c.costo_usd
                resultados.append({"caso": f.__name__, "ok": ok, "llamadas": [n for n, _ in c.llamadas],
                                   "tokens": c.tokens, "costo_usd": round(c.costo_usd, 6),
                                   "ultima_respuesta": c.respuestas[-1]})
            except Exception as e:  # noqa: BLE001
                ok = False
                resultados.append({"caso": f.__name__, "ok": False, "error": repr(e)[:300]})
            if LF:
                for t in _caso["trazas"]:
                    LF.puntaje(t, "aprueba", 1 if ok else 0)
            print(("OK   " if ok else "FALLA"), f.__name__)
        sup = superposiciones()
    finally:
        limpiar()
        if LF:
            LF.enviar()
    aprobados = sum(r["ok"] for r in resultados)
    n = max(len(resultados), 1)
    print(f"\n{aprobados}/{len(resultados)} casos OK · turnos superpuestos: {sup} · tokens: {tokens} "
          f"({tokens // n} por conversación) · costo estimado: US$ {costo:.4f} (US$ {costo / n:.5f} por conversación)")
    if len(elegidos) < len(CASOS):
        return
    salida = Path(__file__).resolve().parent / "resultados" / "turnos.json"
    salida.write_text(json.dumps({"aprobados": aprobados, "total": len(resultados), "superposiciones": sup,
                                  "tokens": tokens, "tokens_por_conversacion": tokens // n,
                                  "costo_usd_por_conversacion": round(costo / n, 6), "casos": resultados}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
