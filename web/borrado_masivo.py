"""Borrado masivo PROTEGIDO de registros de diabetes_clinical (ClickHouse).

Problema que corrige (Fase 2): /pacientes/eliminar-masivo borraba
`id_paciente >= MAX - cantidad + 1` sin más comprobaciones. Con el valor por
defecto (100 000) podía vaciar el dataset público original y también borraba
filas enlazadas a expedientes de PostgreSQL sin sincronizar nada.

Reglas actuales (no dependen solo del rango de IDs):
  1. PROCEDENCIA: antes de nada se verifica, con la huella
     dataset/huella_dataset_original.json, que las filas 1..N de ClickHouse
     siguen siendo el dataset original (N = filas del parquet). Si la huella
     falta, no coincide o hay pocas filas de muestra presentes, se BLOQUEA.
  2. El dataset original (1..N) nunca es candidato.
  3. IDENTIDAD: se excluyen siempre los IDs enlazados desde PostgreSQL
     (pacientes.id_registro_tamizaje y bridge_tamizaje_ch.id_paciente_ch).
     Si PostgreSQL no responde, se BLOQUEA (no se puede saber qué proteger).
  4. Límite por operación y confirmación explícita con el número exacto.
  5. El plan se recalcula al confirmar; si cambió, no se ejecuta.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

TABLA = "diabetcare.diabetes_clinical"
HUELLA = Path(__file__).resolve().parents[1] / "dataset" / "huella_dataset_original.json"
LIMITE_POR_OPERACION = 1_000_000
MIN_PRESENTES_MUESTRA = 0.5  # fracción mínima de filas de muestra que deben existir


class BorradoBloqueado(Exception):
    """El borrado no es seguro; el mensaje explica el motivo al usuario."""


@dataclass
class PlanBorrado:
    cantidad_pedida: int
    max_id: int
    limite_original: int
    desde: int
    hasta: int
    filas_en_rango: int
    protegidos: list[int] = field(default_factory=list)
    candidatos: int = 0
    recortado_por_original: bool = False

    @property
    def confirmacion_esperada(self) -> str:
        return f"ELIMINAR {self.candidatos}"

    def firma(self) -> str:
        """Identifica el plan para detectar cambios entre vista previa y confirmación."""
        return f"{self.desde}-{self.hasta}-{self.candidatos}-{len(self.protegidos)}-{self.max_id}"

    def como_dict(self) -> dict:
        d = asdict(self)
        d["protegidos"] = len(self.protegidos)
        return d


# ------------------------------------------------------------------ huella
def cargar_huella(ruta: Path = HUELLA) -> dict:
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
        assert int(datos["filas"]) > 0 and datos["muestra"]
        return datos
    except Exception as e:
        raise BorradoBloqueado(
            "No se puede verificar la procedencia del dataset original "
            f"(huella no disponible: {type(e).__name__}). Borrado bloqueado."
        ) from None


def _iguales(a, b) -> bool:
    try:
        return math.isclose(float(a), float(b), rel_tol=0, abs_tol=1e-6)
    except (TypeError, ValueError):
        return False


def verificar_dataset_original(ch, huella: dict) -> int:
    """Comprueba que las filas de muestra de ClickHouse coinciden con el
    dataset original. Devuelve N (filas del dataset original) o lanza
    BorradoBloqueado."""
    columnas = huella["columnas"]
    muestra = {int(k): v for k, v in huella["muestra"].items()}
    ids = ",".join(str(i) for i in sorted(muestra))
    filas = ch.query(
        f"SELECT id_paciente, {', '.join(columnas)} FROM {TABLA} "
        f"WHERE id_paciente IN ({ids})"
    ).result_rows
    vistos = {}
    for fila in filas:
        vistos.setdefault(int(fila[0]), []).append(list(fila[1:]))
    distintos = [
        i for i, valores in vistos.items()
        if i in muestra and not any(
            all(_iguales(a, b) for a, b in zip(v, muestra[i])) for v in valores
        )
    ]
    duplicados = [i for i, v in vistos.items() if len(v) > 1]
    presentes = len(vistos)
    if distintos:
        raise BorradoBloqueado(
            f"{len(distintos)} filas de muestra del dataset original no coinciden con "
            "la huella: no se puede garantizar qué registros son originales. Borrado bloqueado."
        )
    if duplicados:
        raise BorradoBloqueado(
            f"Hay IDs duplicados en ClickHouse dentro del dataset original "
            f"({len(duplicados)} en la muestra). Borrado bloqueado."
        )
    if presentes < MIN_PRESENTES_MUESTRA * len(muestra):
        raise BorradoBloqueado(
            f"Solo {presentes} de {len(muestra)} filas de muestra del dataset original "
            "existen en ClickHouse: procedencia no verificable. Borrado bloqueado."
        )
    return int(huella["filas"])


# ------------------------------------------------------------- protegidos
def ids_protegidos_pg(conn, desde: int, hasta: int) -> list[int]:
    """IDs de ClickHouse en [desde, hasta] enlazados desde PostgreSQL."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT id_registro_tamizaje FROM pacientes "
            "WHERE id_registro_tamizaje BETWEEN %s AND %s",
            (desde, hasta),
        )
        ids = {int(r[0]) for r in cur.fetchall() if r[0] is not None}
        cur.execute("SELECT to_regclass('public.bridge_tamizaje_ch') IS NOT NULL")
        if cur.fetchone()[0]:
            cur.execute(
                "SELECT DISTINCT id_paciente_ch FROM bridge_tamizaje_ch "
                "WHERE id_paciente_ch BETWEEN %s AND %s",
                (desde, hasta),
            )
            ids |= {int(r[0]) for r in cur.fetchall() if r[0] is not None}
    return sorted(ids)


