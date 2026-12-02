"""Lo que se guarda mientras otro está leyendo no se pierde.

Lucas cargaba el cash y el embudo seguía igual. Si alguien estaba leyendo el mes justo
mientras él guardaba, esa lectura terminaba después del guardado con los datos de antes
y los dejaba en el caché: cinco minutos mostrando lo viejo, y la carga parecía no haber
llegado. Ahora un cálculo que arrancó antes de un guardado no se guarda.
"""
from src.models import ReunionCrm
from src.services import ventas_services as v


def setup_function():
    v._olvidar_meses()


def test_lo_calculado_antes_de_un_guardado_no_queda_en_cache():
    with v._lock:
        generacion = v._generacion
    v._olvidar_meses()                       # alguien guardó mientras se calculaba
    v._guardar_si_vigente("2026-11", {"viejo": True}, generacion)
    assert "2026-11" not in v._cache


def test_sin_guardados_en_el_medio_se_cachea_como_siempre():
    with v._lock:
        generacion = v._generacion
    v._guardar_si_vigente("2026-11", {"ok": True}, generacion)
    assert v._cache["2026-11"]["data"] == {"ok": True}


def test_la_primera_reunion_leida_durante_un_guardado_se_vuelve_a_calcular(monkeypatch):
    """El caso real, con una de las funciones que cachean: el guardado cae en el medio."""
    lecturas = []

    def leer_mientras_guardan():
        lecturas.append(1)
        if len(lecturas) == 1:
            v._olvidar_meses()               # el guardado de Lucas, a mitad de la lectura
        return []

    monkeypatch.setattr(ReunionCrm, "select", leer_mientras_guardan)
    v._primera_reunion_de_cada_uno()
    v._primera_reunion_de_cada_uno()
    # La primera lectura quedó vieja y no se guardó: la segunda va a la base de nuevo.
    assert len(lecturas) == 2


def test_sin_guardado_en_el_medio_la_segunda_lectura_sale_del_cache(monkeypatch):
    lecturas = []
    monkeypatch.setattr(ReunionCrm, "select", lambda: lecturas.append(1) or [])
    v._primera_reunion_de_cada_uno()
    v._primera_reunion_de_cada_uno()
    assert len(lecturas) == 1
