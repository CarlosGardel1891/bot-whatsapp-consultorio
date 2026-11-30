"""Dos estrategias de chunking para data/faq.md.

- por_pregunta: un fragmento por cada pregunta (### Fxx), con el título de su sección.
- tamano_fijo: ventanas de N caracteres con solapamiento, sin mirar la estructura.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

FAQ_PATH = Path(__file__).resolve().parent.parent / "data" / "faq.md"
PREGUNTA_RE = re.compile(r"^### (F\d\d)\. (.+)$")


@dataclass
class Chunk:
    estrategia: str
    contenido: str
    faq_ids: list[str] = field(default_factory=list)


def _parsear(texto: str) -> list[tuple[str, str, str]]:
    """Devuelve (faq_id, seccion, 'pregunta\\nrespuesta') por cada pregunta."""
    items, seccion, actual = [], "", None
    for linea in texto.splitlines():
        if linea.startswith("## "):
            seccion = linea[3:].strip()
        elif m := PREGUNTA_RE.match(linea):
            actual = [m.group(1), seccion, m.group(2).strip()]
            items.append(actual)
        elif actual and linea.strip() and not linea.startswith(">"):
            actual[2] += "\n" + linea.strip()
    return [tuple(i) for i in items]


def por_pregunta(texto: str) -> list[Chunk]:
    return [Chunk("por_pregunta", f"{sec}\n{qa}", [fid]) for fid, sec, qa in _parsear(texto)]


def tamano_fijo(texto: str, tamano: int = 500, solapamiento: int = 100) -> list[Chunk]:
    # Texto corrido de todas las preguntas, guardando en qué rango cae cada FAQ.
    partes, rangos, pos = [], [], 0
    for fid, _, qa in _parsear(texto):
        bloque = qa + "\n\n"
        partes.append(bloque)
        rangos.append((fid, pos, pos + len(bloque)))
        pos += len(bloque)
    corrido = "".join(partes)
    chunks, inicio = [], 0
    while inicio < len(corrido):
        fin = min(inicio + tamano, len(corrido))
        ids = [fid for fid, a, b in rangos if a < fin and b > inicio]
        chunks.append(Chunk("tamano_fijo", corrido[inicio:fin].strip(), ids))
        if fin == len(corrido):
            break
        inicio = fin - solapamiento
    return chunks


def generar(estrategia: str, texto: str | None = None) -> list[Chunk]:
    texto = texto if texto is not None else FAQ_PATH.read_text(encoding="utf-8")
    return {"por_pregunta": por_pregunta, "tamano_fijo": tamano_fijo}[estrategia](texto)


ESTRATEGIAS = ("por_pregunta", "tamano_fijo")
