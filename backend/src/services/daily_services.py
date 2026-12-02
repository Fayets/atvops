"""
Daily, la semana de cada uno y Backbone.

Cómo trabaja el equipo: el domingo cada uno arma su semana, el lunes la presenta en la
weekly de su área y la va marcando día por día en su daily. La semana son los siete días:
sábado y domingo están para el que trabaja el finde, y quedan en blanco para el que no —una
tarea "diaria" no cae ahí y un finde sin tareas no cuenta como daily sin guardar—. Las tareas del rol (las
del documento de rol de Backbone) están siempre: se copian a la semana de cada uno y ahí no
se pueden borrar. Lo demás lo suma cada uno, separado en velocidad (rutina) y
desplazamiento (lo que hace avanzar).

Theo a las 23:00 solo mira si cada uno guardó su daily ese día. Lo que hizo o no hizo se ve
acá, con el motivo que escribió, y en el organigrama de Backbone.
"""

from __future__ import annotations

import logging
import re
import secrets
import unicodedata
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from decouple import config
from fastapi import HTTPException
from pony.orm import db_session

from src.db import ES_POSTGRES
from src.models import CierreDaily, MarcaDaily, TareaRol, TareaSemana, Usuario

logger = logging.getLogger("atv_ops.daily")

TZ = ZoneInfo("America/Argentina/Buenos_Aires")
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
ESTADOS = ("hecha", "no", "no_aplica", "pasada")
# "pasada" = no la hice hoy y la paso a mañana. No pide motivo (el motivo es ese) y el día
# la cuenta como no hecha: pasarla no es hacerla. Lo que cambia es que no se pierde, porque
# aparece sola en el día siguiente (ver _pasar_a_manana).
AREAS = ("ventas", "marketing", "producto", "sistemas", "direccion")
ROLES_BACKBONE = ("admin", "founder", "operaciones")
# La primera semana con daily. Antes no existía: esas semanas no se cuentan ni se muestran
# en rojo (no es que nadie cumplió, es que no había dónde cargar).
INICIO = date(2026, 10, 19)

# El equipo de octubre de 2026, como lo pasó Franco. Los mails salen del equipo del
# classroom; Ignacio y Janner todavía no tienen y se cargan desde Backbone → Equipo.
# (username, nombre, rol de Ops, cargo, área, jefe, mails, orden)
EQUIPO = (
    ("juan", "Juan", "founder", "Founder", "direccion", None, ["jccarrizo.jcc@gmail.com"], 0),
    ("franco", "Franco", "admin", "Director de Ops/Sistemas", "sistemas", "juan", ["francoayet07@gmail.com"], 1),
    ("lucas", "Lucas", "ventas", "Director de Ventas", "ventas", "juan", ["lucasruarte688@gmail.com"], 10),
    ("cris", "Cris", "setter", "Setter", "ventas", "lucas", ["songercristian@gmail.com"], 11),
    ("nick", "Nick", "closer", "Closer", "ventas", "lucas", ["nicolasaliagachl@gmail.com"], 12),
    # Antes "janner": se renombró a "janer" y la lista lo volvía a crear duplicado en cada deploy.
    ("janer", "Janer", "marketing", "Director de Marketing", "marketing", "juan", ["cantillojanerc@gmail.com"], 20),
    ("maite", "Maite", "marketing", "Directora Creativa", "marketing", "juan", ["maiteatv1@gmail.com"], 21),
    ("juampi", "Juampi", "csm", "Director de Producto", "producto", "juan", ["juanpablotoledo2017.toledo@gmail.com"], 30),
    ("ale", "Ale", "csm", "CSM", "producto", "juampi", ["ramirezcalderonalejandro@gmail.com"], 31),
    ("mauri", "Mauri", "csm", "VA", "producto", "juampi", ["mauriw35@gmail.com", "s_35@live.com"], 32),
)
# `jefe` puede ser más de uno, separados por coma: un equipo puede tener dos cabezas.

# El organigrama de octubre (19-10-2026): Juampi encabeza producto. Se corrige una sola vez
# y solo si sigue como se sembró al principio (todos reportando a Juan): lo que se haya
# editado a mano no se pisa.
_ORGANIGRAMA_OCT = {"ale": ("juan", "juampi"), "mauri": ("juan", "juampi")}

# Altas pedidas por Franco antes de que hubiera pantalla en producción. Cada una se hace una
# sola vez (queda anotada en TheoAjuste): si después se la renombra o se la da de baja, el
# deploy siguiente no la vuelve a crear. Los mails se cargan en Backbone → Equipo.
ALTAS_UNA_VEZ = (
    {"nombre": "Alejo", "rol": "closer", "cargo": "Closer", "area": "ventas", "jefe": "lucas"},  # 02-12-2026
)

# Lo que cambió después de sembrar y hay que corregir sobre lo que ya está cargado: la lista
# de arriba solo completa lo que está vacío, así que a una persona que ya existe no la toca.
# Se aplica una sola vez, con la versión de abajo.
VERSION_EQUIPO = "2026-11-01"
# Quién dejó ATV. No se borra: lo que cargó se sigue viendo en las semanas pasadas.
BAJAS = {"ignacio": date(2026, 11, 1)}
# Las entregas que iban a alguien que se fue pasan a quien ocupa su lugar.
HEREDA_ENTREGAS = {"ignacio": "janer"}
# Y cómo queda el organigrama: Janer pasa a dirigir marketing y no queda Head de Contenido.
CAMBIOS_EQUIPO = {"janer": {"cargo": "Director de Marketing", "jefe": "juan", "orden": 20}}

