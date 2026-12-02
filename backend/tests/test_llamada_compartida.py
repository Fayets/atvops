"""Una llamada que tomaron dos closers cuenta entera para los dos (Franco, 02-12-2026).

La plata no se reparte en el sistema —la define Juan Cruz—: el cash queda en el closer
principal y el total del equipo no se duplica. Juan tiene que poder ver cuáles fueron en
conjunto: la fila trae a los dos.
"""
from datetime import date, datetime

import pytest
from fastapi import HTTPException
from pony.orm import db_session

from src.db import ES_POSTGRES, db, init_db
from src.services import equipo_services, llamadas_services, ventas_services as v

PREFIJO = "prueba_compartida_"
LUCAS = {"username": "lucas", "nombre": "Lucas", "rol": "ventas"}
MARZO = (date(2031, 3, 1), date(2031, 3, 31))


@pytest.fixture()
def venta_de_nick(monkeypatch):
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
        ReunionCrm(evento_id=f"{PREFIJO}a", lead_id=0, prospecto="Prueba Compartida", fuente="manual",
                       inicio_at=datetime(2031, 3, 10, 15), resultado="cerrado", closer="Nick",
                       programa="", cash_usd=3000.0)
    with db_session:
        ident = llamadas_services._a_dict(ReunionCrm.get(evento_id=f"{PREFIJO}a"))["id"]
    monkeypatch.setattr(equipo_services, "nombres", lambda rol=None: ["Nick", "Alejo"])
    v._olvidar_meses()
    yield ident
    limpiar()
    v._olvidar_meses()


def _por_closer():
    d = v.director(*MARZO)
    return {c["nombre"]: c for c in d["porCloser"]}, d["actual"]


def test_la_llamada_cuenta_para_los_dos_y_la_plata_no_se_duplica(venta_de_nick):
    v.asignar_closer(venta_de_nick, "Alejo", LUCAS, con_lista=False, segundo=True)
    closers, equipo = _por_closer()
    assert closers["Nick"]["cierres"] == 1 and closers["Alejo"]["cierres"] == 1
    assert closers["Nick"]["shows"] == 1 and closers["Alejo"]["shows"] == 1
    assert closers["Nick"]["cashUsd"] == 3000 and closers["Alejo"]["cashUsd"] == 0
    assert equipo["cierres"] == 1 and equipo["cashUsd"] == 3000
    # Juan ve que fue en conjunto.
    assert closers["Alejo"]["cierresDetalle"][0]["closer2"] == "Alejo"


def test_el_segundo_la_ve_en_su_lista(venta_de_nick):
    v.asignar_closer(venta_de_nick, "Alejo", LUCAS, con_lista=False, segundo=True)
    alejo = v.mis_llamadas({"username": "alejo", "nombre": "Alejo", "rol": "closer"}, mes="2031-03")
    fila = next(l for l in alejo["llamadas"] if l["id"] == venta_de_nick)
    assert fila["closer"] == "Nick" and fila["closer2"] == "Alejo" and fila["sinPlata"]
    assert alejo["mes"]["cierres"] == 1 and alejo["mes"]["cashUsd"] == 0
    nick = v.mis_llamadas({"username": "nick", "nombre": "Nick", "rol": "closer"}, mes="2031-03")
    assert nick["mes"]["cierres"] == 1 and nick["mes"]["cashUsd"] == 3000


def test_reglas_del_segundo_closer(venta_de_nick):
    from src.models import ReunionCrm

    with pytest.raises(HTTPException) as e:
        v.asignar_closer(venta_de_nick, "Nick", LUCAS, con_lista=False, segundo=True)
    assert e.value.status_code == 400
    with pytest.raises(HTTPException):
        v.asignar_closer(venta_de_nick, "Pepe", LUCAS, con_lista=False, segundo=True)
    v.asignar_closer(venta_de_nick, "Alejo", LUCAS, con_lista=False, segundo=True)
    # Vacío la vuelve a dejar de uno solo.
    v.asignar_closer(venta_de_nick, "", LUCAS, con_lista=False, segundo=True)
    with db_session:
        assert ReunionCrm.get(evento_id=f"{PREFIJO}a").closer2 is None
    assert "Alejo" not in {c["nombre"] for c in v.director(*MARZO)["porCloser"] if c["cierres"]}
    # Si el segundo pasa a principal, deja de estar compartida.
    v.asignar_closer(venta_de_nick, "Alejo", LUCAS, con_lista=False, segundo=True)
    v.asignar_closer(venta_de_nick, "Alejo", LUCAS, con_lista=False)
    with db_session:
        r = ReunionCrm.get(evento_id=f"{PREFIJO}a")
        assert r.closer == "Alejo" and r.closer2 is None
