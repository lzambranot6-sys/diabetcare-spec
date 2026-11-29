"""
Puntos de entrada ETL invocados desde los DAGs de Airflow.
Reutiliza datos/etl/ (extracción, transformación y carga) y datos/bd/.

Seguridad (Fase 3): la primera tarea de cada DAG es task_verificar_entorno.
  - DIABETCARE_ENTORNO=ensayo: exige base PostgreSQL de ensayo en SOLO
    LECTURA y un ClickHouse con la marca ensayo_meta.marca = 'ensayo'.
  - Cualquier otro valor (real): exige DIABETCARE_AIRFLOW_REAL_AUTORIZADO=1;
    sin esa autorización expresa el DAG falla al inicio, sin tocar datos.
"""

from __future__ import annotations

import logging
import os
import sys

logger = logging.getLogger(__name__)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ETL_DIR = os.path.join(PROJECT_ROOT, "datos", "etl")


def _bootstrap_paths() -> None:
    os.chdir(PROJECT_ROOT)
    for path in (PROJECT_ROOT, ETL_DIR):
        if path not in sys.path:
            sys.path.insert(0, path)
    import _rutas  # noqa: F401  (web, nucleo, datos/etl, datos/bd)


def _ensure_database() -> None:
    from ch_config import get_ch_client

    get_ch_client().command("CREATE DATABASE IF NOT EXISTS diabetcare")


VARIABLE_RECONSTRUCCION = "DIABETCARE_PERMITIR_RECONSTRUCCION_CH"
TABLAS_DIMENSIONES = (
    "dim_genero", "dim_ubicacion", "dim_fumado", "dim_rango_edad", "dim_raza",
    "dim_anio", "dim_nivel_glucosa", "dim_nivel_bmi", "dim_nivel_hba1c",
    "dim_clinica", "dim_medico", "dim_tipo_diabetes",
)


def exigir_autorizacion_reconstruccion(tablas, client=None) -> None:
    """Guardián (Fase 2): el bootstrap hace DROP TABLE + recarga.

    Si alguna de `tablas` ya existe en ClickHouse con filas, se detiene salvo
    que DIABETCARE_PERMITIR_RECONSTRUCCION_CH=1. Así un bootstrap lanzado
    por error no borra los registros de pacientes creados desde la app ni
    los maestros sincronizados. En un entorno vacío no bloquea nada.
    """
    if os.getenv(VARIABLE_RECONSTRUCCION) == "1":
        logger.warning("%s=1: se permite reconstruir %s", VARIABLE_RECONSTRUCCION, list(tablas))
        return
    if client is None:
        from ch_config import get_ch_client
        client = get_ch_client()
    nombres = ",".join(f"'{t}'" for t in tablas)
    con_datos = client.query(
        "SELECT name, total_rows FROM system.tables "
        f"WHERE database = 'diabetcare' AND name IN ({nombres}) AND total_rows > 0"
    ).result_rows
    if con_datos:
        detalle = ", ".join(f"{n} ({int(r or 0):,} filas)" for n, r in con_datos)
        raise RuntimeError(
            f"Bootstrap detenido: estas tablas ya tienen datos y se borrarían: {detalle}. "
            f"Haz un respaldo y, si de verdad quieres reconstruirlas, define "
            f"{VARIABLE_RECONSTRUCCION}=1 para esta ejecución."
        )


def task_extract_pocketbase() -> None:
    """E: PocketBase → dataset/diabetes.parquet (se omite si no hay credenciales)."""
    _bootstrap_paths()
    from pocketbase_extract import DEFAULT_PARQUET, extraer_a_parquet, pocketbase_configurado

    if not pocketbase_configurado():
        if not os.path.exists(DEFAULT_PARQUET):
            raise RuntimeError(
                "No hay credenciales de PocketBase (POCKETBASE_EMAIL/POCKETBASE_PASSWORD) "
                f"ni un parquet previo en {DEFAULT_PARQUET}"
            )
        logger.warning("PocketBase no configurado; se reutiliza el parquet existente")
        return
    n = extraer_a_parquet()
    logger.info("Extraídos %s registros desde PocketBase", f"{n:,}")


def task_sync_operativo_ch() -> dict:
    """PG → dim_clinica / dim_medico en ClickHouse."""
    _bootstrap_paths()
    _ensure_database()
    # Incremental: antes llamaba a init_operativo.sincronizar_clickhouse(),
    # que hacía DROP TABLE + CREATE de dim_clinica y dim_medico.
    import psycopg2
    import sync_dimensiones as sd
    from ch_config import get_ch_client
    from config import DB_CONFIG

    with psycopg2.connect(**DB_CONFIG) as conn:
        filas, problemas = sd.transformar(sd.extraer(conn))
    for p_ in problemas:
        logger.warning(p_)
    return sd.cargar(get_ch_client(), filas)