# Las tareas de cada rol, sacadas de los documentos de rol de Backbone. Cris hereda las del
# setter (antes Andrés) y Janer las del director de marketing (antes Emi e Ignacio).
# (frecuencia, día 0-4 o None, texto, destinatario)
TAREAS_ROL = {
    # Las fundamentales de cada rol, como las definió Franco el 25-10-2026: las que se
    # bloquean en la daily.
    "lucas": [
        ("diaria", None, "Pasada de Discord", None),
        ("semanal", 0, "Definición de prioridades semanales con el equipo de ventas", None),
        ("semanal", 4, "Envío del reporte semanal de ventas a Juan", "juan"),
        ("semanal", 4, "Envío de conclusiones de ventas al área de marketing", "janer"),
    ],
    "cris": [
        ("diaria", None, "Actualización del sistema de setting", None),
        ("semanal", 4, "Envío del reporte semanal de setting a Lucas", "lucas"),
    ],
    "nick": [
        ("diaria", None, "Ejecución de las calls de venta agendadas", None),
        ("diaria", None, "Pasada de Discord", None),
        ("diaria", None, "Reporte de las calls del día en el grupo de Sales", None),
        ("semanal", 4, "Envío de objeciones y dolores detectados a Lucas", "lucas"),
    ],
    "janer": [
        ("semanal", 0, "Carga del calendario de contenido semanal", "juan"),
        ("semanal", 0, "Envío de la dirección creativa semanal a Maite", "maite"),
    ],
    "maite": [
        ("diaria", None, "Búsqueda de referencias creativas", None),
        ("diaria", None, "Pasada de Discord", None),
        ("semanal", 4, "Envío de 5 referencias creativas a Janer", "janer"),
    ],
    "juampi": [
        ("diaria", None, "Pasada de Discord", None),
        ("semanal", 4, "Presentación de la weekly de producto", None),
    ],
    "ale": [
        ("diaria", None, "Pasada de Discord", None),
        ("semanal", 4, "Presentación de la weekly de producto", None),
    ],
    "mauri": [
        ("diaria", None, "Pasada de Discord 9:00", None),
        ("diaria", None, "Pasada de Discord 15:00", None),
        ("diaria", None, "Pasada de Discord 20:00", None),
        ("semanal", 0, "Envío del mensaje de activación semanal a clientes", None),
        ("semanal", 0, "Reporte de clientes con más de 7 días de inactividad", "ale"),
        ("semanal", 3, "Reporte de clientes con más de 7 días de inactividad", "ale"),
    ],
    "franco": [
        ("diaria", None, "Seguimiento del estado de cada área", None),
        ("diaria", None, "Pasada de Discord", None),
        ("semanal", 4, "Presentación de la weekly de producto", None),
    ],
}
# Cada vez que se redefinen las de arriba se sube la versión: al arrancar, las plantillas
# de producción se reemplazan una sola vez por estas (lo editado después a mano en Equipo
# y roles no se vuelve a pisar).
VERSION_ROLES = "2026-11-01"
# Entre versiones que solo cambian la redacción se renombra en el lugar (misma tarea, mismas
# marcas) en vez de reemplazar. Cada paso: (de, a, texto viejo → texto nuevo).
_PASOS_ROL = [("2026-10-25", "2026-10-25b", {
    'Pasada de Discord': 'Revisión diaria de Discord',
    'Prioridades de la semana con Nick y Cris': 'Definición de prioridades semanales con el equipo comercial',
    'Reporte semanal de ventas a Juan': 'Envío del reporte semanal de ventas a Juan',
    'Conclusión de ventas para marketing': 'Envío de conclusiones de ventas al área de marketing',
    'Actualizar el sistema de setting': 'Actualización del sistema de setting',
    'Reporte semanal a Lucas': 'Envío del reporte semanal de setting a Lucas',
    'Llamadas de venta agendadas': 'Ejecución de las llamadas de venta agendadas',
    'Objeciones y dolores a Lucas': 'Envío de objeciones y dolores detectados a Lucas',
    'Calendario de la semana cargado': 'Carga del calendario de contenido semanal',
    'Dirección creativa a Maite': 'Envío de la dirección creativa semanal a Maite',
    'Búsqueda de referencias': 'Búsqueda de referencias creativas',
    '5 referencias a Ignacio': 'Envío de 5 referencias creativas a Ignacio',
    'Weekly de producto': 'Presentación de la weekly de producto',
    'Sweep de Discord y aviso de las 9': 'Revisión de Discord y aviso de las 9:00',
    'Sweep de Discord y aviso de las 11': 'Revisión de Discord y aviso de las 11:00',
    'Sweep de Discord y aviso de las 16': 'Revisión de Discord y aviso de las 16:00',
    'Sweep de Discord y aviso de las 19/20': 'Revisión de Discord y aviso de cierre (19:00 a 20:00)',
    'Mensaje de activación semanal a clientes': 'Envío del mensaje de activación semanal a clientes',
    'Alerta de clientes con más de 7 días inactivos': 'Reporte de clientes con más de 7 días de inactividad',
    'Pulso de cada área': 'Seguimiento del estado de cada área',
}),
    ("2026-10-25b", "2026-10-25c", {
    'Revisión diaria de Discord': 'Pasada de Discord',
    'Revisión de Discord y aviso de las 9:00': 'Pasada de Discord 9:00',
    'Revisión de Discord y aviso de las 11:00': 'Pasada de Discord 11:00',
    'Revisión de Discord y aviso de las 16:00': 'Pasada de Discord 16:00',
    'Revisión de Discord y aviso de cierre (19:00 a 20:00)': 'Pasada de Discord 19:00 a 20:00',
    'Definición de prioridades semanales con el equipo comercial': 'Definición de prioridades semanales con el equipo de ventas',
    'Ejecución de las llamadas de venta agendadas': 'Ejecución de las calls de venta agendadas',
}),
    # Solo suma una tarea (la de Nick): se agrega en el paso, sin texto que renombrar.
    ("2026-10-25c", "2026-10-25d", {}),
    # Ignacio deja ATV y Janer pasa a dirigir marketing: lo que iba a Ignacio va a Janer.
    ("2026-10-25d", "2026-11-01", {
    'Envío de 5 referencias creativas a Ignacio': 'Envío de 5 referencias creativas a Janer',
}),
]


def _renombres_desde(version: str | None) -> dict | None:
    """Texto viejo → texto de VERSION_ROLES, encadenando los pasos desde `version`."""
    total: dict | None = None
    for de, a, cambios in _PASOS_ROL:
        if total is None and de != version:
            continue
        total = {k: cambios.get(v, v) for k, v in (total or {}).items()}
        for k, v in cambios.items():
            total.setdefault(k, v)
        version = a
    return total if version == VERSION_ROLES else None


# ------------------------------------------------------------------ fechas


def ahora() -> datetime:
    """Hora de Argentina, sin zona (así se guarda en la base). En la Mac se puede fijar el día
    con DAILY_HOY_FIJO=AAAA-MM-DD para probar la daily un fin de semana; en el server no."""
    real = datetime.now(TZ).replace(tzinfo=None)
    fijo = (config("DAILY_HOY_FIJO", default="") or "").strip()
    if fijo and not ES_POSTGRES:
        return datetime.combine(date.fromisoformat(fijo), real.time())
    return real


def hoy() -> date:
    return ahora().date()


def lunes_de(d: date) -> date:
    return d - timedelta(days=d.weekday())


def semana_por_defecto() -> date:
    """La semana en la que estamos. Sábado y domingo ya son días de la daily, así que la
    semana no se termina el viernes: se sigue viendo la misma hasta el domingo a la noche."""
    return lunes_de(hoy())


def _parse_fecha(texto: str | None, nombre: str = "fecha") -> date | None:
    if not texto:
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"La {nombre} tiene que venir como AAAA-MM-DD.")


# ------------------------------------------------------------------ equipo


def _emails(u: Usuario) -> list[str]:
    return [e.strip().lower() for e in (u.emails or "").replace(",", "\n").splitlines() if e.strip()]


def _hash_inutilizable() -> str:
    """Quien entra con Google no tiene contraseña: este hash no coincide con ninguna."""
    return f"google${secrets.token_hex(32)}"


