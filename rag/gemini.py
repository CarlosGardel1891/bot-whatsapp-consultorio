"""Embeddings con Gemini (gemini-embedding-001, 768 dimensiones)."""
import os
import time

import requests

MODELO = "gemini-embedding-001"
DIMENSIONES = 768
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODELO}:batchEmbedContents"


def embeddings(textos: list[str], tipo: str) -> list[list[float]]:
    """tipo: RETRIEVAL_DOCUMENT para los fragmentos, RETRIEVAL_QUERY para las preguntas."""
    clave = os.environ["GEMINI_API_KEY"]
    salida: list[list[float]] = []
    for i in range(0, len(textos), 100):
        lote = textos[i : i + 100]
        cuerpo = {
            "requests": [
                {
                    "model": f"models/{MODELO}",
                    "content": {"parts": [{"text": t}]},
                    "taskType": tipo,
                    "outputDimensionality": DIMENSIONES,
                }
                for t in lote
            ]
        }
        for intento in range(5):
            r = requests.post(URL, json=cuerpo, headers={"x-goog-api-key": clave}, timeout=60)
            if r.status_code != 429:
                break
            time.sleep(2 ** intento * 5)  # plan gratis: límite por minuto
        r.raise_for_status()
        salida += [e["values"] for e in r.json()["embeddings"]]
    return salida