# ------------------------------------------------------------------- plan
def validar_cantidad(valor) -> int:
    try:
        n = int(str(valor).strip())
    except (TypeError, ValueError):
        raise BorradoBloqueado("La cantidad debe ser un número entero.") from None
    if n <= 0:
        raise BorradoBloqueado("La cantidad debe ser mayor que cero.")
    if n > LIMITE_POR_OPERACION:
        raise BorradoBloqueado(
            f"Máximo {LIMITE_POR_OPERACION:,} registros por operación.")
    return n


def _condicion(plan: PlanBorrado) -> str:
    cond = f"id_paciente BETWEEN {int(plan.desde)} AND {int(plan.hasta)}"
    if plan.protegidos:
        cond += f" AND id_paciente NOT IN ({','.join(str(int(i)) for i in plan.protegidos)})"
    return cond


def planificar(ch, conn, cantidad, huella: dict | None = None) -> PlanBorrado:
    """Calcula qué se borraría, sin borrar nada."""
    n = validar_cantidad(cantidad)
    huella = huella if huella is not None else cargar_huella()
    limite = verificar_dataset_original(ch, huella)
    max_id = ch.query(f"SELECT max(id_paciente) FROM {TABLA}").result_rows[0][0] or 0
    max_id = int(max_id)
    if max_id <= limite:
        raise BorradoBloqueado(
            "Solo existe el dataset original: no hay registros generados que eliminar.")
    desde_pedido = max_id - n + 1
    desde = max(limite + 1, desde_pedido)
    try:
        protegidos = ids_protegidos_pg(conn, desde, max_id)
    except Exception as e:
        raise BorradoBloqueado(
            "No se pudo consultar PostgreSQL para proteger los expedientes enlazados "
            f"({type(e).__name__}). Borrado bloqueado.") from None
    plan = PlanBorrado(
        cantidad_pedida=n, max_id=max_id, limite_original=limite,
        desde=desde, hasta=max_id, filas_en_rango=0, protegidos=protegidos,
        recortado_por_original=desde_pedido <= limite,
    )
    plan.filas_en_rango = int(ch.query(
        f"SELECT count() FROM {TABLA} WHERE id_paciente BETWEEN {desde} AND {max_id}"
    ).result_rows[0][0])
    plan.candidatos = int(ch.query(
        f"SELECT count() FROM {TABLA} WHERE {_condicion(plan)}").result_rows[0][0])
    if plan.candidatos == 0:
        raise BorradoBloqueado("No hay registros eliminables en ese rango.")
    return plan


def ejecutar(ch, conn, cantidad, confirmacion: str, firma: str,
             huella: dict | None = None) -> PlanBorrado:
    """Recalcula el plan y, si coincide con lo confirmado, ejecuta el borrado
    (mutación síncrona) y verifica el resultado."""
    plan = planificar(ch, conn, cantidad, huella)
    if plan.firma() != (firma or ""):
        raise BorradoBloqueado(
            "Los datos cambiaron desde la vista previa. Revisa el nuevo resumen y confirma de nuevo.")
    if (confirmacion or "").strip() != plan.confirmacion_esperada:
        raise BorradoBloqueado(
            f"Confirmación incorrecta: escribe exactamente «{plan.confirmacion_esperada}».")
    ch.command(f"ALTER TABLE {TABLA} DELETE WHERE {_condicion(plan)}",
               settings={"mutations_sync": 2})
    quedan = int(ch.query(
        f"SELECT count() FROM {TABLA} WHERE {_condicion(plan)}").result_rows[0][0])
    if quedan:
        raise BorradoBloqueado(
            f"La mutación terminó pero aún quedan {quedan} filas; revisa system.mutations.")
    return plan
