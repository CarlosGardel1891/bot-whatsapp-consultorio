"""Mide recall@k del RAG con el set de evals/preguntas.jsonl.

Una pregunta cuenta como acierto si entre los k fragmentos recuperados aparece
al menos uno de sus faq_ids esperados. Se saltean las preguntas sin faq_ids.

Uso:
  python -m evals.recall --modo local      # embeddings en memoria, sin base de datos
  python -m evals.recall --modo supabase   # búsqueda real con pgvector (buscar_faq)
"""
import argparse
import json
from pathlib import Path

import numpy as np

from rag import chunking, gemini

PREGUNTAS = Path(__file__).resolve().parent / "preguntas.jsonl"


def cargar_preguntas() -> list[dict]:
    filas = [json.loads(l) for l in PREGUNTAS.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [f for f in filas if f["faq_ids"]]


def recuperar_local(estrategia: str, consultas: np.ndarray, k: int) -> list[list[list[str]]]:
    chunks = chunking.generar(estrategia)
    docs = np.array(gemini.embeddings([c.contenido for c in chunks], "RETRIEVAL_DOCUMENT"))
    docs /= np.linalg.norm(docs, axis=1, keepdims=True)
    q = consultas / np.linalg.norm(consultas, axis=1, keepdims=True)
    top = np.argsort(-(q @ docs.T), axis=1)[:, :k]
    return [[chunks[j].faq_ids for j in fila] for fila in top]


def recuperar_supabase(estrategia: str, consultas: np.ndarray, k: int) -> list[list[list[str]]]:
    from rag import supabase_db

    return [[r["faq_ids"] for r in supabase_db.buscar(list(map(float, q)), estrategia, k)] for q in consultas]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--modo", default="local", choices=["local", "supabase"])
    p.add_argument("-k", type=int, default=3)
    p.add_argument("--detalle", action="store_true", help="lista las preguntas falladas")
    args = p.parse_args()

    preguntas = cargar_preguntas()
    consultas = np.array(gemini.embeddings([f["pregunta"] for f in preguntas], "RETRIEVAL_QUERY"))
    recuperar = recuperar_local if args.modo == "local" else recuperar_supabase

    resultados = {}
    for e in chunking.ESTRATEGIAS:
        recuperados = recuperar(e, consultas, args.k)
        fallas = [
            f for f, rec in zip(preguntas, recuperados)
            if not set(f["faq_ids"]) & {i for ids in rec for i in ids}
        ]
        recall = 1 - len(fallas) / len(preguntas)
        resultados[e] = {"recall": round(recall, 3), "fallas": [f["id"] for f in fallas]}
        print(f"{e:13s} recall@{args.k} = {recall:.1%} ({len(preguntas) - len(fallas)}/{len(preguntas)})")
        if args.detalle:
            for f in fallas:
                print(f"   {f['id']} {f['pregunta']!r} esperaba {f['faq_ids']}")
    salida = Path(__file__).resolve().parent / "resultados" / f"recall_{args.modo}.json"
    salida.parent.mkdir(exist_ok=True)
    salida.write_text(json.dumps({"k": args.k, "modelo": gemini.MODELO, **resultados}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