def _aplicar_version_equipo() -> None:
    """Las bajas y los cambios de organigrama, una sola vez (ver VERSION_EQUIPO). `ensure_equipo`
    solo completa lo vacío, así que a alguien que ya está cargado no lo toca: esto sí."""
    from src.models import TheoAjuste

    with db_session:
        a = TheoAjuste.get(clave="version_equipo")
        if a is not None and a.valor == VERSION_EQUIPO:
            return
        for username, fecha in BAJAS.items():
            u = Usuario.get(username=username)
            if u is not None and u.baja is None:
                u.baja, u.daily = fecha, False
                logger.info("Equipo: baja de %s", username)
        for username, campos in CAMBIOS_EQUIPO.items():
            u = Usuario.get(username=username)
            if u is None:
                continue
            for campo, valor in campos.items():
                setattr(u, campo, valor)
        # Nadie queda reportando a alguien que se fue, ni entregándole.
        for u in list(Usuario.select(lambda x: x.jefe is not None)):
            jefes = [j for j in (u.jefe or "").split(",") if j and j not in BAJAS]
            u.jefe = ",".join(jefes) or None
        for viejo, nuevo in HEREDA_ENTREGAS.items():
            for r in list(TareaRol.select(lambda r: r.destinatario == viejo)):
                r.destinatario = nuevo
            for t in list(TareaSemana.select(lambda t: t.destinatario == viejo)):
                t.destinatario = nuevo
        # Y sus tareas de rol salen de la plantilla: las semanas que ya cargó no se tocan.
        for username in BAJAS:
            for r in list(TareaRol.select(lambda r: r.usuario == username and r.activa)):
                r.activa = False
        a = TheoAjuste.get(clave="version_equipo") or TheoAjuste(clave="version_equipo")
        a.valor = VERSION_EQUIPO
    logger.info("Equipo: versión %s aplicada", VERSION_EQUIPO)


def _altas_una_vez() -> None:
    from src.models import TheoAjuste

    for datos in ALTAS_UNA_VEZ:
        clave = f"alta:{datos['nombre'].lower()}"
        with db_session:
            if TheoAjuste.get(clave=clave) is not None:
                continue
            # Si ya lo cargaron a mano desde la pantalla, no se duplica.
            ya = any((u.nombre or u.username).strip().lower() == datos["nombre"].lower()
                     for u in list(Usuario.select()))
            jefe_ok = Usuario.get(username=datos.get("jefe") or "") is not None
        try:
            if not ya:
                crear_persona(datos if jefe_ok else {k: v for k, v in datos.items() if k != "jefe"})
        except Exception as e:  # noqa: BLE001 — un alta que falla no puede tumbar el arranque
            logger.warning("Equipo: no se pudo dar de alta a %s: %s", datos["nombre"], str(e)[:160])
            continue
        with db_session:
            TheoAjuste(clave=clave, valor=hoy().isoformat())


def ensure_equipo() -> None:
    """Crea a quien falte y completa lo que esté vacío. No pisa lo que Franco editó: la daily
    se prende sola una única vez, cuando a esa persona se le siembran las tareas del rol."""
    _aplicar_version_equipo()
    with db_session:
        for username, nombre, rol, cargo, area, jefe, mails, orden in EQUIPO:
            u = Usuario.get(username=username)
            if u is None:
                u = Usuario(username=username, password_hash=_hash_inutilizable(), nombre=nombre, rol=rol,
                            daily=username != "juan")
                logger.info("Equipo: alta de %s", username)
            if not u.cargo:
                u.cargo = cargo
            if not u.area:
                u.area = area
            if not u.jefe and jefe:
                u.jefe = jefe
            if not u.emails and mails:
                u.emails = "\n".join(mails)
            if not u.orden:
                u.orden = orden
        for username, (antes, ahora) in _ORGANIGRAMA_OCT.items():
            u = Usuario.get(username=username)
            if u is not None and u.jefe == antes:
                u.jefe = ahora
    _aplicar_version_roles()
    _rondas_mauri_nov()
    _altas_una_vez()
    with db_session:
        for username, tareas in TAREAS_ROL.items():
            if TareaRol.select(lambda t: t.usuario == username).count():
                continue
            u = Usuario.get(username=username)
            if u is not None:
                u.daily = True
            for i, (frec, dia, texto, dest) in enumerate(tareas):
                TareaRol(usuario=username, texto=texto, frecuencia=frec, dia=dia, destinatario=dest, orden=i)


# Mauri, 03-11-2026: las rondas pasan a 9:00, 15:00 y 20:00 y sale la de las 11:00. Se aplica
# una vez sobre su plantilla de producción (lo demás que tenga, editado a mano, no se toca).
# Las que cambian de hora se renombran en el lugar, con sus marcas; la de las 11:00 sale del
# rol y desde mañana no se le pide (lo que ya marcó queda).
RONDAS_MAURI = {
    "Pasada de Discord 16:00": "Pasada de Discord 15:00",
    "Pasada de Discord 19:00 a 20:00": "Pasada de Discord 20:00",
}
RONDAS_MAURI_SALEN = {"Pasada de Discord 11:00"}


def _rondas_mauri_nov() -> None:
    from src.models import TheoAjuste

    with db_session:
        if TheoAjuste.get(clave="rondas_mauri_2026_11"):
            return
        desde = lunes_de(hoy())
        for r in list(TareaRol.select(lambda r: r.usuario == "mauri" and r.activa)):
            if r.texto in RONDAS_MAURI:
                nuevo = RONDAS_MAURI[r.texto]
                for t in list(TareaSemana.select(lambda t: t.tarea_rol == r.id and t.semana >= desde)):
                    t.texto = nuevo
                r.texto = nuevo
            elif r.texto in RONDAS_MAURI_SALEN:
                r.activa = False
        TheoAjuste(clave="rondas_mauri_2026_11", valor=hoy().isoformat())
    logger.info("Daily: rondas de Mauri a 9, 15 y 20")


