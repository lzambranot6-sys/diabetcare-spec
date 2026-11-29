"""Helpers: sync de clínicas/médicos PostgreSQL → ClickHouse."""

from auth import esc_ch


def sync_clinica_insert(ch, id_clinica, nombre, ciudad):
    ch.insert(
        "diabetcare.dim_clinica",
        [[id_clinica, nombre, ciudad]],
        column_names=["id_clinica", "nombre", "ciudad"],
    )


def sync_clinica_update(ch, id_clinica, nombre, ciudad):
    ch.command(
        f"ALTER TABLE diabetcare.dim_clinica UPDATE "
        f"nombre = '{esc_ch(nombre)}', ciudad = '{esc_ch(ciudad)}' "
        f"WHERE id_clinica = {int(id_clinica)}"
    )


def sync_clinica_delete(ch, id_clinica):
    ch.command(
        f"ALTER TABLE diabetcare.dim_clinica DELETE WHERE id_clinica = {int(id_clinica)}"
    )


def sync_medico_insert(ch, id_medico, nombre, especialidad, id_clinica):
    ch.insert(
        "diabetcare.dim_medico",
        [[id_medico, nombre, especialidad, id_clinica]],
        column_names=["id_medico", "nombre", "especialidad", "id_clinica"],
    )


def sync_medico_update(ch, id_medico, nombre, especialidad, id_clinica):
    ch.command(
        f"ALTER TABLE diabetcare.dim_medico UPDATE "
        f"nombre = '{esc_ch(nombre)}', especialidad = '{esc_ch(especialidad)}', "
        f"id_clinica = {int(id_clinica)} "
        f"WHERE id_medico = {int(id_medico)}"
    )


def sync_medico_delete(ch, id_medico):
    ch.command(
        f"ALTER TABLE diabetcare.dim_medico DELETE WHERE id_medico = {int(id_medico)}"
    )


def count_pacientes_clinica(ch, id_clinica):
    return ch.query(
        f"SELECT COUNT(*) FROM diabetcare.diabetes_clinical "
        f"WHERE id_clinica = {int(id_clinica)}"
    ).result_rows[0][0]


def count_pacientes_medico(ch, id_medico):
    return ch.query(
        f"SELECT COUNT(*) FROM diabetcare.diabetes_clinical "
        f"WHERE id_medico = {int(id_medico)}"
    ).result_rows[0][0]


def count_pacientes_por_clinica(ch):
    rows = ch.query(
        "SELECT id_clinica, COUNT(*) FROM diabetcare.diabetes_clinical "
        "GROUP BY id_clinica"
    ).result_rows
    return {r[0]: r[1] for r in rows}


def count_pacientes_por_medico(ch):
    rows = ch.query(
        "SELECT id_medico, COUNT(*) FROM diabetcare.diabetes_clinical "
        "GROUP BY id_medico"
    ).result_rows
    return {r[0]: r[1] for r in rows}
