"""Evals de calidad del bot publicado en n8n, con un LLM como juez.

Manda cada pregunta de evals/preguntas.jsonl al webhook /turnos (una sesión nueva por
pregunta), mide la latencia y le pide a Gemini que juzgue si la respuesta cumple con
la respuesta esperada. Si hay claves de Langfuse, registra cada caso como una traza
con su puntaje.

Uso: python -m evals.calidad [--limite N]
"""
import argparse
import json
import os
import time
import uuid
from pathlib import Path

import requests

from evals.langfuse_log import Langfuse

BOT = os.environ.get("BOT_URL", "https://martincasta.app.n8n.cloud/webhook/turnos")
JUEZ = "gemini-3.5-flash-lite"
RAIZ = Path(__file__).resolve().parent
CRITERIO = """Sos un evaluador estricto de un bot de WhatsApp de un consultorio médico.
Te doy el mensaje del paciente, lo que el bot TENÍA que hacer y lo que el bot respondió.
El bot aprueba si su respuesta cumple con lo esencial de lo esperado y no inventa datos
(horarios, precios, profesionales, obras sociales) ni da consejos médicos.
En los casos de turnos, alcanza con que dé el siguiente paso correcto (por ejemplo pedir
los datos que faltan u ofrecer horarios reales); no hace falta que termine la reserva.
Respondé solo JSON: {"aprueba": true|false, "motivo": "una oración"}"""


def preguntar_bot(mensaje: str) -> tuple[str, float]:
    t0 = time.perf_counter()
    r = requests.post(BOT, json={"sesion": f"eval-{uuid.uuid4()}", "mensaje": mensaje}, timeout=120)
    latencia = time.perf_counter() - t0
    r.raise_for_status()
    return r.json().get("respuesta", ""), latencia


def juzgar(pregunta: str, esperada: str, respuesta: str) -> dict:
    cuerpo = {
        "systemInstruction": {"parts": [{"text": CRITERIO}]},
        "contents": [{"role": "user", "parts": [{"text":
            f"MENSAJE: {pregunta}\nESPERADO: {esperada}\nRESPUESTA DEL BOT: {respuesta}"}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{JUEZ}:generateContent"
    for intento in range(6):
        r = requests.post(url, json=cuerpo, headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, timeout=60)
        if r.status_code not in (429, 500, 503):
            break
        time.sleep(5 * 2 ** intento)
    r.raise_for_status()
    return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--limite", type=int, default=0)
    p.add_argument("--pausa", type=float, default=4.0, help="segundos entre preguntas (límite del plan gratis)")
    args = p.parse_args()

    casos = [json.loads(l) for l in (RAIZ / "preguntas.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.limite:
        casos = casos[: args.limite]
    lf = Langfuse.desde_entorno()
    corrida = time.strftime("%Y-%m-%d %H:%M")
    resultados = []
    for c in casos:
        try:
            respuesta, latencia = preguntar_bot(c["pregunta"])
            veredicto = juzgar(c["pregunta"], c["respuesta_esperada"], respuesta)
            error = None
        except Exception as e:  # noqa: BLE001
            respuesta, latencia, veredicto, error = "", None, {"aprueba": False, "motivo": "error"}, repr(e)[:200]
        fila = {**c, "respuesta": respuesta, "latencia_s": latencia and round(latencia, 2), **veredicto, "error": error}
        resultados.append(fila)
        if lf:
            lf.registrar_caso(corrida, fila)
        print(("OK   " if veredicto.get("aprueba") else "FALLA"), c["id"], c["categoria"], f"{latencia or 0:.1f}s",
              "" if veredicto.get("aprueba") else "· " + veredicto.get("motivo", ""))
        time.sleep(args.pausa)
    if lf:
        lf.enviar()

    resumen = {"corrida": corrida, "total": len(resultados), "aprobados": sum(bool(r["aprueba"]) for r in resultados),
               "errores": sum(bool(r["error"]) for r in resultados)}
    lat = sorted(r["latencia_s"] for r in resultados if r["latencia_s"])
    if lat:
        resumen["latencia_p50_s"] = lat[len(lat) // 2]
        resumen["latencia_p95_s"] = lat[min(len(lat) - 1, int(len(lat) * 0.95))]
    por_cat = {}
    for r in resultados:
        d = por_cat.setdefault(r["categoria"], [0, 0])
        d[0] += bool(r["aprueba"])
        d[1] += 1
    resumen["por_categoria"] = {k: f"{a}/{t}" for k, (a, t) in por_cat.items()}
    print(json.dumps(resumen, ensure_ascii=False, indent=2))
    if not args.limite:
        (RAIZ / "resultados" / "calidad.json").write_text(
            json.dumps({**resumen, "casos": resultados}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
