"""Corta data/faq.md, calcula embeddings con Gemini y los guarda en Supabase.

Uso: python -m rag.ingesta [--estrategia por_pregunta|tamano_fijo|todas]
Necesita GEMINI_API_KEY, SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY.
"""
import argparse

from rag import chunking, gemini, supabase_db


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--estrategia", default="todas", choices=[*chunking.ESTRATEGIAS, "todas"])
    args = p.parse_args()
    estrategias = chunking.ESTRATEGIAS if args.estrategia == "todas" else [args.estrategia]
    for e in estrategias:
        chunks = chunking.generar(e)
        vectores = gemini.embeddings([c.contenido for c in chunks], "RETRIEVAL_DOCUMENT")
        supabase_db.borrar_estrategia(e)
        supabase_db.insertar(
            [
                {"estrategia": e, "faq_ids": c.faq_ids, "contenido": c.contenido, "embedding": v}
                for c, v in zip(chunks, vectores)
            ]
        )
        print(f"{e}: {len(chunks)} fragmentos cargados")


if __name__ == "__main__":
    main()
