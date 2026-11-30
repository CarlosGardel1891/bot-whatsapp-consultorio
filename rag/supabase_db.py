"""Acceso a Supabase por la API REST, con la service role key (solo backend)."""
import os

import requests


def _cfg():
    url = os.environ["SUPABASE_URL"].rstrip("/")
    clave = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    return url, {"apikey": clave, "Authorization": f"Bearer {clave}", "Content-Type": "application/json"}


def borrar_estrategia(estrategia: str) -> None:
    url, h = _cfg()
    requests.delete(f"{url}/rest/v1/faq_chunks?estrategia=eq.{estrategia}", headers=h, timeout=30).raise_for_status()


def insertar(filas: list[dict]) -> None:
    url, h = _cfg()
    requests.post(f"{url}/rest/v1/faq_chunks", json=filas, headers=h, timeout=60).raise_for_status()


def buscar(embedding: list[float], estrategia: str, cantidad: int = 3) -> list[dict]:
    url, h = _cfg()
    r = requests.post(
        f"{url}/rest/v1/rpc/buscar_faq",
        json={"consulta": embedding, "p_estrategia": estrategia, "cantidad": cantidad},
        headers=h,
        timeout=30,
    )
    r.raise_for_status()
    return r.json()
