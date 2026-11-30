"""Cliente mínimo de la API de ingesta de Langfuse (sin dependencias extra)."""
import os
import uuid
from datetime import datetime, timezone

import requests


class Langfuse:
    def __init__(self, host: str, publica: str, secreta: str):
        self.host, self.auth, self.lote = host.rstrip("/"), (publica, secreta), []

    @classmethod
    def desde_entorno(cls):
        pk, sk = os.environ.get("LANGFUSE_PUBLIC_KEY"), os.environ.get("LANGFUSE_SECRET_KEY")
        return cls(os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com"), pk, sk) if pk and sk else None

    def _evento(self, tipo: str, cuerpo: dict):
        self.lote.append({"id": str(uuid.uuid4()), "type": tipo,
                          "timestamp": datetime.now(timezone.utc).isoformat(), "body": cuerpo})

    def registrar_caso(self, corrida: str, fila: dict):
        traza = str(uuid.uuid4())
        self._evento("trace-create", {
            "id": traza, "name": "eval-calidad", "sessionId": f"eval {corrida}",
            "input": fila["pregunta"], "output": fila["respuesta"],
            "tags": ["eval", fila["categoria"]],
            "metadata": {"caso": fila["id"], "esperada": fila["respuesta_esperada"],
                         "latencia_s": fila["latencia_s"], "error": fila["error"]},
        })
        self._evento("score-create", {"id": str(uuid.uuid4()), "traceId": traza, "name": "aprueba",
                                      "value": 1 if fila.get("aprueba") else 0, "comment": fila.get("motivo")})
        if fila["latencia_s"]:
            self._evento("score-create", {"id": str(uuid.uuid4()), "traceId": traza, "name": "latencia_s",
                                          "value": fila["latencia_s"]})

    def enviar(self):
        for i in range(0, len(self.lote), 50):
            r = requests.post(f"{self.host}/api/public/ingestion", json={"batch": self.lote[i:i + 50]},
                              auth=self.auth, timeout=30)
            r.raise_for_status()
        self.lote = []
