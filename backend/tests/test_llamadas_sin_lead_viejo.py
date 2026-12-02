"""Cada llamada se nombra por su propia fila, no por el número de lead de atv-mkt.

Las llamadas que entraron cuando Ops leía el CRM de atv-mkt traen el número de lead de
allá, y ese número era su id. Un prospecto con dos reuniones tenía las dos con el mismo:
lo que Lucas cargaba en la segunda caía en la primera, y la segunda seguía vacía.
"""
from datetime import datetime

import pytest
from pony.orm import db_session

from src.db import ES_POSTGRES, db, init_db
from src.services import equipo_services, llamadas_services, ventas_services as v

LEAD_VIEJO = 990_001
PREFIJO = "prueba_lead_viejo_"


@pytest.fixture()
def dos_reuniones(monkeypatch):
    if ES_POSTGRES:
        pytest.skip("Estos tests escriben filas: nunca contra la base de producción.")
    if db.provider is None:
        init_db()
    from src.models import ReunionCrm

    def limpiar():
        with db_session:
            for x in list(ReunionCrm.select()):
                if x.evento_id.startswith(PREFIJO):
                    x.delete()

    limpiar()
    with db_session:
        primera = ReunionCrm(evento_id=f"{PREFIJO}a", lead_id=LEAD_VIEJO, prospecto="Prueba Doble",
                             inicio_at=datetime(2026, 10, 5, 14), resultado="seguimiento", closer="")
        segunda = ReunionCrm(evento_id=f"{PREFIJO}b", lead_id=LEAD_VIEJO, prospecto="Prueba Doble",
                             inicio_at=datetime(2026, 10, 7, 14), resultado="", closer="")
        ids = (primera.id, segunda.id)
    monkeypatch.setattr(equipo_services, "nombres", lambda rol=None: ["Nick"])
    yield ids
    limpiar()


def _ids_en_la_planilla():
    from src.models import ReunionCrm

    with db_session:
        return {r.evento_id: llamadas_services._a_dict(r)["id"]
                for r in list(ReunionCrm.select()) if r.evento_id.startswith(PREFIJO)}


def test_dos_reuniones_del_mismo_lead_viejo_tienen_ids_distintos(dos_reuniones):
    ids = _ids_en_la_planilla()
    assert ids[f"{PREFIJO}a"] != ids[f"{PREFIJO}b"]
    assert str(LEAD_VIEJO) not in ids.values()


def test_lo_que_se_carga_en_la_segunda_queda_en_la_segunda(dos_reuniones):
    from src.models import ReunionCrm

    id_segunda = _ids_en_la_planilla()[f"{PREFIJO}b"]
    lucas = {"username": "lucas", "nombre": "Lucas", "rol": "ventas"}
    v.asignar_closer(id_segunda, "Nick", lucas, con_lista=False)
    with db_session:
        primera = ReunionCrm.get(evento_id=f"{PREFIJO}a")
        segunda = ReunionCrm.get(evento_id=f"{PREFIJO}b")
        assert segunda.closer == "Nick"
        assert primera.closer == ""                   # antes caía acá
        assert primera.resultado == "seguimiento"     # y no se toca lo que ya tenía


def test_guardar_no_borra_el_numero_viejo(dos_reuniones):
    """No se le borra nada a la fila sin que se decida: el número queda, solo deja de mandar."""
    from src.models import ReunionCrm

    id_segunda = _ids_en_la_planilla()[f"{PREFIJO}b"]
    v.registrar_resultado(id_segunda, {"resultado": "No show"},
                          {"username": "lucas", "nombre": "Lucas", "rol": "ventas"}, con_lista=False)
    with db_session:
        segunda = ReunionCrm.get(evento_id=f"{PREFIJO}b")
        assert segunda.resultado.lower() == "no show"
        assert segunda.lead_id == LEAD_VIEJO
        assert ReunionCrm.get(evento_id=f"{PREFIJO}a").resultado == "seguimiento"


def test_una_venta_sin_programa_se_guarda_igual(dos_reuniones):
    """Ningún campo es obligatorio: Cerrado y el cash se guardan aunque falte el programa."""
    from src.models import ReunionCrm

    id_segunda = _ids_en_la_planilla()[f"{PREFIJO}b"]
    v.registrar_resultado(id_segunda, {"resultado": "Cerrado", "cashUsd": 5000},
                          {"username": "lucas", "nombre": "Lucas", "rol": "ventas"}, con_lista=False)
    with db_session:
        segunda = ReunionCrm.get(evento_id=f"{PREFIJO}b")
        assert segunda.resultado == "Cerrado"
        assert segunda.cash_usd == 5000
        assert segunda.programa == ""
