"""
Las llamadas de ventas, como registro propio de ATV Ops.

Antes la llamada no existía: la vista la re-armaba en cada carga cruzando la tabla `lead`
del CRM de atv-mkt con los eventos de Google Calendar, apareándolos por nombre y por
cercanía en el tiempo. Ese cruce adivinaba, y adivinaba distinto según el día: por eso el
calendario duplicaba reuniones, salteaba números de agenda y hacía desaparecer resultados
cuando el sync de atv-mkt le cambiaba la fecha a un lead.

Ahora el cruce se resuelve UNA vez, al sincronizar, y lo que queda escrito es lo que se
muestra. La identidad de la llamada es el id del evento de Google Calendar; si no tiene,
`lead:<id del CRM>`; si se cargó a mano, el id con el que nació.

Lo que carga el equipo —resultado, programa, cash, nota— no se pisa nunca: el sync solo
completa lo que todavía está vacío.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, time, timedelta

from src.services.transcripts_services import AR_TZ

logger = logging.getLogger("atv_ops.llamadas")

# Cada cuánto se sincroniza solo. El calendario cambia poco y cada corrida le pega a
# Google y al CRM: diez minutos alcanza para que una reunión nueva aparezca enseguida.
CADA_SEGUNDOS = 600
# Cuánto mira cada corrida: lo que ya pasó no se toca solo, pero una reprogramación
# puede mover una reunión de la semana pasada.
DIAS_ATRAS = 45
DIAS_ADELANTE = 90

_lock = threading.Lock()
_sincronizando = False


def _hora_local(v):
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    return v


def _clave(fila: dict) -> str:
    """La identidad de la llamada, estable entre corridas."""
    evento = str(fila.get("eventoId") or "").strip()
    if evento:
        return evento
    ident = fila.get("id")
    if isinstance(ident, int):
        return f"lead:{ident}"
    return str(ident)


# Lo que el calendario sabe mejor que nadie y por eso manda siempre, incluso vacío: la
# reunión se movió, se le sacó el link, dejó de ser una segunda. El resto de la ficha solo
# se completa —ver el bucle de actualización—, porque su fuente ya no existe.
SIEMPRE_DEL_CALENDARIO = frozenset({"inicio_at", "segunda", "titulo", "url", "sincronizado_at"})


# ------------------------------------------------------------------ escritura

def sincronizar(desde: date | None = None, hasta: date | None = None) -> dict:
    """Trae las llamadas de las fuentes y las deja escritas en la base de ATV Ops.

    Se puede correr las veces que haga falta: cada llamada entra una sola vez, y lo que
    el equipo cargó acá queda como está.
    """
    from pony.orm import db_session

    from src.models import ReunionCrm
    from src.services import ventas_services as ventas

    hoy = datetime.now(AR_TZ).date()
    desde = desde or hoy - timedelta(days=DIAS_ATRAS)
    hasta = hasta or hoy + timedelta(days=DIAS_ADELANTE)

    filas = ventas._armar_desde_las_fuentes(desde, hasta)
    ahora = datetime.utcnow()
    nuevas = actualizadas = 0

    with db_session:
        todas = list(ReunionCrm.select())
        guardadas = {r.evento_id: r for r in todas}
        # La misma llamada puede haber entrado antes con otra clave: cargada a mano
        # ("ops:"/"manual:") o sin evento del calendario ("lead:"). Si después aparece su
        # evento de Google hay que reusar esa fila, no crear una segunda.
        sin_evento = {r.lead_id: r for r in todas
                      if r.lead_id and r.evento_id.startswith(("lead:", "ops:", "manual:"))}
        for f in filas:
            if f.get("duplicada"):
                continue
            clave = _clave(f)
            if not clave:
                continue
            lead = f["id"] if isinstance(f.get("id"), int) else 0
            fila = guardadas.get(clave) or (sin_evento.get(lead) if lead else None)
            ficha = {
                "prospecto": str(f.get("nombre") or "")[:200],
                "inicio_at": _hora_local(f.get("call")),
                "email": (f.get("email") or "")[:200] or None,
                "telefono": (f.get("telefono") or "")[:80] or None,
                "ig": (f.get("ig") or "")[:120] or None,
                "setter": (f.get("setter") or "")[:120] or None,
                "origen": (f.get("origen") or "")[:120] or None,
                "calificacion": (f.get("calificacion") or "")[:120] or None,
                "segunda": bool(f.get("segunda")),
                "titulo": (f.get("notas") or "")[:300] or None,
                "url": (f.get("url") or "")[:400] or None,
                "link_llamada": (f.get("link_llamada") or "")[:400] or None,
                "agendo_at": _hora_local(f.get("agendo")),
                "agendo_en": (f.get("agendo_en") or "")[:120] or None,
                "ingresos_rango": (f.get("ingresos_rango") or "")[:120] or None,
                "vino_de_ads": bool(f.get("vino_de_ads")),
                "lead_creado_at": _hora_local(f.get("created_at")),
                "sincronizado_at": ahora,
            }
            if fila is None:
                lead_id = lead
                fuente = ("crm" if lead_id and not f.get("eventoId")
                          else "manual" if str(f.get("id") or "").startswith("ops:") else "calendario")
                fila = ReunionCrm(
                    evento_id=clave, lead_id=lead_id, fuente=fuente,
                    # El resultado del CRM entra solo al crearla: después manda lo de acá.
                    resultado=(f.get("resultado") or "").strip(),
                    closer=(f.get("closer") or "").strip(),
                    programa=(f.get("programa_ofrecido") or "").strip(),
                    cash_usd=float(f.get("pago") or 0), saldo_usd=float(f.get("debe") or 0),
                    nota=(f.get("closer_report") or "").strip(),
                    **ficha,
                )
                guardadas[clave] = fila
                nuevas += 1
                continue

            # Ya existe: se actualiza la ficha, nunca lo que cargó el equipo.
            if fila.evento_id != clave and not clave.startswith(("lead:", "ops:", "manual:")):
                # Recién ahora se supo cuál es su evento en Google.
                fila.evento_id = clave
                guardadas[clave] = fila
                sin_evento.pop(lead, None)
            # Un dato que ya está no se reemplaza por uno vacío. Mientras la ficha venía
            # del CRM esto daba igual —cada corrida traía todo de nuevo—, pero el
            # calendario no sabe el origen ni la facturación: pisar con vacío borraba lo
            # que el CRM había dejado y las agendas de Ads aparecían como orgánicas.
            # El nombre que corrigió una persona en el editor no lo pisa el título de Google
            # (Fathom también escribe actualizado_por, pero no toca el nombre).
            nombre_propio = bool((fila.actualizado_por or "").strip()) and fila.actualizado_por != "fathom"
            for campo, valor in ficha.items():
                if campo == "prospecto" and nombre_propio and (fila.prospecto or "").strip():
                    continue
                if campo in SIEMPRE_DEL_CALENDARIO or valor not in (None, "", 0, False):
                    setattr(fila, campo, valor)
            if not fila.lead_id and lead:
                # Recién ahora se supo a qué llamada del CRM corresponde.
                fila.lead_id = lead
            if not (fila.resultado or "").strip() and (f.get("resultado") or "").strip():
                fila.resultado = f["resultado"].strip()
            if not (fila.closer or "").strip() and (f.get("closer") or "").strip():
                fila.closer = f["closer"].strip()
            actualizadas += 1

    logger.info("Llamadas sincronizadas del %s al %s: %s nuevas, %s actualizadas",
                desde, hasta, nuevas, actualizadas)
    return {"desde": desde.isoformat(), "hasta": hasta.isoformat(),
            "nuevas": nuevas, "actualizadas": actualizadas, "total": len(filas)}


# ------------------------------------------------------------------ lectura

def cuando(r):
    """Cuándo cuenta la llamada: la fecha a la que se movió, o la del calendario.

    Es el único lugar que lo decide. Todo lo que muestra o cuenta llamadas pasa por acá
    —el calendario, el embudo, la tabla semanal, las métricas del mes—, así que mover una
    llamada la mueve en todos lados a la vez y no hay forma de que dos vistas discrepen.
    """
    return r.movida_at or r.inicio_at


def _plan_de_fathom(r) -> str:
    """El programa que Fathom escuchó ofrecer en la llamada (el `plan` del reporte de la IA)."""
    try:
        return str((json.loads(getattr(r, "reporte_ia", None) or "{}") or {}).get("plan") or "").strip()
    except (TypeError, ValueError):
        return ""


def _a_dict(r) -> dict:
    """La llamada con el mismo shape que antes armaba el cruce en vivo."""
    # Cada llamada se nombra por su propia fila. Las que entraron cuando Ops leía el CRM de
    # atv-mkt traen el número de lead de allá, y antes ese número era su id: un prospecto
    # con dos reuniones tenía las dos con el mismo, y lo que se cargaba en la segunda caía
    # en la primera. atv-mkt ya no tiene nada que ver con Ops; su número no identifica nada.
    if r.lead_id or r.fuente == "manual" or r.evento_id.startswith("ops:"):
        ident = f"ops:{r.id}"
    else:
        ident = f"cal:{r.evento_id}"
    resultado = (r.resultado or "").strip().lower()
    return {
        "id": ident,
        "nombre": r.prospecto or "Sin nombre",
        "email": r.email or "", "telefono": r.telefono or "", "ig": r.ig or "",
        "origen": r.origen or "", "closer": (r.closer or "").strip(), "setter": r.setter or "",
        "closer2": (getattr(r, "closer2", None) or "").strip(),
        "call": cuando(r), "agendo": r.agendo_at, "agendo_en": r.agendo_en or "",
        # Para que la tarjeta pueda decir que no está donde la puso el calendario.
        "movida": bool(r.movida_at),
        "fechaOriginal": r.inicio_at,
        "pago": r.cash_usd or 0.0, "debe": r.saldo_usd or 0.0,
        "ingresos_rango": r.ingresos_rango or "", "programa_ofrecido": (r.programa or "").strip(),
        "programa_propuesto": (r.programa_propuesto or "").strip(),
        "plan_fathom": _plan_de_fathom(r),
        "vino_de_ads": bool(r.vino_de_ads), "notas": r.titulo or "",
        "created_at": r.lead_creado_at, "closer_report": (r.nota or "").strip(),
        "link_llamada": r.link_llamada or "",
        "fathom_url": (r.fathom_url or "").strip(),
        "resultado": "descartada" if r.descartada else resultado,
        "calificacion": (r.calificacion or "").strip().lower(),
        "eventoId": r.evento_id if not r.evento_id.startswith(("lead:", "ops:")) else "",
        "segunda": bool(r.segunda), "url": r.url,
        # Una seña que ya terminó de cerrar en otro mes: la ficha lo muestra en vez de
        # volver a ofrecer el botón de cerrar.
        "cierreMes": r.cierre_mes or "", "cierreCashUsd": round(float(r.cierre_cash_usd or 0), 2),
        # Sigue significando lo mismo: la reunión está en el calendario y nadie cargó
        # todavía qué pasó con ella.
        "soloCalendario": bool(r.fuente == "calendario" and not r.lead_id and not resultado),
    }


def listar(desde: date, hasta: date) -> list[dict]:
    """Las llamadas del período, de la base de ATV Ops."""
    from pony.orm import db_session

    from src.models import ReunionCrm

    from src.db import DB_SCHEMA, ES_POSTGRES

    inicio, fin = datetime.combine(desde, time.min), datetime.combine(hasta, time.min)
    tabla = f'"{DB_SCHEMA}"."reuniones_crm"' if ES_POSTGRES else '"ReunionCrm"'
    with db_session:
        # El período lo recorta la base. Esta lista la piden el embudo, la tabla semanal,
        # el calendario y las métricas del mes —cuatro veces por carga de Ventas—, así que
        # traer la tabla entera cada vez y descartar en Python era el grueso del tiempo de
        # la pantalla: 8.000 filas materializadas por Pony para usar 150.
        #
        # Se filtra por la fecha efectiva —COALESCE— y no por `inicio_at`: una llamada
        # arrastrada a otro día tiene que aparecer en el mes al que se movió, no en el
        # que decía el calendario.
        return [_a_dict(r) for r in ReunionCrm.select_by_sql(
            f'SELECT * FROM {tabla}'
            f' WHERE "es_venta" = $True'
            f'   AND COALESCE("movida_at", "inicio_at") >= $inicio'
            f'   AND COALESCE("movida_at", "inicio_at") < $fin'
        )]


def hay_datos() -> bool:
    """Si todavía no se sincronizó nunca, la vista sigue armando en vivo."""
    from pony.orm import db_session

    from src.models import ReunionCrm

    try:
        with db_session:
            return any(r.sincronizado_at is not None for r in list(ReunionCrm.select()))
    except Exception as e:  # noqa: BLE001
        logger.warning("No se pudo leer el estado de las llamadas: %s", str(e)[:160])
        return False


# ------------------------------------------------------------------ el reloj

def iniciar_scheduler(stop: threading.Event) -> None:
    """Sincroniza al arrancar y cada diez minutos."""
    global _sincronizando

    while not stop.is_set():
        try:
            with _lock:
                if _sincronizando:
                    stop.wait(CADA_SEGUNDOS)
                    continue
                _sincronizando = True
            try:
                sincronizar()
            finally:
                with _lock:
                    _sincronizando = False
        except Exception as e:  # noqa: BLE001
            logger.warning("No se pudieron sincronizar las llamadas: %s", str(e)[:200])
        stop.wait(CADA_SEGUNDOS)


def marcar_llamada_de(agendas: list[dict]) -> None:
    """Le pone a cada agenda del Typeform la llamada que reservó, si la reservó.

    Completar el formulario del CTA y reservar la llamada son dos pasos distintos, y
    entre medio se cae gente: del webinar del 28-09-2026, 36 completaron y 7 reservaron.
    Sin este cruce el tablero diría "36 agendas" y nadie iría a buscar a los otros 29.

    **Solo cuentan las llamadas posteriores al formulario.** Cruzando por nombre a secas
    aparecían dos reuniones de junio y agosto: gente que ya había hablado con el equipo
    antes y volvió al webinar. Una llamada de hace tres meses no la agendó este CTA.

    Cruza por email, que es la llave confiable, y cae al nombre cuando la reunión se
    cargó sin mail. Modifica la lista en el lugar: es una anotación sobre lo que ya se
    leyó, no otra consulta.
    """
    if not agendas:
        return
    from pony.orm import db_session

    from src.db import DB_SCHEMA, ES_POSTGRES, db

    tabla = f'"{DB_SCHEMA}"."reuniones_crm"' if ES_POSTGRES else '"ReunionCrm"'
    with db_session:
        filas = db.select(
            "SELECT lower(coalesce(\"email\", '')), lower(coalesce(\"prospecto\", '')), "
            f'"inicio_at" FROM {tabla} WHERE "descartada" IS NOT TRUE AND "inicio_at" IS NOT NULL'
        )

    # Todas las llamadas de cada persona, no solo la primera: hay que quedarse con la
    # primera POSTERIOR al formulario, y cuál es eso depende de cada agenda.
    por_email: dict[str, list] = {}
    por_nombre: dict[str, list] = {}
    for email, nombre, inicio in filas:
        cuando = inicio.isoformat() if hasattr(inicio, "isoformat") else str(inicio)
        if email:
            por_email.setdefault(email, []).append(cuando)
        if nombre:
            por_nombre.setdefault(nombre, []).append(cuando)

    for a in agendas:
        email = (a.get("email") or "").strip().lower()
        nombre = (a.get("nombre") or "").strip().lower()
        candidatas = por_email.get(email) or (por_nombre.get(nombre) if nombre else None) or []
        # El formulario viene en ISO con Z; las reuniones en hora local sin zona. Se
        # comparan los primeros diez caracteres —la fecha— que es lo único que hace
        # falta para descartar una llamada de hace tres meses.
        desde = str(a.get("agendoAt") or "")[:10]
        posteriores = sorted(c for c in candidatas if not desde or c[:10] >= desde)
        a["llamadaAt"] = posteriores[0] if posteriores else None


def llamadas_sin_formulario(agendas: list[dict], desde: str) -> list[dict]:
    """Llamadas reservadas desde el webinar que no salieron del formulario del CTA.

    Del 28-09-2026: ocho llamadas y solo cinco venían del Typeform. Las otras tres
    entraron al Calendly por otro lado o reservaron con un mail distinto al que
    pusieron en el formulario.

    No se suman a "agendaron" porque no se puede afirmar que las trajo el webinar
    —también pueden venir de un DM o del orgánico de esa semana— pero esconderlas haría
    parecer que el CTA es el único camino, y no lo es. Van aparte para que alguien mire
    y decida.
    """
    from pony.orm import db_session

    from src.db import DB_SCHEMA, ES_POSTGRES, db

    conocidos_mail = {(a.get("email") or "").strip().lower() for a in agendas if a.get("email")}
    conocidos_nombre = {(a.get("nombre") or "").strip().lower() for a in agendas if a.get("nombre")}

    tabla = f'"{DB_SCHEMA}"."reuniones_crm"' if ES_POSTGRES else '"ReunionCrm"'
    with db_session:
        filas = db.select(
            'SELECT "prospecto", "email", "inicio_at" '
            f'FROM {tabla} WHERE "descartada" IS NOT TRUE AND "inicio_at" IS NOT NULL'
        )

    sueltas: dict[str, dict] = {}
    for prospecto, email, inicio in filas:
        cuando = inicio.isoformat() if hasattr(inicio, "isoformat") else str(inicio)
        if cuando[:10] < desde[:10]:
            continue
        mail = (email or "").strip().lower()
        nombre = (prospecto or "").strip().lower()
        if mail in conocidos_mail or nombre in conocidos_nombre:
            continue
        # Reuniones internas del equipo: no son llamadas de venta.
        if not mail:
            continue
        llave = mail
        if llave not in sueltas or cuando < sueltas[llave]["llamadaAt"]:
            sueltas[llave] = {"nombre": prospecto, "email": email, "llamadaAt": cuando}
    return sorted(sueltas.values(), key=lambda x: x["llamadaAt"])


def agendas_desde(desde: str) -> list[dict]:
    """Todas las llamadas reservadas desde una fecha, una por persona.

    Es lo que hay que contar como "agendaron" del webinar: el equipo saca agenda por
    varios lados —el Typeform del CTA, un DM, el link suelto— y todas terminan en el
    mismo calendario. Contar solo las que vienen del formulario dejaba afuera tres de
    ocho el 28-09-2026.

    Se pide email para separar una llamada de venta de una reunión interna del equipo,
    que en el calendario se ven igual. Y se agrupa por persona: quien reprograma tres
    veces sigue siendo una agenda, no tres.
    """
    from pony.orm import db_session

    from src.db import DB_SCHEMA, ES_POSTGRES, db

    tabla = f'"{DB_SCHEMA}"."reuniones_crm"' if ES_POSTGRES else '"ReunionCrm"'
    with db_session:
        filas = db.select(
            'SELECT "prospecto", "email", "inicio_at" '
            f'FROM {tabla} WHERE "descartada" IS NOT TRUE AND "inicio_at" IS NOT NULL '
            # El calendario de consults: las reuniones que se agendan desde ATV Ops.
            # Sin este filtro entraban las del Google Calendar de cada uno —una llamada
            # de Nick con un cliente se ve igual que una agenda de venta— y la cuenta
            # daba de más.
            "AND coalesce(\"email\", '') <> '' AND \"agendo_en\" = 'ATV Ops'"
        )

    por_persona: dict[str, dict] = {}
    for prospecto, email, inicio in filas:
        cuando = inicio.isoformat() if hasattr(inicio, "isoformat") else str(inicio)
        if cuando[:10] < desde[:10]:
            continue
        llave = (email or "").strip().lower()
        if llave not in por_persona or cuando < por_persona[llave]["llamadaAt"]:
            por_persona[llave] = {"nombre": prospecto, "email": email, "llamadaAt": cuando}
    return sorted(por_persona.values(), key=lambda x: x["llamadaAt"])