def _aplicar_version_roles() -> None:
    """Reemplaza una vez las plantillas de rol por las de TAREAS_ROL (ver VERSION_ROLES).
    Las que salen quedan inactivas, no se borran: las semanas pasadas las siguen mostrando."""
    from src.models import TheoAjuste

    with db_session:
        a = TheoAjuste.get(clave="version_roles")
        if a is not None and a.valor == VERSION_ROLES:
            return
        hay = TareaRol.select().count() > 0
        renombres = _renombres_desde(a.valor) if a is not None else None
        if renombres is not None:  # versión conocida (aunque no cambie ningún texto)
            # La plantilla y lo ya copiado a semanas que no terminaron.
            for r in list(TareaRol.select(lambda r: r.activa)):
                r.texto = renombres.get(r.texto, r.texto)
            desde = lunes_de(hoy())
            for t in list(TareaSemana.select(lambda t: t.origen == "rol" and t.semana >= desde)):
                t.texto = renombres.get(t.texto, t.texto)
            # Lo que la versión nueva suma: las que no están todavía en la plantilla activa.
            for username, tareas in TAREAS_ROL.items():
                if Usuario.get(username=username) is None:
                    continue
                activas = list(TareaRol.select(lambda r: r.usuario == username and r.activa))
                ya = {(r.texto, r.frecuencia, r.dia) for r in activas}
                for i, (frec, dia, texto, dest) in enumerate(tareas):
                    if (texto, frec, dia) not in ya:
                        TareaRol(usuario=username, texto=texto, frecuencia=frec, dia=dia, destinatario=dest, orden=i)
            hay = False  # ya está: no reemplazar
    if hay:  # base nueva: la siembra de abajo ya pone estas
        for username, tareas in TAREAS_ROL.items():
            with db_session:
                if Usuario.get(username=username) is None:
                    continue
            guardar_tareas_rol(username, [{"texto": t, "frecuencia": f, "dia": dia, "destinatario": dest}
                                          for f, dia, t, dest in tareas])
    with db_session:
        a = TheoAjuste.get(clave="version_roles") or TheoAjuste(clave="version_roles")
        a.valor = VERSION_ROLES
    logger.info("Tareas de rol: versión %s aplicada", VERSION_ROLES)


def _persona(u: Usuario) -> dict:
    return {
        "username": u.username,
        "nombre": u.nombre or u.username,
        "cargo": u.cargo,
        "area": u.area,
        "jefe": u.jefe,
        "daily": u.daily,
        "foto_url": u.foto_url,
        "orden": u.orden,
        "rol": u.rol,
        "emails": _emails(u),
        "whatsapp": u.whatsapp,
        "baja": u.baja.isoformat() if u.baja else None,
    }


def listar_equipo(todos: bool = False) -> list[dict]:
    """El equipo de hoy. Con `todos`, también los que se fueron, al final de la lista."""
    with db_session:
        gente = list(Usuario.select(lambda u: u.area is not None))
        if not todos:
            gente = [u for u in gente if u.baja is None]
        return [_persona(u) for u in sorted(gente, key=lambda u: (u.baja is not None, u.orden, u.username))]


# Los roles de una cuenta de Ops: deciden qué ve al entrar (lib/roles.js en el front).
ROLES_OPS = ("closer", "setter", "csm", "operaciones", "ventas", "marketing", "founder", "admin")


def _username_libre(nombre: str) -> str:
    """"María José" → "maria"; si ya existe, "maria2", "maria3"…"""
    base = unicodedata.normalize("NFD", nombre.strip().lower())
    base = "".join(c for c in base if unicodedata.category(c) != "Mn")
    base = re.sub(r"[^a-z0-9]", "", base.split()[0] if base.split() else "") or "persona"
    tomados = {u.username.lower() for u in list(Usuario.select())}
    candidato, n = base, 2
    while candidato in tomados:
        candidato, n = f"{base}{n}", n + 1
    return candidato


def crear_persona(datos: dict) -> dict:
    """Alta de alguien nuevo. Entra con Google (los mails que se cargan), sin contraseña."""
    from src.services import auth_services, equipo_services

    nombre = (datos.get("nombre") or "").strip()
    if not nombre:
        raise HTTPException(status_code=400, detail="Falta el nombre.")
    rol = datos.get("rol") or "operaciones"
    if rol not in ROLES_OPS:
        raise HTTPException(status_code=400, detail="Rol inválido.")
    with db_session:
        username = _username_libre(nombre)
        ultimo = max((u.orden for u in list(Usuario.select())), default=0)
        u = Usuario(username=username, password_hash=_hash_inutilizable(), nombre=nombre, rol=rol,
                    area=datos.get("area") or "ventas", daily=bool(datos.get("daily", True)), orden=ultimo + 1)
        _aplicar_cambios(u, {k: v for k, v in datos.items() if k not in ("rol", "daily")})
        persona = _persona(u)
    # Un closer o setter nuevo tiene que aparecer ya en las planillas de Ventas.
    if rol in equipo_services.ROLES:
        equipo_services.asignar(username, [rol])
    auth_services.olvidar_sesiones()
    logger.info("Equipo: alta de %s (%s) desde la pantalla", username, rol)
    return persona


def rol_de(username: str) -> str | None:
    with db_session:
        u = Usuario.get(username=username)
        return u.rol if u else None


def actualizar_persona(username: str, datos: dict) -> dict:
    from src.services import auth_services

    with db_session:
        u = Usuario.get(username=username)
        if u is None:
            raise HTTPException(status_code=404, detail="No existe esa persona.")
        rol_antes = u.rol
        _aplicar_cambios(u, datos)
        persona = _persona(u)
    if datos.get("rol") and datos["rol"] != rol_antes:
        from src.services import equipo_services

        # En las planillas de Ventas sale el rol de antes y entra el nuevo (si es closer o
        # setter); los que le asignó el director aparte se quedan.
        quedan = [r for r in equipo_services.roles_de_usuario(username) if r != rol_antes]
        equipo_services.asignar(username, [*quedan, datos["rol"]] if datos["rol"] in equipo_services.ROLES else quedan)
        auth_services.olvidar_sesiones()
    return persona


def _aplicar_cambios(u: Usuario, datos: dict) -> None:
    username = u.username
    if "rol" in datos and datos["rol"]:
        if datos["rol"] not in ROLES_OPS:
            raise HTTPException(status_code=400, detail="Rol inválido.")
        u.rol = datos["rol"]
    if "nombre" in datos and datos["nombre"]:
        u.nombre = datos["nombre"].strip()
    if "cargo" in datos:
        u.cargo = (datos["cargo"] or "").strip() or None
    if "area" in datos:
        if datos["area"] not in AREAS:
            raise HTTPException(status_code=400, detail="Área inválida.")
        u.area = datos["area"]
    if "jefe" in datos:
        # Uno o varios (lista o "a,b"): un equipo puede tener dos cabezas.
        crudo = datos["jefe"] or []
        jefes = [j.strip() for j in (crudo if isinstance(crudo, list) else str(crudo).split(",")) if j and j.strip()]
        for j in jefes:
            if j == username or Usuario.get(username=j) is None:
                raise HTTPException(status_code=400, detail="Ese jefe no existe.")
        u.jefe = ",".join(dict.fromkeys(jefes)) or None
    if "daily" in datos:
        u.daily = bool(datos["daily"])
    if "emails" in datos:
        mails = [m.strip().lower() for m in datos["emails"] if m and m.strip()]
        for m in mails:
            if "@" not in m:
                raise HTTPException(status_code=400, detail=f"«{m}» no es un mail.")
            otro = next((o for o in Usuario.select() if o.username != username and m in _emails(o)), None)
            if otro:
                raise HTTPException(status_code=409, detail=f"{m} ya es de {otro.nombre or otro.username}.")
        u.emails = "\n".join(mails) or None
    if "whatsapp" in datos:
        u.whatsapp = normalizar_whatsapp(datos["whatsapp"])
    if "baja" in datos:
        # Darlo de baja lo saca del organigrama, de la daily de Theo y del acceso. Las
        # semanas que cargó quedan: por eso se guarda la fecha en vez de borrarlo.
        if datos["baja"]:
            u.baja = u.baja or hoy()
            u.daily = False
        else:
            u.baja = None


