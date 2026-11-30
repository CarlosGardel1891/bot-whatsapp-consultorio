"""Prueba de punta a punta del MCP server: lo levanta por stdio como lo haría un cliente,
lista herramientas y recursos, y hace reservar → mis_turnos → cambiar → cancelar contra Supabase.

Uso: python -m evals.mcp_prueba
"""
import asyncio
import json
import os
import random
import sys
from datetime import datetime, timedelta

from mcp import ClientSession, StdioServerParameters, stdio_client

from rag.agente import ZONA


def proximo(dia_iso: int) -> str:
    d = datetime.now(ZONA).date() + timedelta(days=1)
    while d.isoweekday() != dia_iso:
        d += timedelta(days=1)
    return d.isoformat()


def datos(res):
    if res.structured_content is not None:
        r = res.structured_content
        return r.get("result", r) if isinstance(r, dict) and set(r) == {"result"} else r
    return json.loads(res.content[0].text)


async def main() -> int:
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.servidor"], env=dict(os.environ))
    checks = []

    def check(nombre, ok, detalle=""):
        checks.append(ok)
        print("OK   " if ok else "FALLA", nombre, detalle)

    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        tools = {t.name: t for t in (await s.list_tools()).tools}
        check("6 herramientas", set(tools) == {"buscar_faq", "ver_disponibilidad", "reservar_turno", "mis_turnos",
                                               "cambiar_turno", "cancelar_turno"}, sorted(tools))
        check("anotaciones", tools["cancelar_turno"].annotations.destructive_hint
              and tools["ver_disponibilidad"].annotations.read_only_hint)
        recursos = [str(x.uri) for x in (await s.list_resources()).resources]
        check("recursos", "consultorio://faq" in recursos, recursos)
        faq = (await s.read_resource("consultorio://faq")).contents[0].text
        check("recurso faq", "F40" in faq)

        res = datos(await s.call_tool("buscar_faq", {"consulta": "aceptan osde?"}))
        check("buscar_faq", any("OSDE" in f for f in res), res[0][:60] if res else res)

        domingo = proximo(7)
        res = datos(await s.call_tool("ver_disponibilidad", {"especialidad": "pediatria", "fecha": domingo}))
        check("día sin atención", isinstance(res, dict) and "martes" in res.get("error", ""), res)

        dia = proximo(4)
        libres = datos(await s.call_tool("ver_disponibilidad", {"especialidad": "cardiologia", "fecha": dia}))
        check("disponibilidad", isinstance(libres, list) and len(libres) >= 2, f"{len(libres)} libres el {dia}")

        dni = str(random.randint(40_000_000, 49_000_000))
        res = datos(await s.call_tool("reservar_turno", {"especialidad": "cardiologia", "inicio": libres[0]["inicio"],
                                                         "nombre": "Prueba MCP", "dni": dni, "cobertura": "particular"}))
        check("reservar", res.get("ok") is True, res)
        turnos = datos(await s.call_tool("mis_turnos", {"dni": dni}))
        check("mis_turnos", isinstance(turnos, list) and len(turnos) == 1)
        tid = turnos[0]["turno_id"]

        res = datos(await s.call_tool("reservar_turno", {"especialidad": "cardiologia", "inicio": libres[1]["inicio"],
                                                         "nombre": "Prueba MCP", "dni": dni, "cobertura": "particular"}))
        check("no deja dos turnos con el mismo profesional", res.get("ok") is False, res.get("error"))

        res = datos(await s.call_tool("cambiar_turno", {"dni": dni, "turno_id": tid, "nuevo_inicio": libres[1]["inicio"]}))
        check("cambiar", res.get("ok") is True, res)
        turnos = datos(await s.call_tool("mis_turnos", {"dni": dni}))
        for t in turnos if isinstance(turnos, list) else []:
            datos(await s.call_tool("cancelar_turno", {"dni": dni, "turno_id": t["turno_id"]}))
        check("cancelar", datos(await s.call_tool("mis_turnos", {"dni": dni})) == "No tiene turnos activos.")

    print(f"\n{sum(checks)}/{len(checks)} chequeos OK")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