def task_transform_dimensions() -> None:
    """Reconstruye dimensiones analíticas desde dataset/diabetes.parquet."""
    _bootstrap_paths()
    _ensure_database()
    exigir_autorizacion_reconstruccion(TABLAS_DIMENSIONES)
    from clickhouse_setup import crear_dimensiones

    crear_dimensiones()
    logger.info("Dimensiones analíticas actualizadas")


def task_load_clickhouse() -> None:
    """Recrea diabetes_clinical y carga el parquet base + usuarios demo CH."""
    _bootstrap_paths()
    from clickhouse_auth_setup import crear_usuarios
    from clickhouse_setup import cargar_datos_originales, recrear_tabla_principal
    from ch_config import get_ch_client

    exigir_autorizacion_reconstruccion(("diabetes_clinical",))
    recrear_tabla_principal()
    cargar_datos_originales()
    crear_usuarios(get_ch_client())
    logger.info("Carga inicial en ClickHouse completada")


def task_extract_clinical(cantidad: int = 0) -> None:
    """Genera registros sintéticos adicionales (0 = omitir)."""
    cantidad = int(cantidad or 0)
    if cantidad <= 0:
        logger.info("generar_sinteticos omitido (cantidad=0)")
        return

    _bootstrap_paths()
    from generar_registros import generar_registros

    generar_registros(cantidad)
    logger.info("Generados %s registros sintéticos", f"{cantidad:,}")


def task_quality_checks() -> dict:
    """Valida conteos mínimos y rangos clínicos en diabetes_clinical."""
    _bootstrap_paths()
    from ch_config import get_ch_client

    client = get_ch_client()
    total = client.query("SELECT COUNT(*) FROM diabetcare.diabetes_clinical").result_rows[0][0]
    if not total:
        raise ValueError("diabetes_clinical está vacía")

    sin_nombre = client.query(
        "SELECT COUNT(*) FROM diabetcare.diabetes_clinical WHERE nombre = ''"
    ).result_rows[0][0]
    if sin_nombre:
        raise ValueError(f"Hay {sin_nombre:,} filas sin nombre en diabetes_clinical")

    # Límites fisiológicos (no "normales"): el dataset original tiene IMC reales
    # de hasta ~96, así que un tope de 80 hacía fallar el DAG cada noche.
    cond_fuera = """
        age < 0 OR age > 120
        OR bmi < 10 OR bmi > 110
        OR hba1c_level < 3 OR hba1c_level > 20
        OR blood_glucose_level < 20 OR blood_glucose_level > 1000
    """
    fuera_rango = client.query(
        f"SELECT COUNT(*) FROM diabetcare.diabetes_clinical WHERE {cond_fuera}"
    ).result_rows[0][0]
    max_pct = float(os.getenv("QC_MAX_FUERA_RANGO_PCT", "0.01"))
    pct = 100.0 * fuera_rango / total
    if fuera_rango:
        ejemplos = client.query(
            f"SELECT id_paciente FROM diabetcare.diabetes_clinical WHERE {cond_fuera} LIMIT 20"
        ).result_rows
        ids = [r[0] for r in ejemplos]
        if pct > max_pct:
            raise ValueError(
                f"{fuera_rango:,} de {total:,} registros fuera de rango ({pct:.4f}% > {max_pct}%). Ej.: {ids}"
            )
        logger.warning(
            "%s de %s registros fuera de rango (tolerado <= %s%%). id_paciente: %s",
            f"{fuera_rango:,}", f"{total:,}", max_pct, ids,
        )

    dims = ["dim_genero", "dim_ubicacion", "dim_clinica", "dim_medico"]
    for dim in dims:
        count = client.query(f"SELECT COUNT(*) FROM diabetcare.{dim}").result_rows[0][0]
        if not count:
            raise ValueError(f"{dim} está vacía")

    # Integridad referencial: hechos que apuntan a clínicas/médicos inexistentes
    # en las dimensiones sincronizadas desde PostgreSQL. Se reporta (no aborta)
    # porque los datos base se generaron con ids aleatorios.
    huerfanos_clinica = client.query(
        "SELECT COUNT(*) FROM diabetcare.diabetes_clinical "
        "WHERE id_clinica NOT IN (SELECT id_clinica FROM diabetcare.dim_clinica)"
    ).result_rows[0][0]
    huerfanos_medico = client.query(
        "SELECT COUNT(*) FROM diabetcare.diabetes_clinical "
        "WHERE id_medico NOT IN (SELECT id_medico FROM diabetcare.dim_medico)"
    ).result_rows[0][0]
    if huerfanos_clinica or huerfanos_medico:
        logger.warning(
            "Integridad: %s filas sin clínica válida, %s sin médico válido",
            f"{huerfanos_clinica:,}", f"{huerfanos_medico:,}",
        )

    resumen = {
        "total_clinical": int(total),
        "sin_nombre": int(sin_nombre),
        "fuera_rango": int(fuera_rango),
        "huerfanos_clinica": int(huerfanos_clinica),
        "huerfanos_medico": int(huerfanos_medico),
    }
    logger.info("Quality checks OK: %s", resumen)
    return resumen


