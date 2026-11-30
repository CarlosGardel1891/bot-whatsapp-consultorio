"""Responde una pregunta con RAG: embedding -> buscar_faq (pgvector) -> Gemini.

Uso: python -m rag.responder "¿aceptan OSDE?"
Es el mismo flujo que corre en n8n (n8n/faq_rag.json), útil para evals y pruebas.
"""
import os
import sys
from pathlib import Path

import requests

from rag import gemini, supabase_db

MODELO_CHAT = "gemini-3.5-flash-lite"
SISTEMA = (Path(__file__).resolve().parent.parent / "prompts" / "sistema.md").read_text(encoding="utf-8")


def responder(pregunta: str, k: int = 3) -> dict:
    vector = gemini.embeddings([pregunta], "RETRIEVAL_QUERY")[0]
    fragmentos = supabase_db.buscar(vector, "por_pregunta", k)
    contexto = "\n\n".join(f["contenido"] for f in fragmentos)
    cuerpo = {
        "systemInstruction": {"parts": [{"text": SISTEMA}]},
        "contents": [{"role": "user", "parts": [{"text": f"CONTEXTO:\n{contexto}\n\nMENSAJE DEL PACIENTE:\n{pregunta}"}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 300},
    }
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODELO_CHAT}:generateContent",
        json=cuerpo,
        headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
        timeout=60,
    )
    r.raise_for_status()
    datos = r.json()
    return {
        "respuesta": datos["candidates"][0]["content"]["parts"][0]["text"].strip(),
        "fuentes": [i for f in fragmentos for i in f["faq_ids"]],
        "tokens": datos.get("usageMetadata", {}),
    }


if __name__ == "__main__":
    print(responder(" ".join(sys.argv[1:]))
)
