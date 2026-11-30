"""MCP server del consultorio: expone los turnos y las preguntas frecuentes como herramientas.

Cualquier cliente MCP (Claude Desktop, Cursor, n8n, etc.) puede usarlo para sacar, ver,
cambiar y cancelar turnos o consultar las FAQ, con las mismas reglas que el bot de WhatsApp:
las reglas de negocio viven en Supabase, así que el server no puede saltearlas.

Uso:
    python -m mcp_server.servidor                 # stdio (para clientes locales)
    python -m mcp_server.servidor --http 8000     # streamable HTTP en /mcp
Variables: SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY y GEMINI_API_KEY (solo para buscar_faq).
"""
import argparse
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from rag.agente import DIAS_ATENCION, RAIZ, SISTEMA, ejecutar

Especialidad = Literal["clinica_medica", "pediatria", "cardiologia", "dermatologia", "nutricion"]

mcp = MCPServer(
    name="consultorio",
    title="Centro Médico Demo",
    instructions="Turnos y preguntas frecuentes de un consultorio médico. Antes de reservar, usá "
                 "ver_disponibilidad y confirmá los datos con el paciente. No des consejos médicos.",
)

LECTURA = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


@mcp.tool(annotations=LECTURA)
def buscar_faq(consulta: str) -> list[str]:
    """Busca en las preguntas frecuentes (horarios, obras sociales, precios, estudios, trámites).
    Devuelve los 3 fragmentos más parecidos."""
    return ejecutar("buscar_faq", {"consulta": consulta})


@mcp.tool(annotations=LECTURA)
def ver_disponibilidad(especialidad: Especialidad, fecha: str) -> list | dict:
    """Turnos libres de una especialidad en una fecha (YYYY-MM-DD), hasta 30 días adelante.
    Si no hay, explica por qué (día sin atención, fuera de rango o agenda llena)."""
    return ejecutar("ver_disponibilidad", {"especialidad": especialidad, "fecha": fecha})


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
def reservar_turno(especialidad: Especialidad, inicio: str, nombre: str, dni: str, cobertura: str) -> dict:
    """Reserva un turno. `inicio` tiene que ser un valor exacto de ver_disponibilidad.
    `cobertura` es la obra social o 'particular'. La base rechaza horarios ocupados,
    fuera de agenda o un segundo turno activo con el mismo profesional."""
    return ejecutar("reservar_turno", {"especialidad": especialidad, "inicio": inicio, "nombre": nombre,
                                       "dni": dni, "cobertura": cobertura})


@mcp.tool(annotations=LECTURA)
def mis_turnos(dni: str) -> list | str:
    """Turnos activos de un paciente, con su número de turno."""
    return ejecutar("mis_turnos", {"dni": dni})


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False,
                                      openWorldHint=False))
def cambiar_turno(dni: str, turno_id: int, nuevo_inicio: str) -> dict:
    """Pasa un turno activo a otro horario libre de la misma especialidad.
    Si el horario nuevo no se puede reservar, el turno original queda como estaba."""
    return ejecutar("cambiar_turno", {"dni": dni, "turno_id": turno_id, "nuevo_inicio": nuevo_inicio})


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True,
                                      openWorldHint=False))
def cancelar_turno(dni: str, turno_id: int) -> dict:
    """Cancela un turno activo del paciente (usar el turno_id de mis_turnos)."""
    return ejecutar("cancelar_turno", {"dni": dni, "turno_id": turno_id})


@mcp.resource("consultorio://faq", mime_type="text/markdown")
def faq() -> str:
    """Las 40 preguntas frecuentes completas del consultorio."""
    return (RAIZ / "data" / "faq.md").read_text(encoding="utf-8")


@mcp.resource("consultorio://especialidades", mime_type="application/json")
def especialidades() -> dict:
    """Días de atención de cada especialidad."""
    return DIAS_ATENCION


@mcp.prompt()
def asistente_consultorio() -> str:
    """Instrucciones del bot de WhatsApp, para usar el mismo comportamiento desde otro cliente."""
    return SISTEMA


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--http", type=int, metavar="PUERTO", help="servir por streamable HTTP en vez de stdio")
    args = p.parse_args()
    if args.http:
        mcp.run("streamable-http", port=args.http)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