def normalizar_whatsapp(numero: str | None) -> str | None:
    """Solo dígitos, con código de país: "+54 9 351 123-4567" → "5493511234567"."""
    digitos = "".join(c for c in str(numero or "") if c.isdigit())
    if not digitos:
        return None
    if not 10 <= len(digitos) <= 15:
        raise HTTPException(status_code=400, detail="El WhatsApp va con código de país: 5493511234567.")
    return digitos


def usuario_por_email(email: str) -> Usuario | None:
    """Quien está de baja ya no entra con su mail: su cuenta queda, pero sin acceso."""
    email = email.strip().lower()
    for u in Usuario.select(lambda u: u.baja is None):
        if email in _emails(u):
            return u
    return None


# --------------------------------------------------------------- tareas del rol


def _tarea_rol_dict(t: TareaRol) -> dict:
    return {"id": t.id, "texto": t.texto, "frecuencia": t.frecuencia, "dia": t.dia,
            "destinatario": t.destinatario, "orden": t.orden}


def tareas_rol(username: str) -> list[dict]:
    with db_session:
        ts = TareaRol.select(lambda t: t.usuario == username and t.activa)
        return [_tarea_rol_dict(t) for t in sorted(ts, key=lambda t: t.orden)]


def _validar_tarea_rol(t: dict) -> None:
    if not (t.get("texto") or "").strip():
        raise HTTPException(status_code=400, detail="Hay una tarea sin texto.")
    if t.get("frecuencia") not in ("diaria", "semanal", "mensual"):
        raise HTTPException(status_code=400, detail="La frecuencia es diaria, semanal o mensual.")
    dia = t.get("dia")
    if dia is not None and (t["frecuencia"] != "semanal" or dia not in range(7)):
        raise HTTPException(status_code=400, detail="Solo las semanales llevan día, de lunes a domingo.")


def guardar_tareas_rol(username: str, tareas: list[dict]) -> list[dict]:
    """Reemplaza la plantilla del rol. Las que se sacan quedan inactivas, no se borran:
    las semanas pasadas las siguen mostrando con lo que se marcó."""
    for t in tareas:
        _validar_tarea_rol(t)
    with db_session:
        if Usuario.get(username=username) is None:
            raise HTTPException(status_code=404, detail="No existe esa persona.")
        actuales = {t.id: t for t in TareaRol.select(lambda t: t.usuario == username and t.activa)}
        vistos = set()
        for i, t in enumerate(tareas):
            dest = t.get("destinatario") or None
            if t.get("id") in actuales:
                r = actuales[t["id"]]
                r.texto, r.frecuencia, r.dia, r.destinatario, r.orden = (
                    t["texto"].strip(), t["frecuencia"], t.get("dia"), dest, i)
                vistos.add(r.id)
            else:
                TareaRol(usuario=username, texto=t["texto"].strip(), frecuencia=t["frecuencia"],
                         dia=t.get("dia"), destinatario=dest, orden=i)
        for id_, r in actuales.items():
            if id_ not in vistos:
                r.activa = False
    return tareas_rol(username)


# --------------------------------------------------------------- la semana


# Daily libre (19-10-2026): cada uno arma su semana entera. Las tareas fijas de cada rol
# vuelven cuando Franco defina cuáles son de verdad; hasta entonces no se copian y las que
# se habían copiado sin marcas se sacan.
ROL_EN_LA_DAILY = True  # vuelven el 25-10-2026 con las fundamentales de cada rol


def _sincronizar_semana(username: str, semana: date) -> None:
    """Copia a la semana las tareas del rol que falten. En semanas que no pasaron, también
    acomoda lo que cambió en la plantilla, siempre que la tarea no tenga marcas."""
    ya = {t.tarea_rol: t for t in TareaSemana.select(
        lambda t: t.usuario == username and t.semana == semana and t.origen == "rol")}
    # Una semana que ya terminó no se toca, y antes del inicio no hay nada que copiar.
    editable = semana >= INICIO and semana + timedelta(days=6) >= hoy()
    if not ROL_EN_LA_DAILY:
        for t in ya.values():
            if editable and not t.borrada and not t.marcas.count():
                t.borrada = True
        return
    rol = {t.id: t for t in TareaRol.select(lambda t: t.usuario == username)}
    for id_, r in rol.items():
        t = ya.get(id_)
        if t is None:
            if r.activa and editable:
                TareaSemana(usuario=username, semana=semana, texto=r.texto, tipo="velocidad", origen="rol",
                            frecuencia=r.frecuencia, dia=r.dia, destinatario=r.destinatario,
                            tarea_rol=id_, orden=r.orden)
            continue
        if not editable:
            continue
        if t.marcas.count():
            # Con marcas no se toca lo hecho. Si salió del rol, deja de pedirse desde mañana
            # (o desde hoy, si hoy todavía no se marcó): antes seguía hasta el domingo.
            if not r.activa and t.hasta is None:
                h = hoy()
                t.hasta = h if any(m.fecha == h for m in t.marcas) else h - timedelta(days=1)
            elif r.activa and t.hasta is not None:
                t.hasta = None
            continue
        if not r.activa:
            t.borrada = True
        else:
            t.texto, t.frecuencia, t.dia, t.destinatario, t.orden, t.borrada = (
                r.texto, r.frecuencia, r.dia, r.destinatario, r.orden, False)


def _vence(t: TareaSemana, dia: int) -> bool:
    """Si la tarea hay que marcarla ese día sí o sí.

    Una tarea "diaria" es de lunes a viernes. El sábado y el domingo están en la daily para
    el que trabaja el finde, y una tarea de todos los días no puede caer ahí sola: eso sería
    ponerle a todo el equipo dos días de obligaciones que nadie pidió.
    """
    if t.hasta is not None and t.semana + timedelta(days=dia) > t.hasta:
        return False   # salió del rol a mitad de semana: lo de antes queda, lo de después no se pide
    if t.frecuencia == "diaria":
        return dia < 5
    return t.frecuencia == "semanal" and t.dia == dia


def _abierta(t: TareaSemana) -> bool:
    """Se cierra cualquier día: semanal sin día, o mensual."""
    return t.frecuencia == "mensual" or (t.frecuencia == "semanal" and t.dia is None)


def _hecha_en_mes(t: TareaSemana) -> date | None:
    """Una mensual hecha en otra semana del mismo mes ya está hecha."""
    if t.frecuencia != "mensual" or t.tarea_rol is None:
        return None
    inicio = t.semana.replace(day=1) - timedelta(days=7)
    fechas = [m.fecha for m in MarcaDaily.select(
        lambda m: m.tarea.usuario == t.usuario and m.tarea.tarea_rol == t.tarea_rol
        and m.estado == "hecha" and m.fecha >= inicio)]
    fechas = [f for f in fechas if (f.year, f.month) == (t.semana.year, t.semana.month)]
    return min(fechas) if fechas else None