def task_extract_clinical_from_conf(**context) -> None:
    """Lee registros_sinteticos de params o dag_run.conf."""
    cantidad = context.get("params", {}).get("registros_sinteticos", 0)
    dag_run = context.get("dag_run")
    if dag_run and dag_run.conf:
        cantidad = dag_run.conf.get("registros_sinteticos", cantidad)
    task_extract_clinical(cantidad=int(cantidad or 0))


def task_notify(**context) -> None:
    """Resumen al final del DAG (alertas reales vía email/on_failure_callback)."""
    ti = context.get("ti")
    if ti:
        qc = ti.xcom_pull(task_ids="quality_checks")
        logger.info("Pipeline DiabetCare OK — quality_checks=%s", qc)
    else:
        logger.info("Pipeline DiabetCare OK")



# ═══════════════════════════════════════════════════════════════════════
# Fase 3 · pasos visibles del DAG diario y verificación del entorno
# ═══════════════════════════════════════════════════════════════════════
MARCAS_ENSAYO = ("ensayo", "pruebas")


def _entorno() -> str:
    return (os.getenv("DIABETCARE_ENTORNO") or "real").strip().lower()


def task_verificar_entorno(**context) -> dict:
    """Comprueba a qué servicios se conecta REALMENTE el DAG antes de hacer nada.

    No confía en nombres: consulta servidor, base, usuario, modo de solo
    lectura y una marca guardada dentro del ClickHouse de ensayo."""
    from airflow.exceptions import AirflowFailException

    _bootstrap_paths()
    import psycopg2
    from ch_config import get_ch_client
    from config import DB_CONFIG

    entorno = _entorno()
    info = {"entorno": entorno}
    with psycopg2.connect(**DB_CONFIG) as conn, conn.cursor() as cur:
        cur.execute("SELECT current_database(), current_user, inet_server_addr()::text, inet_server_port(), "
                    "current_setting('transaction_read_only'), "
                    "(SELECT rolsuper FROM pg_roles WHERE rolname = current_user)")
        db, usuario, host, puerto, solo_lectura, superusuario = cur.fetchone()
        conn.rollback()
    info.update(pg_base=db, pg_usuario=usuario, pg_servidor=f"{host}:{puerto}",
                pg_solo_lectura=solo_lectura, pg_superusuario=bool(superusuario))
    ch = get_ch_client()
    info["ch_usuario"] = ch.query("SELECT currentUser()").result_rows[0][0]
    tiene_marca = ch.query("SELECT count() FROM system.tables WHERE database = 'ensayo_meta' "
                           "AND name = 'marca'").result_rows[0][0]
    info["ch_marca"] = (ch.query("SELECT any(entorno) FROM ensayo_meta.marca").result_rows[0][0]
                        if tiene_marca else None)
    info["ch_destino"] = f"{os.getenv('CLICKHOUSE_HOST')}:{os.getenv('CLICKHOUSE_PORT')}"
    logger.info("Entorno efectivo: %s", info)

    if entorno == "ensayo":
        real = (os.getenv("DIABETCARE_DB_REAL") or "").strip()
        problemas = []
        if not any(m in db for m in MARCAS_ENSAYO) or (real and db == real):
            problemas.append(f"la base PostgreSQL «{db}» no es de ensayo")
        if solo_lectura != "on":
            problemas.append("la conexión a PostgreSQL no es de solo lectura")
        if info["ch_marca"] != "ensayo":
            problemas.append("el ClickHouse conectado no tiene la marca de ensayo (¿es el real?)")
        if problemas:
            raise AirflowFailException("Entorno NO seguro, no se ejecuta nada: " + "; ".join(problemas))
    elif os.getenv("DIABETCARE_AIRFLOW_REAL_AUTORIZADO") != "1":
        raise AirflowFailException(
            "Ejecución contra servicios REALES sin autorización expresa "
            "(DIABETCARE_AIRFLOW_REAL_AUTORIZADO=1). No se tocó ningún dato.")
    return info