def _tarea_dict(t: TareaSemana) -> dict:
    marcas = {m.fecha.isoformat(): {"estado": m.estado, "motivo": m.motivo} for m in t.marcas}
    mes = _hecha_en_mes(t)
    return {
        "id": t.id, "texto": t.texto, "tipo": t.tipo, "origen": t.origen, "frecuencia": t.frecuencia,
        "dia": t.dia, "destinatario": t.destinatario, "marcas": marcas,
        "hasta_dia": (t.hasta - t.semana).days if t.hasta else None,
        "hecha_mes": mes.isoformat() if mes else None,
        "se_puede_pasar": se_puede_pasar(t),
        "viene_de": _viene_de(t),
    }


def se_puede_pasar(t: TareaSemana) -> bool:
    """Solo las que son de un día. Una diaria mañana ya está; una abierta o del mes se cierra
    cualquier día, no hay a dónde pasarla."""
    return t.frecuencia == "semanal" and t.dia is not None


def _viene_de(t: TareaSemana) -> str | None:
    """El día de la tarea original, si esta se pasó desde otro día."""
    if t.pasada_de is None:
        return None
    o = TareaSemana.get(id=t.pasada_de)
    return (o.semana + timedelta(days=o.dia)).isoformat() if o is not None and o.dia is not None else None


def _copia_pasada(t: TareaSemana) -> TareaSemana | None:
    return TareaSemana.select(lambda c: c.pasada_de == t.id).first()


def _pasar_a_manana(t: TareaSemana, fecha: date) -> None:
    """La pone en el día siguiente, aunque sea de la semana que viene (domingo → lunes)."""
    manana = fecha + timedelta(days=1)
    c = _copia_pasada(t)
    if c is not None:
        c.borrada = False
        return
    semana = lunes_de(manana)
    orden = TareaSemana.select(lambda x: x.usuario == t.usuario and x.semana == semana).count()
    TareaSemana(usuario=t.usuario, semana=semana, texto=t.texto, tipo=t.tipo, origen="propia",
                frecuencia="semanal", dia=manana.weekday(), destinatario=t.destinatario,
                pasada_de=t.id, orden=orden)


def _deshacer_pasada(t: TareaSemana) -> None:
    """Se arrepintió de pasarla: la copia se va, salvo que ya la haya marcado en el otro día."""
    c = _copia_pasada(t)
    if c is not None and not c.borrada and not c.marcas.count():
        c.borrada = True


def _tareas(username: str, semana: date) -> list[TareaSemana]:
    ts = TareaSemana.select(lambda t: t.usuario == username and t.semana == semana and not t.borrada)
    return sorted(ts, key=lambda t: (t.origen != "rol", t.orden, t.id))


def _cierres(username: str, semana: date) -> dict[date, CierreDaily]:
    fin = semana + timedelta(days=6)
    return {c.fecha: c for c in CierreDaily.select(
        lambda c: c.usuario == username and c.fecha >= semana and c.fecha <= fin)}


def ver_semana(username: str, semana: date | None) -> dict:
    semana = lunes_de(semana or semana_por_defecto())
    h = hoy()
    with db_session:
        u = Usuario.get(username=username)
        if u is None:
            raise HTTPException(status_code=404, detail="No existe esa persona.")
        _sincronizar_semana(username, semana)
    with db_session:
        cierres = _cierres(username, semana)
        dias = []
        for i in range(7):
            f = semana + timedelta(days=i)
            c = cierres.get(f)
            dias.append({
                "fecha": f.isoformat(), "dia": i, "nombre": DIAS[i],
                "es_hoy": f == h, "futuro": f > h,
                "guardado_at": c.guardado_at.strftime("%H:%M") if c else None,
                "a_tiempo": c.a_tiempo if c else None,
            })
        return {
            "persona": _persona(u),
            "semana": semana.isoformat(),
            "inicio": INICIO.isoformat(),
            "hoy": h.isoformat(),
            "dias": dias,
            "tareas": [_tarea_dict(t) for t in _tareas(username, semana)],
        }


def agregar_tarea(username: str, semana: date, texto: str, tipo: str, dia: int | None = None) -> dict:
    """Una tarea propia para un día de la semana (o abierta en la semana si no lleva día)."""
    texto = (texto or "").strip()
    if not texto:
        raise HTTPException(status_code=400, detail="Escribí la tarea.")
    if tipo not in ("velocidad", "desplazamiento"):
        raise HTTPException(status_code=400, detail="La tarea es de velocidad o de desplazamiento.")
    if dia is not None and dia not in range(7):
        raise HTTPException(status_code=400, detail="El día va de lunes a domingo.")
    semana = lunes_de(semana)
    if semana + timedelta(days=6) < hoy():
        raise HTTPException(status_code=400, detail="Esa semana ya terminó.")
    with db_session:
        orden = TareaSemana.select(lambda t: t.usuario == username and t.semana == semana).count()
        t = TareaSemana(usuario=username, semana=semana, texto=texto, tipo=tipo, origen="propia",
                        frecuencia="semanal", dia=dia, orden=orden)
        t.flush()  # sin esto el id todavía es None
        return _tarea_dict(t)


def agregar_tareas(username: str, semana: date, tareas: list[dict]) -> int:
    """Carga de una la semana que alguien planificó afuera. Devuelve cuántas entraron.

    Se puede correr de nuevo sin duplicar: una tarea con el mismo texto y el mismo día que
    ya está en la semana se saltea. El día es parte de la comparación a propósito: "30
    mensajes de seguimiento" los lunes y los martes son dos tareas, no una repetida.
    """
    semana = lunes_de(semana)
    if semana + timedelta(days=6) < hoy():
        raise HTTPException(status_code=400, detail="Esa semana ya terminó.")
    limpias = []
    for t in tareas or []:
        texto = (t.get("texto") or "").strip()[:300]
        tipo = t.get("tipo") if t.get("tipo") in ("velocidad", "desplazamiento") else "velocidad"
        dia = t.get("dia")
        dia = dia if isinstance(dia, int) and dia in range(7) else None
        if texto:
            limpias.append({"texto": texto, "tipo": tipo, "dia": dia})
    if not limpias:
        raise HTTPException(status_code=400, detail="No hay ninguna tarea para cargar.")
    with db_session:
        ya = {(t.dia, _clave_texto(t.texto)) for t in _tareas(username, semana)}
        orden = TareaSemana.select(lambda t: t.usuario == username and t.semana == semana).count()
        puestas = 0
        for t in limpias:
            clave = (t["dia"], _clave_texto(t["texto"]))
            if clave in ya:
                continue
            ya.add(clave)
            TareaSemana(usuario=username, semana=semana, texto=t["texto"], tipo=t["tipo"],
                        origen="propia", frecuencia="semanal", dia=t["dia"], orden=orden + puestas)
            puestas += 1
        return puestas


def _clave_texto(texto: str) -> str:
    """Para no cargar dos veces lo mismo escrito con otra puntuación o acento."""
    t = unicodedata.normalize("NFKD", (texto or "").strip()).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _tarea_propia(username: str, tarea_id: int) -> TareaSemana:
    t = TareaSemana.get(id=tarea_id)
    if t is None or t.usuario != username or t.borrada:
        raise HTTPException(status_code=404, detail="Esa tarea no existe.")
    if t.origen == "rol" and ROL_EN_LA_DAILY:
        raise HTTPException(status_code=400,
                            detail="Las tareas del rol no se borran. Si no aplica, marcalo en la daily con el motivo.")
    return t


def editar_tarea(username: str, tarea_id: int, texto: str | None, tipo: str | None) -> dict:
    with db_session:
        t = _tarea_propia(username, tarea_id)
        if texto is not None:
            if not texto.strip():
                raise HTTPException(status_code=400, detail="Escribí la tarea.")
            t.texto = texto.strip()
        if tipo is not None:
            if tipo not in ("velocidad", "desplazamiento"):
                raise HTTPException(status_code=400, detail="La tarea es de velocidad o de desplazamiento.")
            t.tipo = tipo
        return _tarea_dict(t)


def borrar_tarea(username: str, tarea_id: int) -> None:
    with db_session:
        _tarea_propia(username, tarea_id).borrada = True


def guardar_dia(username: str, fecha: date, marcas: list[dict], parcial: bool = False) -> dict:
    """Guarda la daily de un día. Todas las tareas que vencían ese día tienen que venir con
    estado, y las que no se hicieron (o no aplican) con motivo.

    `parcial`: lo que se va marcando, guardado a medida que se toca (un refresco no lo
    pierde). No pide que esté todo ni el motivo, y no cierra el día: la daily cuenta como
    guardada recién con "Guardar daily".

    Un día que todavía no llegó también se puede marcar, para adelantar: la tarea del
    viernes que se hizo el lunes. Ahí vale solo "hecha" o "no aplica", no hace falta
    marcar todo y no cuenta como la daily de ese día: esa se guarda cuando llega."""
    h = hoy()
    adelanto = fecha > h
    if adelanto and lunes_de(fecha) > lunes_de(h) + timedelta(days=7):
        raise HTTPException(status_code=400, detail="Solo se adelanta esta semana o la que viene.")
    semana = lunes_de(fecha)
    dia = fecha.weekday()
    por_id = {}
    for m in marcas:
        estado = m.get("estado")
        if estado is not None and estado not in ESTADOS:
            raise HTTPException(status_code=400, detail="Estado inválido.")
        if adelanto and estado in ("no", "pasada"):
            raise HTTPException(status_code=400, detail="Ese día todavía no llegó: se puede marcar hecha o que no aplica.")
        por_id[int(m["tarea_id"])] = (estado, (m.get("motivo") or "").strip() or None)
    with db_session:
        _sincronizar_semana(username, semana)
        tareas = {t.id: t for t in _tareas(username, semana)}
        faltan = []
        for t in tareas.values():
            if not _vence(t, dia):
                continue
            estado, motivo = por_id.get(t.id, (None, None))
            if estado is None:
                if not adelanto:
                    faltan.append(t.texto)
            elif estado not in ("hecha", "pasada") and not motivo:
                faltan.append(f"{t.texto} (falta el motivo)")
        if faltan and not parcial:
            raise HTTPException(status_code=400, detail="Falta marcar: " + "; ".join(faltan[:4]) + (" …" if len(faltan) > 4 else ""))
        for tid, (estado, motivo) in por_id.items():
            t = tareas.get(tid)
            if t is None:
                raise HTTPException(status_code=400, detail="Una de las tareas no es de esta semana.")
            if estado == "pasada" and not se_puede_pasar(t):
                raise HTTPException(status_code=400, detail=f"«{t.texto}» no es de un día: no hay a dónde pasarla.")
            if estado and estado not in ("hecha", "pasada") and not motivo and not parcial:
                raise HTTPException(status_code=400, detail=f"«{t.texto}»: falta el motivo.")
            previa = MarcaDaily.get(tarea=t, fecha=fecha)
            if previa and previa.estado == "pasada" and estado != "pasada":
                _deshacer_pasada(t)
            if estado == "pasada":
                _pasar_a_manana(t, fecha)
            if estado is None:
                if previa:
                    previa.delete()
                continue
            motivo = motivo if estado not in ("hecha", "pasada") else None
            if previa:
                previa.estado, previa.motivo, previa.marcado_at = estado, motivo, ahora()
            else:
                MarcaDaily(tarea=t, fecha=fecha, estado=estado, motivo=motivo, marcado_at=ahora())
        c = CierreDaily.get(usuario=username, fecha=fecha)
        if adelanto or parcial:
            pass  # lo adelantado o a medio marcar no es la daily de ese día
        elif c is None:
            CierreDaily(usuario=username, fecha=fecha, guardado_at=ahora(), actualizado_at=ahora(), a_tiempo=fecha == h)
        else:
            c.actualizado_at = ahora()
    return ver_semana(username, semana)


# --------------------------------------------------------------- Backbone


def _corte(semana: date) -> int:
    """Hasta qué día de la semana se cuenta: la semana pasada entera, la actual hasta hoy."""
    h = hoy()
    if semana > h or semana < INICIO:
        return -1
    if semana + timedelta(days=6) < h:
        return 6
    return min(h.weekday(), 6)