def task_extraer_operativo(**context) -> dict:
    """Extracción: clínicas y médicos desde PostgreSQL (solo lectura)."""
    _bootstrap_paths()
    import psycopg2
    import sync_dimensiones as sd
    from config import DB_CONFIG

    with psycopg2.connect(**DB_CONFIG) as conn:
        datos = sd.extraer(conn)
        conn.rollback()
    logger.info("Extraídas: %s clínicas, %s médicos", len(datos["dim_clinica"]), len(datos["dim_medico"]))
    return datos


def task_transformar_operativo(**context) -> dict:
    """Transformación: normaliza y valida las filas extraídas.

    Parámetro de ensayo `simular_fallo` (solo DIABETCARE_ENTORNO=ensayo): el
    primer intento falla a propósito para observar el reintento en la UI."""
    _bootstrap_paths()
    import sync_dimensiones as sd

    ti = context["ti"]
    params = dict(context.get("params") or {})
    if context.get("dag_run") and context["dag_run"].conf:
        params.update(context["dag_run"].conf)
    if _entorno() == "ensayo" and params.get("simular_fallo") and ti.try_number == 1:
        raise RuntimeError("Fallo simulado (simular_fallo=true): se reintentará automáticamente.")
    filas, problemas = sd.transformar(ti.xcom_pull(task_ids="extraer_operativo"))
    for p_ in problemas:
        logger.warning(p_)
    return {"filas": filas, "problemas": problemas}


def task_cargar_dimensiones(**context) -> dict:
    """Carga incremental en ClickHouse (sin DROP ni vaciados)."""
    _bootstrap_paths()
    import sync_dimensiones as sd
    from ch_config import get_ch_client

    datos = context["ti"].xcom_pull(task_ids="transformar_operativo")
    return sd.cargar(get_ch_client(), datos["filas"])


def task_controles_calidad(**context) -> dict:
    """Controles de calidad: los de siempre + paridad PG↔CH y coherencia.

    Bloquean (fallan): tabla vacía, filas sin nombre, valores imposibles por
    encima del umbral, dimensiones vacías, maestros que no llegaron a
    ClickHouse, filas distintas o ids duplicados en las dimensiones.
    Solo avisan: datos históricos incoherentes ya conocidos (año e id_anio,
    rango de edad), para no bloquear cada ejecución por datos antiguos."""
    _bootstrap_paths()
    import psycopg2
    import sync_dimensiones as sd
    from ch_config import get_ch_client
    from config import DB_CONFIG

    resumen = task_quality_checks()
    ch = get_ch_client()
    with psycopg2.connect(**DB_CONFIG) as conn:
        par = sd.paridad(conn, ch)
        conn.rollback()
    resumen["paridad"] = par
    errores = [f"{t}: {k}={v}" for t, d in par.items() for k, v in d.items() if v]
    resumen["avisos"] = {
        "anio_incoherente": int(ch.query(
            "SELECT count() FROM diabetcare.diabetes_clinical dc JOIN diabetcare.dim_anio a "
            "ON dc.id_anio = a.id_anio WHERE a.anio != dc.year").result_rows[0][0]),
        "rango_edad_incoherente": int(ch.query(
            "SELECT count() FROM diabetcare.diabetes_clinical WHERE id_rango_edad != "
            "multiIf(age <= 17, 1, age <= 35, 2, age <= 59, 3, 4)").result_rows[0][0]),
    }
    if any(resumen["avisos"].values()):
        logger.warning("Avisos de datos históricos (no bloquean): %s", resumen["avisos"])
    if errores:
        raise ValueError("Controles de calidad no superados: " + "; ".join(errores))
    logger.info("Controles de calidad superados: %s", resumen)
    return resumen


def task_resumen(**context) -> dict:
    """Resumen final: qué se extrajo, cargó y validó."""
    ti = context["ti"]
    out = {
        "entorno": ti.xcom_pull(task_ids="verificar_entorno"),
        "carga": ti.xcom_pull(task_ids="cargar_dimensiones"),
        "calidad": ti.xcom_pull(task_ids="controles_calidad"),
    }
    logger.info("Resumen de la ejecución: %s", out)
    return out