def _resumen_persona(u: Usuario, semana: date, corte: int) -> dict:
    tareas = _tareas(u.username, semana)
    cierres = _cierres(u.username, semana)
    marcas = {t.id: {m.fecha: m for m in t.marcas} for t in tareas}
    due = done = 0
    faltas, no_aplica = [], []
    for d in range(corte + 1):
        f = semana + timedelta(days=d)
        vencen = [t for t in tareas if _vence(t, d)]
        # El fin de semana cuenta solo si alguien se puso tareas: un sábado sin nada no es
        # una daily que falta, es un día libre, y marcarlo en rojo todas las semanas sería
        # pedirle a todo el equipo que trabaje los fines de semana.
        if d >= 5 and not vencen:
            continue
        if f not in cierres:
            faltas.append({"fecha": f.isoformat(), "dia": d, "texto": "No guardó la daily", "motivo": None, "sin_daily": True})
        for t in vencen:
            m = marcas[t.id].get(f)
            if m and m.estado == "no_aplica":
                no_aplica.append({"fecha": f.isoformat(), "dia": d, "texto": t.texto, "motivo": m.motivo})
                continue
            due += 1
            if m and m.estado == "hecha":
                done += 1
            elif m and m.estado == "no":
                faltas.append({"fecha": f.isoformat(), "dia": d, "texto": t.texto, "motivo": m.motivo, "sin_daily": False})
            elif m and m.estado == "pasada":
                faltas.append({"fecha": f.isoformat(), "dia": d, "texto": t.texto,
                               "motivo": f"La pasó al {DIAS[(d + 1) % 7]}", "sin_daily": False})
    for t in tareas:
        if _abierta(t) and t.frecuencia == "semanal":
            hecha = any(m.estado == "hecha" for m in marcas[t.id].values())
            if hecha:
                due += 1
                done += 1
            elif corte == 6:
                due += 1
                faltas.append({"fecha": None, "dia": None, "texto": t.texto, "motivo": "Quedó abierta toda la semana", "sin_daily": False})
    dias = []
    for d in range(7):
        f = semana + timedelta(days=d)
        c = cierres.get(f)
        # Guardada es guardada, a la hora que sea: "cargada tarde" no le servía a nadie (Franco, 23-10-2026).
        # Un finde sin tareas no es "falta": queda "libre", que no pinta nada en el tablero.
        libre = d >= 5 and not any(_vence(t, d) for t in tareas) and f not in cierres
        estado = "futuro" if d > corte else "libre" if libre else ("ok" if c else "falta")
        dias.append({"fecha": f.isoformat(), "estado": estado, "hora": c.guardado_at.strftime("%H:%M") if c else None})
    despl = []
    for t in tareas:
        if t.tipo != "desplazamiento":
            continue
        hecha = next((f for f, m in marcas[t.id].items() if m.estado == "hecha"), None)
        despl.append({"texto": t.texto, "hecha": hecha.isoformat() if hecha else None})
    return {
        **_persona(u),
        "pct": round(done / due * 100) if due else None,
        "dias": dias,
        "faltas": faltas,
        "no_aplica": no_aplica,
        "desplazamiento": despl,
        # La semana entera, tarea por tarea y día por día: es el detalle de Backbone.
        "tareas": [{
            "texto": t.texto, "tipo": t.tipo, "origen": t.origen, "frecuencia": t.frecuencia,
            "dia": t.dia, "destinatario": t.destinatario,
            "hasta_dia": (t.hasta - t.semana).days if t.hasta else None,
            "marcas": {f.isoformat(): {"estado": m.estado, "motivo": m.motivo} for f, m in marcas[t.id].items()},
        } for t in tareas],
    }


def _entregas(gente: list[Usuario], semana: date, corte: int) -> list[dict]:
    out = []
    for u in gente:
        for t in _tareas(u.username, semana):
            if not t.destinatario:
                continue
            marcas = {m.fecha: m for m in t.marcas}
            if _abierta(t):
                hecha = next((m for m in marcas.values() if m.estado == "hecha"), None)
                estado = "ok" if hecha else ("alert" if corte == 6 else "off")
                nota = "Entregada" if hecha else ("No se entregó en la semana" if corte == 6 else "Abierta en la semana")
            else:
                dias = [d for d in range(corte + 1) if _vence(t, d)]
                due = [d for d in dias if not (marcas.get(semana + timedelta(days=d)) and marcas[semana + timedelta(days=d)].estado == "no_aplica")]
                ok = [d for d in due if marcas.get(semana + timedelta(days=d)) and marcas[semana + timedelta(days=d)].estado == "hecha"]
                if not dias:
                    estado, nota = "off", f"Vence el {DIAS[t.dia]}" if t.dia is not None else "Pendiente"
                elif not due:
                    estado, nota = "off", "No aplicó"
                elif len(ok) == len(due):
                    estado, nota = "ok", "Entregada" if t.frecuencia != "diaria" else f"{len(ok)} de {len(due)} días"
                elif ok:
                    estado, nota = "warn", f"{len(ok)} de {len(due)} días"
                else:
                    m = marcas.get(semana + timedelta(days=due[0]))
                    estado, nota = ("warn", "Pasada al día siguiente") if m and m.estado == "pasada" else (
                        "alert", f"No se hizo: {m.motivo}" if m and m.motivo else "Sin marcar en la daily")
            out.append({"id": t.id, "de": u.username, "a": t.destinatario, "texto": t.texto, "estado": estado, "nota": nota})
    return out


def backbone(semana: date | None) -> dict:
    # Sin semana pedida: la que se está trabajando, o la que viene si es fin de semana.
    semana = lunes_de(semana or semana_por_defecto())
    corte = _corte(semana)
    with db_session:
        gente = sorted(Usuario.select(lambda u: u.area is not None and u.baja is None), key=lambda u: (u.orden, u.username))
        for u in gente:
            if u.daily:
                _sincronizar_semana(u.username, semana)
    with db_session:
        gente = sorted(Usuario.select(lambda u: u.area is not None and u.baja is None), key=lambda u: (u.orden, u.username))
        personas = [_resumen_persona(u, semana, corte) if u.daily else {**_persona(u), "pct": None}
                    for u in gente]
        conDaily = [u for u in gente if u.daily]
        return {
            "semana": semana.isoformat(),
            "hoy": hoy().isoformat(),
            "corte": corte,
            "inicio": INICIO.isoformat(),
            "personas": personas,
            "entregas": _entregas(conDaily, semana, corte),
            "motivos": True,
        }


def sin_motivos(datos: dict) -> dict:
    """Backbone para quien no es Juan: el porqué de cada "no la hice" es solo de Juan
    (Franco, 19-10-2026). Se ve qué faltó, no la explicación."""
    for p in datos.get("personas", []):
        for clave in ("faltas", "no_aplica"):
            for f in p.get(clave) or []:
                if not f.get("sin_daily") and f.get("fecha"):
                    f["motivo"] = None
        for t in p.get("tareas") or []:
            for m in (t.get("marcas") or {}).values():
                m["motivo"] = None
    for e in datos.get("entregas", []):
        if (e.get("nota") or "").startswith("No se hizo:"):
            e["nota"] = "No se hizo"
    datos["motivos"] = False
    return datos


# --------------------------------------------------------------- Theo


def theo(fecha: date | None) -> dict:
    """Lo que manda Theo a las 23:00. El mensaje lo arma el código: Theo lo copia tal cual."""
    fecha = fecha or hoy()
    if fecha.weekday() >= 5:
        return {"habil": False, "fecha": fecha.isoformat(), "personas": [], "mensaje": None}
    with db_session:
        gente = sorted(Usuario.select(lambda u: u.daily and u.baja is None), key=lambda u: (u.orden, u.username))
        hechos = {c.usuario for c in CierreDaily.select(lambda c: c.fecha == fecha)}
        personas = [{"nombre": u.nombre or u.username, "completada": u.username in hechos, "whatsapp": u.whatsapp}
                    for u in gente]
    lineas = [f"{p['nombre']} {'✅' if p['completada'] else '❌'}" for p in personas]
    mensaje = f"Daily completada · {DIAS[fecha.weekday()]} {fecha.strftime('%d/%m')}\n\n" + "\n".join(lineas)
    return {"habil": True, "fecha": fecha.isoformat(), "personas": personas, "mensaje": mensaje}
