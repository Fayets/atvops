from datetime import date, datetime

from pony.orm import LongStr, Optional, PrimaryKey, Required, Set, composite_key

from src.db import DB_SCHEMA, ES_POSTGRES, db


def _tabla(postgres: str, sqlite: str):
    """En Postgres cada tabla vive en el esquema del sistema; en SQLite local se
    conservan los nombres con los que ya existe la base."""
    return (DB_SCHEMA, postgres) if ES_POSTGRES else sqlite


# Tabla intermedia reunión↔integrante: en SQLite deja el nombre por defecto de Pony.
_TABLA_REUNION_INTEGRANTE = {"table": (DB_SCHEMA, "reunion_integrante")} if ES_POSTGRES else {}


class Usuario(db.Entity):
    _table_ = _tabla("usuarios", "Usuario")

    id = PrimaryKey(int, auto=True)
    username = Required(str, unique=True)
    password_hash = Required(str)
    nombre = Optional(str)
    # closer | setter | operaciones | ventas | marketing | founder | admin
    rol = Required(str, default="operaciones")
    creado_at = Required(datetime, default=datetime.utcnow)
    reuniones = Set("Reunion")
    ideas = Set("Idea")
    # El equipo entra con Google: los mails con los que puede entrar (uno por línea; Mauri
    # tiene dos) y el `sub` de Google que queda atado en el primer ingreso.
    emails = Optional(str, nullable=True)
    google_sub = Optional(str, nullable=True)
    foto_url = Optional(str, nullable=True)
    # El organigrama de Backbone: qué hace, en qué weekly presenta y a quién reporta.
    cargo = Optional(str, nullable=True)
    area = Optional(str, nullable=True)        # ventas | marketing | producto | sistemas | direccion
    jefe = Optional(str, nullable=True)        # username
    daily = Required(bool, default=False)      # si carga daily (Juan no)
    orden = Required(int, default=0)
    # Su WhatsApp, solo dígitos con código de país (5493511234567): Theo lo etiqueta en los grupos.
    whatsapp = Optional(str, nullable=True)
    # El día que dejó ATV. No se borra: las semanas que cargó se siguen viendo en Backbone,
    # pero no aparece más en el organigrama, en la daily de Theo ni puede entrar.
    baja = Optional(date, nullable=True)


class Integrante(db.Entity):
    _table_ = _tabla("integrantes", "Integrante")

    id = PrimaryKey(int, auto=True)
    nombre = Required(str)
    foto = Optional(str)
    activo = Required(bool, default=True)
    reuniones = Set("Reunion")


class Reunion(db.Entity):
    _table_ = _tabla("reuniones", "Reunion")

    id = PrimaryKey(int, auto=True)
    titulo = Required(str)
    fecha = Required(date)
    hora = Optional(str, default="")
    notas = Optional(str, default="")
    participantes = Set(Integrante, **_TABLA_REUNION_INTEGRANTE)
    # El calendario es de cada usuario: una reunión pertenece a quien la creó.
    usuario = Optional(Usuario)


class Idea(db.Entity):
    _table_ = _tabla("ideas", "Idea")

    id = PrimaryKey(int, auto=True)
    texto = Required(str)
    quien = Required(str)
    fecha_at = Required(date)
    asignada = Optional(str, nullable=True)  # 'Ale' | 'Franco' | None
    estado = Required(str, default="idea")  # idea | tarea | hecha
    creado_at = Required(datetime, default=datetime.utcnow)
    # Las ideas son de cada usuario: nadie ve las de otro.
    usuario = Optional(Usuario)


class AnalisisActivacion(db.Entity):
    """Último análisis de Claude Code sobre un cliente: activación, blocker e
    intención de baja. Una fila por cliente, se actualiza en cada corrida."""

    _table_ = _tabla("analisis_activacion", "AnalisisActivacion")

    id = PrimaryKey(int, auto=True)
    cliente_id = Required(str, unique=True)
    canal_id = Required(str)
    resultado = Required(str)  # JSON del clasificador
    analizado_hasta = Required(int, default=0)  # cantidad de mensajes que vio
    analizado_at = Required(datetime, default=datetime.utcnow)
    modelo = Optional(str)
    tokens_entrada = Required(int, default=0)
    tokens_salida = Required(int, default=0)
    costo_usd = Required(float, default=0.0)
    error = Optional(str, nullable=True)


class AnalisisCorrida(db.Entity):
    """Registro de cada corrida (programada o manual): cuántos clientes,
    cuánto costó, cuánto tardó. Es lo que se mira al mes para decidir."""

    _table_ = _tabla("analisis_corridas", "AnalisisCorrida")

    id = PrimaryKey(int, auto=True)
    ejecutado_at = Required(datetime, default=datetime.utcnow)
    origen = Required(str, default="programado")  # programado | manual
    clientes_analizados = Required(int, default=0)
    clientes_omitidos = Required(int, default=0)
    errores = Required(int, default=0)
    tokens_entrada = Required(int, default=0)
    tokens_salida = Required(int, default=0)
    costo_usd = Required(float, default=0.0)
    duracion_s = Required(float, default=0.0)
    detalle = Optional(str, nullable=True)


class RondaPendientes(db.Entity):
    """Una ronda de revisión (09, 13, 16, 19 AR): la foto de quién debía
    respuesta, con etiquetas de Claude, y qué se resolvió desde la anterior."""

    _table_ = _tabla("rondas_pendientes", "RondaPendientes")

    id = PrimaryKey(int, auto=True)
    ejecutado_at = Required(datetime, default=datetime.utcnow)
    origen = Required(str, default="programada")  # programada | manual
    pendientes = Required(str)  # JSON
    resueltos = Required(str, default="[]")  # JSON
    etiquetados = Required(int, default=0)
    tokens_entrada = Required(int, default=0)
    tokens_salida = Required(int, default=0)
    costo_usd = Required(float, default=0.0)
    error = Optional(str, nullable=True)


class PedidoAbierto(db.Entity):
    """Un pedido del cliente (consulta, entregable, agenda…) desde que lo pide
    hasta que se resuelve de verdad. Lo mantiene Claude ronda a ronda leyendo
    solo los mensajes nuevos de cada canal."""

    _table_ = _tabla("pedidos_abiertos", "PedidoAbierto")

    id = PrimaryKey(int, auto=True)
    cliente_id = Required(str)
    canal_id = Required(str)
    tipo = Required(str)          # consulta | entregable | agenda | feedback | seguimiento | problema
    tema = Required(str)
    estado = Required(str, default="esperando_equipo")  # esperando_equipo | en_proceso | esperando_cliente | resuelto
    responsable = Optional(str)
    creado_at = Required(datetime)          # fecha del mensaje del cliente que lo abrió
    actualizado_at = Required(datetime)
    resuelto_at = Optional(datetime)
    nota = Optional(str)
    clave_ia = Optional(str)      # id que usa Claude entre rondas para el mismo pedido


class LedgerCanal(db.Entity):
    """Hasta qué mensaje de cada canal se leyó para el registro de pedidos."""

    _table_ = _tabla("ledger_canales", "LedgerCanal")

    id = PrimaryKey(int, auto=True)
    canal_id = Required(str, unique=True)
    analizado_hasta = Required(int, default=0)
    actualizado_at = Required(datetime)


class UpdateConfirmado(db.Entity):
    """El texto del update tal como lo confirmó el CSM (editado a mano si hizo falta)."""

    _table_ = _tabla("updates_confirmados", "UpdateConfirmado")

    id = PrimaryKey(int, auto=True)
    texto = Required(str)
    confirmado_por = Required(str)
    confirmado_at = Required(datetime, default=datetime.utcnow)
    ronda_id = Optional(int)


class FichaCliente(db.Entity):
    """Ficha viva del cliente que mantiene Claude ronda a ronda: fase, en qué está,
    resultados, riesgo y próximos pasos. Las vistas leen esto en vez de releer transcripts."""

    _table_ = _tabla("fichas_clientes", "FichaCliente")

    id = PrimaryKey(int, auto=True)
    cliente_id = Required(str, unique=True)
    canal_id = Required(str)
    fase = Optional(str)
    fase_motivo = Optional(str)
    resumen = Optional(str)
    proximos_pasos = Optional(str)     # JSON list
    riesgo = Optional(str)             # bajo | medio | alto
    riesgo_motivo = Optional(str)
    intencion_baja = Required(bool, default=False)
    intencion_baja_extracto = Optional(str)
    wins = Optional(str)               # JSON list [{fecha, tipo, descripcion}]
    upsell = Required(bool, default=False)
    upsell_motivo = Optional(str)
    actualizado_at = Required(datetime)
    hasta = Required(int, default=0)


class DatosCliente(db.Entity):
    """Lo que el sistema NO puede deducir del canal: objetivo, ICP, contacto y
    la gente del equipo del cliente. Lo carga el CSM una vez y se corrige cuando cambia.
    El contrato y los pagos NO viven acá: son de ATV Clients."""

    _table_ = _tabla("datos_clientes", "DatosCliente")

    id = PrimaryKey(int, auto=True)
    cliente_id = Required(str, unique=True)
    canal_id = Required(str)
    # Objetivo
    objetivo = Optional(str)              # "50k USD en 90 días"
    objetivo_monto_usd = Optional(float)
    objetivo_plazo_dias = Optional(int)
    # ICP del cliente (a quién le vende él)
    nicho = Optional(str)
    ticket_promedio_usd = Optional(float)
    stage = Optional(str)                 # pre_lanzamiento | lanzando | escalando
    # Contacto
    nombre_completo = Optional(str)
    email = Optional(str)
    whatsapp = Optional(str)
    pais = Optional(str)
    zona_horaria = Optional(str)
    linkedin = Optional(str)
    # Equipo del cliente (setters, closers, editores): JSON [{nombre, rol, contacto}]
    equipo = Optional(str)
    notas = Optional(str)
    actualizado_por = Optional(str)
    actualizado_at = Required(datetime)


class EventoCliente(db.Entity):
    """Un hecho con fecha en la vida del cliente. Los escribe Claude en cada ronda
    (hitos, intenciones, cambios de fase, blockers, silencios) y el sistema en los
    cambios que calcula. Es el log que se consulta por tipo, tag, fecha o responsable."""

    _table_ = _tabla("eventos_clientes", "EventoCliente")

    id = PrimaryKey(int, auto=True)
    cliente_id = Required(str)
    canal_id = Required(str)
    fecha = Required(datetime)            # cuándo pasó (no cuándo se registró)
    tipo = Required(str)                  # hito | intencion | cambio_fase | blocker | silencio | riesgo
    titulo = Required(str)
    extracto = Optional(str)              # frase textual del canal
    responsable = Optional(str)
    tags = Optional(str)                  # JSON list del vocabulario del cerebro
    estado = Optional(str)                # abierto | resuelto (para blockers)
    resuelto_at = Optional(datetime)
    fase = Optional(str)                  # fase del cliente cuando pasó
    score = Optional(int)
    clave = Required(str)                 # dedupe: canal|fecha|tipo|titulo normalizado
    fuente = Required(str, default="claude")
    registrado_at = Required(datetime, default=datetime.utcnow)


class ReunionCrm(db.Entity):
    """Una llamada de ventas. Es el registro: existe acá, no se re-arma en cada carga.

    Es la base propia: acá vive el resultado que carga el equipo, y manda sobre lo que
    diga el CRM de atv-mkt. Ese sistema pisa fechas y duplica leads en cada sync, así que
    si el resultado viviera solo allá se perdería. Se sigue escribiendo también en el CRM
    para que atv-mkt muestre lo mismo mientras dure la mudanza, pero lo que se lee en el
    tablero sale de acá.

    Guarda además qué llamada del CRM corresponde a qué reunión del Google Calendar.

    Hace falta porque el CRM guarda una sola fecha por lead y el sync de atv-mkt la
    pisa: una llamada cargada para la reunión del 3 amanece con la fecha del 11, y sin
    esta referencia la del 3 vuelve a verse como si no estuviera cargada y se duplica.
    La referencia vive acá, en la base de ATV Ops, así no se toca el esquema del CRM.
    """

    _table_ = _tabla("reuniones_crm", "ReunionCrm")

    id = PrimaryKey(int, auto=True)
    # La identidad de la llamada. Es el id del evento de Google Calendar cuando existe;
    # si la llamada solo vive en el CRM, `lead:<id>`; si se cargó a mano, `ops:<uuid>`.
    evento_id = Required(str, unique=True)
    lead_id = Required(int, index=True, default=0)   # id en el CRM viejo; 0 = solo de acá
    prospecto = Optional(str)
    inicio_at = Optional(datetime)           # cuándo es la reunión, en hora de Argentina
    # Cuándo ocurrió de verdad, si no fue cuando decía el calendario. Una llamada del
    # sábado que se terminó tomando el viernes se arrastra en el calendario de ATV Ops y
    # queda acá. No se toca el evento de Google: allá sigue siendo cierto que se había
    # agendado para el sábado. `inicio_at` lo pisa el sync en cada corrida; esto no.
    movida_at = Optional(datetime, nullable=True)
    movida_por = Optional(str, nullable=True)
    creado_por = Optional(str)
    creado_at = Required(datetime, default=datetime.utcnow)

    # --- La ficha de la llamada, copiada acá por el sync ---------------------------
    # Antes se leía de las tres fuentes en cada carga de la vista y se apareaba de nuevo
    # cada vez, adivinando por nombre y cercanía. Ahora se resuelve una sola vez, al
    # sincronizar, y lo que queda escrito es lo que se muestra.
    email = Optional(str, nullable=True)
    telefono = Optional(str, nullable=True)
    ig = Optional(str, nullable=True)
    setter = Optional(str, nullable=True)
    origen = Optional(str, nullable=True)
    calificacion = Optional(str, nullable=True)
    # Segunda reunión con el mismo prospecto: cuenta como show pero no como agenda.
    segunda = Required(bool, default=False)
    titulo = Optional(str, nullable=True)            # el título del evento, como está en Google
    url = Optional(str, nullable=True)
    link_llamada = Optional(str, nullable=True)
    agendo_at = Optional(datetime, nullable=True)    # cuándo se agendó
    agendo_en = Optional(str, nullable=True)
    ingresos_rango = Optional(str, nullable=True)
    vino_de_ads = Required(bool, default=False)
    lead_creado_at = Optional(datetime, nullable=True)
    # calendario | crm | manual: de dónde salió la llamada la primera vez.
    fuente = Required(str, default="calendario")
    sincronizado_at = Optional(datetime, nullable=True)
    # Lo que cargó el equipo. Vacío = todavía no se cargó y manda lo que diga el CRM.
    resultado = Optional(str)
    # Una reunión interna (un 1a1, una weekly) no es de venta: se puede ocultar del
    # calendario pero no entra a ninguna métrica ni a la lista de llamadas.
    es_venta = Required(bool, default=True)
    closer = Optional(str)
    # Una llamada que tomaron dos closers: cuenta entera para los dos. La plata no se reparte
    # en el sistema (la define Juan Cruz): el cash queda en el closer principal.
    closer2 = Optional(str, nullable=True)
    programa = Optional(str)
    # El programa que se ofreció en la llamada, haya venta o no (el "Prog. ofrecido" de
    # atv-mkt). `programa` es el que se compró: es el que da precio, saldo y métricas por
    # programa, y por eso una llamada que no es venta lo deja vacío. Este no toca la plata.
    programa_propuesto = Optional(str, nullable=True)
    cash_usd = Optional(float)
    saldo_usd = Optional(float)
    nota = Optional(str)
    descartada = Required(bool, default=False)
    actualizado_por = Optional(str)
    actualizado_at = Optional(datetime)
    # --- Lo que leyó Fathom -------------------------------------------------------
    # Va aparte del resultado que carga el equipo: la IA propone, no pisa. Si el closer
    # ya cargó la llamada, acá queda el reporte al lado para poder compararlos.
    fathom_url = Optional(str, nullable=True)
    # Lo que la IA saca de la transcripción para el reporte de closing. Va en la reunión
    # y no en el reporte: son de la llamada, y sirven igual el mes que viene.
    # Una seña que terminó de cerrar en otro mes. La fila sigue siendo la de la llamada
    # —mismo día, mismo resultado, mismo cash— y esto es lo que entró después: en qué mes
    # se cerró y cuánto. Así el mes de la llamada no cambia cuando el cierre llega tarde.
    cierre_mes = Optional(str, nullable=True, index=True)   # YYYY-MM
    cierre_cash_usd = Required(float, default=0)
    cierre_at = Optional(datetime, nullable=True)
    cierre_por = Optional(str, nullable=True)

    avatar = Optional(str, nullable=True)
    objecion = Optional(str, nullable=True)
    analisis_closing = Optional(LongStr, nullable=True)
    reporte_ia = Optional(LongStr, nullable=True)      # el JSON de campos extraídos
    reporte_mensaje = Optional(LongStr, nullable=True)  # el texto listo para el grupo
    reporte_at = Optional(datetime, nullable=True)
    reporte_enviado_at = Optional(datetime, nullable=True)
    reporte_editado_por = Optional(str, nullable=True)   # vista Theo: quién lo cambió
    reporte_frenado_por = Optional(str, nullable=True)   # vista Theo: no sale al grupo


class PitchSetting(db.Entity):
    """Cada link de agenda que manda el setter, con lo que pasó después.

    Es el registro que Cris llevaba en SetSystem. Vive acá para que cargue en un solo
    lugar: el pitch, si agendó, si vino, si cerró y cuánto entró.

    El estado del pitch y el de la llamada son dos cosas distintas a propósito. Un pitch
    puede quedar sin respuesta —ghosted— y ahí no hay llamada; y una llamada agendada
    puede terminar en show, en ausencia o en cierre. Mezclarlos en un solo campo obliga a
    inventar estados que no existen.
    """

    _table_ = _tabla("pitches_setting", "PitchSetting")

    id = PrimaryKey(int, auto=True)
    externo_id = Optional(str, unique=True, nullable=True)   # el id que traía de SetSystem
    prospecto = Required(str)
    pitch_at = Required(date, index=True)     # cuándo se mandó el link
    setter = Optional(str, index=True, nullable=True)

    canal = Required(str, default="dm")       # dm | phone | hibrido
    origen = Required(str, default="organico")  # organico | ads

    pitch_estado = Required(str, default="pendiente")  # pendiente | booked | ghosted | denied
    agendo_at = Optional(date)                # cuándo agendó
    llamada_at = Optional(date)               # para cuándo quedó la llamada
    reprogramada_at = Optional(date)
    reprogramaciones = Required(int, default=0)

    llamada_estado = Optional(str, index=True, nullable=True)  # scheduled | showed | no_show | cancelled | deposit | closed
    cierre_at = Optional(date)
    seguimientos = Required(int, default=0)
    llamadas = Required(int, default=0)

    valor_usd = Required(float, default=0)    # lo que se vendió
    cash_usd = Required(float, default=0)     # lo que efectivamente entró

    email = Optional(str, nullable=True)
    telefono = Optional(str, nullable=True)
    usuario_ig = Optional(str, nullable=True)
    nota = Optional(str, nullable=True)

    creado_at = Required(datetime, default=datetime.utcnow)
    actualizado_at = Required(datetime, default=datetime.utcnow)
    actualizado_por = Optional(str, nullable=True)
    # Borrar es esconder: un pitch que se borró por error tiene que poder volver.
    borrado_at = Optional(datetime)


class SesionNota(db.Entity):
    """Una llamada o una conversación del setter, grabada, transcripta y resumida.

    Es la Librería de Notes de SetSystem. El audio queda en disco (data/notas), y acá vive
    lo que se saca de él: la transcripción y las notas del prospecto que lee el closer
    antes de entrar a la llamada.

    `proceso` es lo que está pasando ahora con la sesión —transcribiendo, redactando— para
    que la pantalla lo muestre sin quedarse esperando una respuesta larga.
    """

    _table_ = _tabla("sesiones_notas", "SesionNota")

    id = PrimaryKey(int, auto=True)
    externo_id = Optional(str, unique=True, nullable=True)   # el id que traía de SetSystem
    setter = Optional(str, index=True, nullable=True)
    pitch_id = Optional(int, index=True)      # a qué pitch pertenece, si se asignó
    contacto = Optional(str, nullable=True)                  # nombre, mail o usuario del prospecto
    tipo = Required(str, default="call")      # call | dm
    fecha = Required(date, index=True)
    origen = Required(str, default="grabacion")  # grabacion | subida | texto

    audio_path = Optional(str, nullable=True)                # relativo a data/
    audio_mic_path = Optional(str, nullable=True)            # la pista del micrófono cuando se grabó en dos
    duracion_seg = Optional(int)

    transcripcion = Optional(LongStr, nullable=True)
    segmentos = Optional(LongStr, nullable=True)             # JSON [{inicio, fin, texto, hablante?}]
    diarizado = Optional(str, nullable=True)                 # no | pistas
    motor = Optional(str, nullable=True)                     # whisper | pegado
    resumen = Optional(LongStr, nullable=True)               # las notas del prospecto

    proceso = Optional(str, nullable=True)                   # transcribiendo | notas | error
    proceso_error = Optional(str, nullable=True)

    creado_at = Required(datetime, default=datetime.utcnow)
    actualizado_at = Required(datetime, default=datetime.utcnow)
    borrado_at = Optional(datetime)


class DecretoMes(db.Entity):
    """Las metas del mes, decretadas por dirección y válidas para todo el equipo.

    Vivían en el navegador de cada uno, así que lo que cargaba Franco no lo veía nadie: el
    closer y el setter miraban sus números contra metas en cero. Una meta que cada uno ve
    distinta no es una meta.
    """

    _table_ = _tabla("decretos", "DecretoMes")

    id = PrimaryKey(int, auto=True)
    mes = Required(str, unique=True)          # YYYY-MM
    valores = Required(str, default="{}")     # JSON con el decreto entero
    actualizado_por = Optional(str)
    actualizado_at = Required(datetime, default=datetime.utcnow)


class MiembroEquipo(db.Entity):
    """Quién vende: closers y setters, en la base de ATV Ops.

    Reemplaza al `teammember` del CRM viejo, que tiene marcados como activos a gente que
    ya no trabaja acá y cuentas de prueba.

    `alias` existe por un problema real: el mismo closer aparece en el histórico como
    "Nick Xanderz", "Nick Xanders" y "Nick", y sin juntarlos sus números salen partidos en
    tres. Son las grafías con las que se lo escribió, separadas por coma.
    """

    _table_ = _tabla("equipo", "MiembroEquipo")

    id = PrimaryKey(int, auto=True)
    nombre = Required(str, unique=True)
    rol = Required(str, index=True)           # closer | setter: el primero de `roles`
    # Todos sus roles de ventas, separados por coma ("setter,closer"). Llegó en oct-2026
    # cuando Cris, setter, empezó a cerrar: una persona puede ser las dos cosas. Vacío
    # en las filas viejas: ahí vale `rol`.
    roles = Optional(str, nullable=True)
    activo = Required(bool, default=True)
    alias = Optional(str)
    username = Optional(str)                  # su usuario de ATV Ops, si tiene
    creado_at = Required(datetime, default=datetime.utcnow)


class Programa(db.Entity):
    """El catálogo de programas con su precio. Vive acá: el precio lo fija ops en ATV Ops
    y no tiene por qué depender del CRM viejo."""

    _table_ = _tabla("programas", "Programa")

    id = PrimaryKey(int, auto=True)
    nombre = Required(str, unique=True)
    precio_usd = Required(float, default=0.0)
    orden = Required(int, default=0)
    activo = Required(bool, default=True)
    actualizado_por = Optional(str)
    actualizado_at = Required(datetime, default=datetime.utcnow)


class ReporteDia(db.Entity):
    """El reporte diario que carga el setter o el closer. También vive acá."""

    _table_ = _tabla("reportes_dia", "ReporteDia")

    id = PrimaryKey(int, auto=True)
    persona = Required(str, index=True)      # nombre de quien lo carga
    rol = Required(str)                      # setter | closer
    fecha = Required(date, index=True)
    valores = Required(str, default="{}")    # JSON con las métricas del día
    nota = Optional(str)
    actualizado_por = Optional(str)
    actualizado_at = Required(datetime, default=datetime.utcnow)


class ConexionApi(db.Entity):
    """Las credenciales de las plataformas que ATV Ops consulta.

    Se copiaron una vez desde atv-mkt y desde acá se usan: Instagram, ManyChat, YouTube,
    Meta Ads, Google Calendar. Tenerlas propias es lo que permite construir cosas nuevas
    sin depender de que ese sistema siga vivo.
    """

    _table_ = _tabla("conexiones_api", "ConexionApi")

    id = PrimaryKey(int, auto=True)
    plataforma = Required(str, unique=True)
    credenciales = Required(str, default="{}")   # JSON
    origen = Optional(str)                       # de dónde salieron
    actualizado_por = Optional(str)
    actualizado_at = Required(datetime, default=datetime.utcnow)


class PublicacionIg(db.Entity):
    """Lo que se publicó en Instagram, traído de la cuenta con su propio token.

    Reels e historias en la misma tabla: comparten fecha, enlace y métricas, y lo que
    cambia entre uno y otro va en `metricas`. Las historias duran 24 horas en Instagram,
    así que la sincronización cada tres horas es lo que permite conservarlas: una vez
    guardadas acá, la secuencia entera queda.
    """

    _table_ = _tabla("publicaciones_ig", "PublicacionIg")

    id = PrimaryKey(int, auto=True)
    ig_id = Required(str, unique=True)
    tipo = Required(str, index=True)          # reel | historia
    publicado_at = Required(datetime, index=True)
    permalink = Optional(str)
    caption = Optional(str)
    thumbnail = Optional(str)
    keyword = Optional(str, index=True)       # la palabra que dispara el bot
    metricas = Required(str, default="{}")    # JSON: views, reach, replies, saved…
    visto_at = Required(datetime, default=datetime.utcnow)   # cuándo se trajo
    actualizado_at = Required(datetime, default=datetime.utcnow)


class SecuenciaCta(db.Entity):
    """Qué secuencia de historias tenía CTA, marcado a mano.

    Una secuencia es un día de historias. Instagram no dice cuál pedía algo y cuál solo
    mostraba: eso lo sabe el que publicó. Sin esta marca, las respuestas de un día de
    historias sin CTA entraban al contador de chats igual que las de un día con la
    palabra clave, y el embudo arrancaba con un techo inflado.

    Una fila por día marcado. Si no hay fila, esa secuencia no suma.
    """

    _table_ = _tabla("secuencias_cta", "SecuenciaCta")

    id = PrimaryKey(int, auto=True)
    fecha = Required(str, unique=True)        # AAAA-MM-DD, el día de la secuencia
    cta = Required(bool, default=True)
    marcado_por = Optional(str)
    marcado_at = Required(datetime, default=datetime.utcnow)


class ReelSumaChats(db.Entity):
    """Qué reels suman chats al contador manual de Marketing.

    Por ahora el CRM no trae bien cuántos chats abrió cada reel: se marca a mano
    cuáles cuentan y cuántos chats se les atribuyen. Una fila = ese reel suma.
    """

    _table_ = _tabla("reels_suma_chats", "ReelSumaChats")

    id = PrimaryKey(int, auto=True)
    media_id = Required(str, unique=True)     # ig_id del reel
    chats = Required(int, default=0)
    marcado_por = Optional(str)
    marcado_at = Required(datetime, default=datetime.utcnow)


class VideoSumaChats(db.Entity):
    """Qué videos de YouTube suman chats al contador manual de Marketing.

    Misma idea que los reels: YouTube no dice cuántos chats abrió cada video, así que
    se marca a mano. Una fila = ese video suma.
    """

    _table_ = _tabla("videos_suma_chats", "VideoSumaChats")

    id = PrimaryKey(int, auto=True)
    video_id = Required(str, unique=True)     # yt_id del video
    chats = Required(int, default=0)
    marcado_por = Optional(str)
    marcado_at = Required(datetime, default=datetime.utcnow)


class ConversacionIg(db.Entity):
    """Cada vez que alguien abrió una conversación por Instagram, o que se le mandó el link.

    El bot de ManyChat es el que las abre: cuando alguien comenta la palabra de un reel o
    escribe la palabra de la bio, arranca el flujo. Ese flujo avisa acá, así que la
    conversación queda en la base de ATV Ops en el momento en que pasa, sin depender de
    que atv-mkt siga levantado.

    El mismo camino sirve para los links de Calendly que manda el flujo: no hay forma de
    leerlos de los mensajes —Instagram no deja— pero sí de anotar cada envío cuando ocurre.
    """

    _table_ = _tabla("conversaciones_ig", "ConversacionIg")

    id = PrimaryKey(int, auto=True)
    evento = Required(str, index=True)        # conversacion | calendly | respuesta
    at = Required(datetime, index=True)
    ig_usuario = Optional(str, index=True)
    nombre = Optional(str)
    keyword = Optional(str, index=True)
    content_url = Optional(str)
    contacto_id = Optional(str, index=True)
    fuente = Optional(str, index=True)        # instagram | manychat
    payload = Optional(str)                   # el aviso crudo, por si hay que revisarlo


class PublicacionYt(db.Entity):
    """Los videos del canal, traídos con la clave del canal.

    Misma idea que las publicaciones de Instagram y por el mismo motivo: que el mes de
    contenido se pueda mirar sin pedirle nada a atv-mkt. Un video sigue sumando vistas
    durante meses, así que cada pasada refresca las métricas de los que ya están.
    """

    _table_ = _tabla("publicaciones_yt", "PublicacionYt")

    id = PrimaryKey(int, auto=True)
    yt_id = Required(str, unique=True)
    publicado_at = Required(datetime, index=True)
    titulo = Optional(str)
    descripcion = Optional(str)
    url = Optional(str)
    thumbnail = Optional(str)
    duracion_seg = Required(int, default=0)
    metricas = Required(str, default="{}")    # JSON: vistas, likes, comentarios
    visto_at = Required(datetime, default=datetime.utcnow)
    actualizado_at = Required(datetime, default=datetime.utcnow)


class Webinar(db.Entity):
    """Un webinar como entidad propia: configuración, ads y métricas por evento.

    Cada uno es independiente. Duplicar uno anterior hereda landing, Calendly, CTA y
    benchmarks; solo cambia fecha, tema y campañas. Así se escala sin hardcodear.
    """

    _table_ = _tabla("webinars", "Webinar")

    id = PrimaryKey(int, auto=True)
    nombre = Required(str)
    # borrador | configurado | en_vivo | finalizado
    estado = Required(str, default="borrador", index=True)
    fecha_hora = Optional(datetime, index=True, nullable=True)
    tema = Optional(str, nullable=True)              # ángulo / tema del pitch
    # call_funnel | checkout | formulario
    cta_tipo = Required(str, default="call_funnel")
    precio_usd = Required(float, default=0.0)
    landing_url = Optional(str, nullable=True)
    thank_you_url = Optional(str, nullable=True)
    calendly_url = Optional(str, nullable=True)
    whatsapp_grupo = Optional(str, nullable=True)
    # Id numérico del webinar en Zoom. Es lo que ata este evento con su reporte de
    # asistencia: sin esto no se puede traer quién entró ni cuánto se quedó.
    zoom_webinar_id = Optional(str, nullable=True)
    # JSON: [{id, nombre}] campañas Meta que mandan tráfico a este webinar
    campanias_ads = Required(str, default="[]")
    # JSON: benchmarks / metas del funnel de este evento
    benchmarks = Required(str, default="{}")
    # JSON: métricas cargadas o sincronizadas (registros, shows, etc.)
    metricas = Required(str, default="{}")
    plantilla_de_id = Optional(int, nullable=True)  # id del webinar del que se duplicó
    notas = Optional(LongStr, nullable=True)
    creado_por = Optional(str, nullable=True)
    actualizado_por = Optional(str, nullable=True)
    creado_at = Required(datetime, default=datetime.utcnow)
    actualizado_at = Required(datetime, default=datetime.utcnow)
    borrado_at = Optional(datetime, nullable=True)


class ZoomEvento(db.Entity):
    """Cada entrada y salida de un webinar, como la avisa Zoom en el momento.

    Es la otra puerta al tiempo real. La API de métricas en vivo de Zoom pide plan
    Business; los webhooks los manda igual y cuentan lo mismo: quién está adentro ahora,
    cuánto fue el pico y a qué hora arrancó.

    Se guarda el evento crudo y no un contador. Un contador en memoria se pierde cuando
    el contenedor se reinicia en medio del webinar, que es justo cuando no se puede
    perder; con los eventos, el estado se vuelve a armar leyendo la tabla.
    """

    _table_ = _tabla("zoom_eventos", "ZoomEvento")

    id = PrimaryKey(int, auto=True)
    webinar_zoom_id = Required(str, index=True)
    # Id que Zoom le da a la persona en ESA conexión. Quien se cae y vuelve entra con
    # otro, por eso el cruce fino se hace por email cuando hay. Va opcional porque el
    # inicio y el fin del webinar no son de nadie.
    participante_id = Optional(str)
    email = Optional(str, nullable=True)
    nombre = Optional(str, nullable=True)
    tipo = Required(str)  # entra | sale | inicio | fin
    at = Required(datetime, index=True)
    recibido_at = Required(datetime, default=datetime.utcnow)


class Integracion(db.Entity):
    """Conector público para que una landing (propia o de un cliente) mande eventos acá.

    Cada integración tiene un token: el script o el pixel lo usa sin sesión de usuario.
    Hoy el tipo `landing` cuenta pageviews; después se suman otros conectores sin
    inventar otra pantalla.
    """

    _table_ = _tabla("integraciones", "Integracion")

    id = PrimaryKey(int, auto=True)
    nombre = Required(str)
    # landing | (futuro: thank_you, calendly, …)
    tipo = Required(str, default="landing", index=True)
    token = Required(str, unique=True, index=True)
    webinar_id = Optional(int, nullable=True, index=True)
    activo = Required(bool, default=True)
    # El piso desde el que cuenta el script, como JSON {"pageview": 290, "optin": 11, …}.
    #
    # Existe porque una landing suele venir midiendo con su propio contador antes de que
    # le peguen el script. Sin esto, la única forma de reflejar lo que ya pasó sería
    # escribir a mano los números —y el primer evento nuevo los pisa— o inventar filas de
    # eventos que nadie recibió. El piso se suma a lo contado: lo de antes queda dicho,
    # lo nuevo se apila encima, y las dos cosas siguen siendo distinguibles.
    base = Optional(str, nullable=True)
    creado_por = Optional(str, nullable=True)
    creado_at = Required(datetime, default=datetime.utcnow)
    actualizado_at = Required(datetime, default=datetime.utcnow)
    eventos = Set("TrackingEvento")


class TrackingEvento(db.Entity):
    """Un hit recibido por una integración (pageview de landing, etc.)."""

    _table_ = _tabla("tracking_eventos", "TrackingEvento")

    id = PrimaryKey(int, auto=True)
    integracion = Required(Integracion)
    tipo = Required(str, default="pageview", index=True)
    url = Optional(str, nullable=True)
    referrer = Optional(str, nullable=True)
    session_id = Optional(str, nullable=True, index=True)
    creado_at = Required(datetime, default=datetime.utcnow, index=True)


class ReporteProducto(db.Entity):
    """El reporte mensual de upsell y recompras, tal como se cerró.

    Se guarda entero —los clientes elegidos, su oferta, sus meses y el estado de cada
    vencido— en vez de recalcularlo cada vez. El mes que viene las cuotas van a haber
    cambiado de estado, y el reporte de septiembre tiene que seguir diciendo lo que
    decía en septiembre: es un asiento, no una consulta.
    """

    _table_ = _tabla("reportes_producto", "ReporteProducto")

    id = PrimaryKey(int, auto=True)
    periodo = Required(str, unique=True, index=True)   # YYYY-MM
    # borrador mientras se completa; cerrado cuando se generó el PDF.
    estado = Required(str, default="borrador", index=True)
    datos = Optional(str, nullable=True)               # JSON con los tres bloques
    creado_por = Optional(str, nullable=True)
    creado_at = Required(datetime, default=lambda: datetime.utcnow())
    actualizado_por = Optional(str, nullable=True)
    actualizado_at = Optional(datetime, nullable=True)


class ReporteSetting(db.Entity):
    """El reporte mensual de setting, tal como se cerró.

    Mismo molde que el de closing: se guarda entero en vez de recalcularlo, porque las
    conclusiones las escribe una persona y son del mes en que se escribieron.
    """

    _table_ = _tabla("reportes_setting", "ReporteSetting")

    id = PrimaryKey(int, auto=True)
    periodo = Required(str, unique=True, index=True)   # YYYY-MM
    estado = Required(str, default="borrador", index=True)
    setter = Optional(str, nullable=True)
    datos = Optional(str, nullable=True)               # JSON con los tres bloques
    creado_por = Optional(str, nullable=True)
    creado_at = Required(datetime, default=lambda: datetime.utcnow())
    actualizado_por = Optional(str, nullable=True)
    actualizado_at = Optional(datetime, nullable=True)


class LeadAudiencia(db.Entity):
    """Alguien que comentó un reel (o que se cargó a mano), con su perfil y el veredicto.

    El perfil sale de Business Discovery de Instagram: solo cuentas de empresa o creador
    lo exponen. Las personales quedan sin datos de perfil y se juzgan por el comentario."""

    _table_ = _tabla("leads_audiencia", "LeadAudiencia")

    id = PrimaryKey(int, auto=True)
    ig_usuario = Required(str, index=True)
    media_id = Optional(str, nullable=True, index=True)      # el reel; None si se cargó a mano
    reel_caption = Optional(str, nullable=True)
    reel_url = Optional(str, nullable=True)
    comentario = Optional(LongStr, nullable=True)
    comentado_at = Optional(datetime, nullable=True)
    comentario_id = Optional(str, nullable=True, unique=True)
    tipo_cuenta = Required(str, default="desconocido")        # empresa | personal | desconocido
    perfil = Optional(LongStr, nullable=True)                 # JSON: bio, seguidores, posts, web
    perfil_at = Optional(datetime, nullable=True)
    veredicto = Required(str, default="sin_analizar", index=True)   # calificado | tibio | no | sin_analizar
    puntaje = Optional(float, nullable=True)                  # puntaje final ponderado, 0 a 10
    motivo = Optional(LongStr, nullable=True)
    analisis = Optional(LongStr, nullable=True)               # JSON: dimensiones, señales, red flags
    analizado_at = Optional(datetime, nullable=True)
    estado = Required(str, default="nuevo", index=True)       # nuevo | descartado
    pitch_id = Optional(int, nullable=True)
    creado_at = Required(datetime, default=lambda: datetime.utcnow())
    creado_por = Optional(str, nullable=True)


class LeadReel(db.Entity):
    """Otra publicación que comentó alguien que ya era lead.

    Una persona es un solo lead aunque comente muchos reels (se analiza y se paga una vez), y el
    lead guarda el primer reel por el que entró. Acá quedan los demás: sin esto, un reel comentado
    por gente que ya venía de otros reels aparecía vacío."""

    _table_ = _tabla("leads_reels", "LeadReel")

    id = PrimaryKey(int, auto=True)
    lead_id = Required(int, index=True)
    media_id = Required(str, index=True)
    comentario = Optional(LongStr, nullable=True)
    comentado_at = Optional(datetime, nullable=True)
    comentario_id = Optional(str, nullable=True, unique=True)
    creado_at = Required(datetime, default=lambda: datetime.utcnow())
    composite_key(lead_id, media_id)


class SeguidoresFoto(db.Entity):
    """Cuántos seguidores tenía la cuenta en un momento. Instagram da el total al instante pero
    no su historia: la historia es esta tabla, una foto cada pocos minutos."""

    _table_ = _tabla("seguidores_fotos", "SeguidoresFoto")

    id = PrimaryKey(int, auto=True)
    at = Required(datetime, index=True)        # UTC
    total = Required(int)


class AjusteAudiencia(db.Entity):
    """Lo que marketing configura de la herramienta: el criterio de lead calificado."""

    _table_ = _tabla("ajustes_audiencia", "AjusteAudiencia")

    clave = PrimaryKey(str)
    valor = Optional(LongStr, nullable=True)
    actualizado_por = Optional(str, nullable=True)
    actualizado_at = Optional(datetime, nullable=True)


class LineaPagosDoc(db.Entity):
    """Las notas y los ajustes a mano de la línea de pagos de Mauri, compartidos por el equipo.

    La línea nació como un artifact que guardaba en colecciones (`notes`, `ajustes`) con un
    documento por cliente ("c<id>"); se respeta esa forma para no tocar su código.
    """

    _table_ = _tabla("linea_pagos_docs", "LineaPagosDoc")

    id = PrimaryKey(int, auto=True)
    coleccion = Required(str)
    doc_id = Required(str)
    datos = Required(LongStr)                 # JSON tal cual lo manda la página
    actualizado_por = Optional(str, nullable=True)
    actualizado_at = Required(datetime, default=datetime.utcnow)
    composite_key(coleccion, doc_id)


class AperturaHistoria(db.Entity):
    """La primera historia de cada secuencia de Juan, leída una vez: así titula Juan.

    Las historias se guardan como imagen; para aprender de cómo abre sus secuencias hay que
    leer el texto. Se lee una sola vez por secuencia (cuesta una llamada a Claude) y queda.
    """

    _table_ = _tabla("aperturas_historias", "AperturaHistoria")

    id = PrimaryKey(int, auto=True)
    ig_id = Required(str, unique=True)        # la primera pieza de la secuencia
    fecha = Required(date, index=True)        # el día de la secuencia, en Argentina
    texto = Optional(str, nullable=True)      # "" si la historia no tenía texto
    leida_at = Required(datetime, default=datetime.utcnow)


class ReporteDireccion(db.Entity):
    """El reporte de dirección: un período cualquiera, las áreas elegidas, la hoja entera.

    Se guarda con los números congelados y las lecturas escritas: un reporte es del
    momento en que se escribió, no se recalcula."""

    _table_ = _tabla("reportes_direccion", "ReporteDireccion")

    id = PrimaryKey(int, auto=True)
    titulo = Optional(str, nullable=True)
    desde = Required(date, index=True)
    hasta = Required(date)
    areas = Optional(str, nullable=True)               # JSON: lista de claves
    estado = Required(str, default="borrador", index=True)
    hoja = Optional(LongStr, nullable=True)            # JSON: periodo, secciones, lecturas
    creado_por = Optional(str, nullable=True)
    creado_at = Required(datetime, default=lambda: datetime.utcnow())
    actualizado_por = Optional(str, nullable=True)
    actualizado_at = Optional(datetime, nullable=True)


class ReporteClosing(db.Entity):
    """El reporte mensual de closing, tal como se cerró.

    Igual que el de producto: se guarda entero en vez de recalcularlo. Las conclusiones
    las escribe una persona y son del mes en que se escribieron.
    """

    _table_ = _tabla("reportes_closing", "ReporteClosing")

    id = PrimaryKey(int, auto=True)
    periodo = Required(str, unique=True, index=True)   # YYYY-MM
    estado = Required(str, default="borrador", index=True)
    closer = Optional(str, nullable=True)
    datos = Optional(str, nullable=True)               # JSON con los tres bloques
    creado_por = Optional(str, nullable=True)
    creado_at = Required(datetime, default=lambda: datetime.utcnow())
    actualizado_por = Optional(str, nullable=True)
    actualizado_at = Optional(datetime, nullable=True)


class TareaRol(db.Entity):
    """Lo que el documento de rol dice que esa persona hace siempre. Es la plantilla: cada
    semana se copia a la semana de cada uno y ahí no se puede borrar."""

    _table_ = _tabla("daily_tareas_rol", "TareaRol")

    id = PrimaryKey(int, auto=True)
    usuario = Required(str, index=True)          # username
    texto = Required(str)
    frecuencia = Required(str)                   # diaria | semanal | mensual
    dia = Optional(int, nullable=True)           # 0=lunes … 4=viernes; semanal sin día = en la semana
    destinatario = Optional(str, nullable=True)  # username al que le entrega
    orden = Required(int, default=0)
    activa = Required(bool, default=True)


class TareaSemana(db.Entity):
    """Una tarea en la semana de alguien: las del rol (copiadas) más las que suma el domingo."""

    _table_ = _tabla("daily_tareas_semana", "TareaSemana")

    id = PrimaryKey(int, auto=True)
    usuario = Required(str, index=True)
    semana = Required(date, index=True)          # el lunes
    texto = Required(str)
    tipo = Required(str, default="velocidad")    # velocidad | desplazamiento
    origen = Required(str, default="propia")     # rol | propia
    frecuencia = Required(str, default="semanal")  # diaria | semanal | mensual
    dia = Optional(int, nullable=True)
    destinatario = Optional(str, nullable=True)
    tarea_rol = Optional(int, nullable=True)     # id de TareaRol si vino del rol
    pasada_de = Optional(int, nullable=True)     # id de la tarea que se pasó a este día
    hasta = Optional(date, nullable=True)        # salió del rol a mitad de semana: después de este día no se pide
    orden = Required(int, default=0)
    borrada = Required(bool, default=False)
    creado_at = Required(datetime, default=datetime.utcnow)
    marcas = Set("MarcaDaily")


class MarcaDaily(db.Entity):
    """Cómo quedó una tarea un día: hecha, no la hice o no aplica (estas dos con motivo)."""

    _table_ = _tabla("daily_marcas", "MarcaDaily")

    id = PrimaryKey(int, auto=True)
    tarea = Required(TareaSemana)
    fecha = Required(date, index=True)
    estado = Required(str)                       # hecha | no | no_aplica | pasada
    motivo = Optional(str, nullable=True)
    marcado_at = Required(datetime, default=datetime.utcnow)


class CierreDaily(db.Entity):
    """Que alguien guardó su daily de un día. `a_tiempo` es lo que mira Theo: se guardó el
    mismo día. Corregir un día viejo después no lo vuelve a tiempo."""

    _table_ = _tabla("daily_cierres", "CierreDaily")

    id = PrimaryKey(int, auto=True)
    usuario = Required(str, index=True)
    fecha = Required(date, index=True)
    guardado_at = Required(datetime)             # hora de Argentina, la primera vez
    actualizado_at = Required(datetime)
    a_tiempo = Required(bool, default=True)


class TheoEnvio(db.Entity):
    """Un envío automático de Theo: cuándo sale, a qué grupo y con qué plantilla.
    Prenderlo o apagarlo acá es lo que decide si sale."""

    _table_ = _tabla("theo_envios", "TheoEnvio")

    clave = PrimaryKey(str)                      # daily | llamadas | landing | capacidad
    nombre = Required(str)
    cuando = Required(str)                       # texto para la pantalla
    grupo_nombre = Optional(str, nullable=True)
    grupo_jid = Optional(str, nullable=True)     # el id de WhatsApp del grupo (…@g.us)
    plantilla = Optional(LongStr, nullable=True)
    activo = Required(bool, default=True)
    etiquetar = Required(bool, default=False)    # etiqueta al equipo en cada mensaje
    actualizado_por = Optional(str, nullable=True)
    actualizado_at = Optional(datetime, nullable=True)


class TheoMensaje(db.Entity):
    """Un mensaje de Theo: lo que va a salir (se puede editar o frenar) o lo que salió.

    `texto` vacío en uno pendiente quiere decir "se arma al salir" (la daily se arma a las
    23:00 con lo que haya); si alguien lo edita, queda fijo."""

    _table_ = _tabla("theo_mensajes", "TheoMensaje")

    id = PrimaryKey(int, auto=True)
    clave = Optional(str, unique=True, nullable=True)  # daily:2026-10-19 — evita duplicados
    envio = Required(str, index=True)                  # clave de TheoEnvio
    grupo_nombre = Optional(str, nullable=True)
    grupo_jid = Optional(str, nullable=True)
    texto = Optional(LongStr, nullable=True)
    estado = Required(str, default="pendiente", index=True)  # pendiente | enviado | fallido | frenado
    sale_at = Required(datetime, index=True)           # hora de Argentina
    expira_at = Optional(datetime, nullable=True)      # pasado esto ya no tiene sentido mandarlo
    enviado_at = Optional(datetime, nullable=True)
    error = Optional(str, nullable=True)
    intentos = Required(int, default=0)
    editado_por = Optional(str, nullable=True)
    frenado_por = Optional(str, nullable=True)
    etiquetar = Required(bool, default=False)          # uno a mano que etiqueta al equipo
    creado_at = Required(datetime, default=datetime.utcnow)


class TheoAjuste(db.Entity):
    """Ajustes sueltos de la vista Theo. `desde`: lo de antes no cuenta (se empezó de cero)."""

    _table_ = _tabla("theo_ajustes", "TheoAjuste")

    clave = PrimaryKey(str)
    valor = Optional(str, nullable=True)


class ComentarioIg(db.Entity):
    """Un comentario de Instagram que Meta avisó por webhook en el momento en que se escribió.

    Es la única fuente completa: la API de comentarios de un reel no devuelve los que Instagram
    filtra después (en algunos reels, ninguno), y los scrapers tampoco llegan. Lo que entra acá
    queda para siempre, de cualquier reel; Audiencia y el conteo de chats lo suman a lo que la
    API sí devuelve."""

    _table_ = _tabla("comentarios_ig", "ComentarioIg")

    id = PrimaryKey(int, auto=True)
    comentario_id = Required(str, unique=True)
    media_id = Required(str, index=True)
    usuario = Required(str)
    texto = Optional(LongStr, nullable=True)
    at = Required(datetime)
    recibido_at = Required(datetime, default=lambda: datetime.utcnow())


class ChatReel(db.Entity):
    """Una persona que comentó la palabra de un reel: es un chat que abrió el reel.

    Sale de los comentarios de Instagram, sin ManyChat: quien comenta la palabra es quien
    dispara la automatización. Una persona por reel; la fecha es la de su comentario, así
    el chat cae en el mes en que se abrió aunque el reel sea de antes."""

    _table_ = _tabla("chats_reels", "ChatReel")

    id = PrimaryKey(int, auto=True)
    reel_id = Required(str, index=True)
    usuario = Required(str)
    palabra = Required(str)
    at = Required(datetime, index=True)
    composite_key(reel_id, usuario)


class ReelCta(db.Entity):
    """Lo que alguien corrigió a mano sobre si un reel tiene CTA. Sin fila, decide Ops solo
    (chats_reels_services): esta fila manda sobre lo detectado."""

    _table_ = _tabla("reels_cta", "ReelCta")

    reel_id = PrimaryKey(str)
    es_cta = Required(bool)
    palabra = Optional(str, nullable=True)   # si tiene CTA: la palabra que cuenta
    por = Optional(str, nullable=True)
    at = Required(datetime, default=datetime.utcnow)


# ------------------------------------------------------------------ pizarra de contenido
#
# El flujo del Miro de Juan: una llamada (1 a 1 o clase grupal) + lo fijo de la marca →
# Claude → idea general (editable, se aprueba) → variantes por canal → las aprobadas van al
# vault de ideas. De una variante de historias aprobada salen las 3 secuencias.

class PizarraLlamada(db.Entity):
    """Una llamada de Juan que marketing carga cuando necesita ideas. La transcripción se
    guarda entera para validar cada cita."""

    _table_ = _tabla("pizarra_llamadas", "PizarraLlamada")

    id = PrimaryKey(int, auto=True)
    tipo = Required(str, default="1a1")             # 1a1 | clase
    titulo = Required(str)
    fecha = Optional(date, nullable=True)
    fuente = Required(str, default="pegada")        # fathom | archivo | pegada
    url = Optional(str, nullable=True)
    transcripcion = Required(LongStr)
    estado = Required(str, default="nueva", index=True)  # nueva | armando | lista | error
    error = Optional(str, nullable=True)
    creado_por = Optional(str, nullable=True)
    creado_at = Required(datetime, default=datetime.utcnow)
    dibujos_estado = Optional(str, nullable=True)   # buscando | listos | sin_video | error
    dibujos_error = Optional(str, nullable=True)
    generales = Set("PizarraGeneral")
    dibujos = Set("PizarraDibujo")


class PizarraDibujo(db.Entity):
    """Lo que Juan dibujó en la pizarra durante la llamada (Miro, embudos, cuentas): la
    captura del video en el momento en que el dibujo está más completo, con lo que estaba
    diciendo. Sirve de imagen real para las historias."""

    _table_ = _tabla("pizarra_dibujos", "PizarraDibujo")

    id = PrimaryKey(int, auto=True)
    llamada = Required(PizarraLlamada)
    segundo = Required(int)                         # dónde está en el video
    archivo = Required(str)                         # /uploads/pizarra/dibujos/…
    dicho = Optional(LongStr, nullable=True)        # lo que decía Juan alrededor de ese momento
    descripcion = Optional(LongStr, nullable=True)  # qué muestra el dibujo, leído una vez por Claude
    estado = Required(str, default="visible")       # visible | descartado
    creado_at = Required(datetime, default=datetime.utcnow)


class PizarraGeneral(db.Entity):
    """La idea general que sale del video, con la frase de Juan que la sostiene. Se edita
    y se aprueba; recién aprobada salen las variantes por canal."""

    _table_ = _tabla("pizarra_generales", "PizarraGeneral")

    id = PrimaryKey(int, auto=True)
    llamada = Required(PizarraLlamada)
    titulo = Required(str)
    detalle = Optional(LongStr, nullable=True)
    dolor = Optional(str, nullable=True)
    cita = Optional(LongStr, nullable=True)
    minuto = Optional(str, nullable=True)           # lo saca el código de la transcripción
    editada = Required(bool, default=False)
    estado = Required(str, default="propuesta")     # propuesta | aprobada | descartada
    variantes_estado = Required(str, default="nada")  # nada | armando | listas | error
    error = Optional(str, nullable=True)
    aprobada_por = Optional(str, nullable=True)
    creado_at = Required(datetime, default=datetime.utcnow)
    variantes = Set("PizarraVariante")


class PizarraVariante(db.Entity):
    """Una idea concreta para un canal. Las aprobadas forman el vault de ideas."""

    _table_ = _tabla("pizarra_variantes", "PizarraVariante")

    id = PrimaryKey(int, auto=True)
    general = Required(PizarraGeneral)
    canal = Required(str)                           # yt | reel | story
    titulo = Required(str)
    detalle = Optional(LongStr, nullable=True)
    estado = Required(str, default="propuesta")     # propuesta | aprobada | descartada
    decidido_por = Optional(str, nullable=True)
    decidido_at = Optional(datetime, nullable=True)
    estructura = Optional(str, nullable=True)       # clave de PizarraEstructura (solo historias)
    secuencias = Set("PizarraSecuencia")


class PizarraSecuencia(db.Entity):
    """Una secuencia de historias armada desde una variante aprobada: corta, media o larga,
    historia por historia."""

    _table_ = _tabla("pizarra_secuencias", "PizarraSecuencia")

    id = PrimaryKey(int, auto=True)
    variante = Required(PizarraVariante)
    largo = Required(str)                           # corta | media | larga
    objetivo = Optional(str, nullable=True)         # palabra | ensenar | mostrar | objecion
    historias_json = Required(LongStr, default="[]")
    creado_at = Required(datetime, default=datetime.utcnow)
    # Lo que Juan o marketing editó encima: [{origen, bloques, trazos, figuras, fondo}] en un
    # espacio de 0 a 1000 por tarjeta. La vista muestra esta si existe.
    editada_json = Optional(LongStr, nullable=True)
    # Lo que armó la IA, guardado la primera vez que se edita: contra esto se mide qué cambió.
    original_json = Optional(LongStr, nullable=True)
    editada_por = Optional(str, nullable=True)
    editada_at = Optional(datetime, nullable=True)


class PizarraCorreccion(db.Entity):
    """Lo que cambió una persona sobre una secuencia que armó la IA, medido por el código.
    Una por secuencia (se pisa en cada guardado). Sin cambios es una secuencia aprobada tal
    cual. Las próximas secuencias leen las últimas. Guarda el id de la secuencia y no la
    relación: al volver a armar, la secuencia se borra pero lo aprendido queda."""

    _table_ = _tabla("pizarra_correcciones", "PizarraCorreccion")

    id = PrimaryKey(int, auto=True)
    secuencia_id = Required(int, unique=True)
    variante_id = Required(int, index=True)
    idea = Required(str)                            # el título de la idea de historias
    largo = Required(str)
    objetivo = Optional(str, nullable=True)
    estructura = Optional(str, nullable=True)
    cambios_json = Required(LongStr, default="{}")
    antes = Optional(LongStr, nullable=True)        # el texto de la secuencia como la armó la IA
    despues = Optional(LongStr, nullable=True)      # y como quedó
    aprobada = Required(bool, default=False)
    por = Optional(str, nullable=True)
    creado_at = Required(datetime, default=datetime.utcnow)
    actualizado_at = Required(datetime, default=datetime.utcnow, index=True)


class FondoFoto(db.Entity):
    """Una foto del álbum compartido de Google Photos de ATV, para usar de fondo en las
    historias. Nunca se borra: si sale del álbum queda inactiva."""

    _table_ = _tabla("fondos_fotos", "FondoFoto")

    id = PrimaryKey(int, auto=True)
    url = Required(str, unique=True)                # lh3 sin parámetros de tamaño
    ancho = Required(int, default=0)
    alto = Required(int, default=0)
    descripcion = Optional(LongStr, nullable=True)  # qué se ve, leído una vez por Claude
    activo = Required(bool, default=True)
    visto_at = Required(datetime, default=datetime.utcnow)
    creado_at = Required(datetime, default=datetime.utcnow)


class PizarraPropuesta(db.Entity):
    """La revisión semanal de la narrativa: Claude lee lo que Juan publicó en la semana y
    propone cambios. Nada se aplica solo: cada cambio se acepta o se descarta."""

    _table_ = _tabla("pizarra_propuestas", "PizarraPropuesta")

    id = PrimaryKey(int, auto=True)
    desde = Required(date, index=True)              # lunes de la semana revisada
    hasta = Required(date)
    estado = Required(str, default="armando")       # armando | lista | sin_cambios | error
    fuentes_json = Required(LongStr, default="{}")  # qué se leyó: reels, videos, historias
    cambios_json = Required(LongStr, default="[]")  # [{accion, linea_actual, linea_nueva, motivo, evidencias, estado}]
    error = Optional(str, nullable=True)
    origen = Required(str, default="programado")    # programado | manual
    creado_at = Required(datetime, default=datetime.utcnow)


class PizarraEstructura(db.Entity):
    """Una forma de armar secuencias de historias que Juan repite, sacada de sus secuencias
    reales: nunca inventada. Cada una lleva las fechas de las secuencias que la prueban.
    La revisión semanal suma ejemplos solos y propone estructuras nuevas, que se aceptan o
    se descartan."""

    _table_ = _tabla("pizarra_estructuras", "PizarraEstructura")

    id = PrimaryKey(int, auto=True)
    clave = Required(str, unique=True)
    nombre = Required(str)
    cuando = Optional(LongStr, nullable=True)
    pasos_json = Required(LongStr, default="[]")    # [{rol, que}]
    ejemplos_json = Required(LongStr, default="[]")  # fechas AAAA-MM-DD de las secuencias que la usan
    estado = Required(str, default="activa")        # activa | propuesta | descartada
    origen = Required(str, default="analisis")      # analisis | revision
    creado_at = Required(datetime, default=datetime.utcnow)
    decidido_por = Optional(str, nullable=True)
    decidido_at = Optional(datetime, nullable=True)


class PizarraHistoriaDia(db.Entity):
    """Una secuencia de historias (un día) ya leída: qué estructura usó y cómo fue.
    Las que no entran en ninguna quedan sueltas, y dos sueltas parecidas son una
    estructura nueva."""

    _table_ = _tabla("pizarra_historias_dia", "PizarraHistoriaDia")

    fecha = PrimaryKey(str)                         # AAAA-MM-DD
    estructura = Optional(str, nullable=True)       # clave, o vacío si no entra en ninguna
    resumen = Optional(LongStr, nullable=True)      # "gancho → prueba → … → cta"
    revisado_at = Required(datetime, default=datetime.utcnow)


class PizarraEstructuraRevision(db.Entity):
    """Cada pasada que lee las historias nuevas para seguir aprendiendo estructuras."""

    _table_ = _tabla("pizarra_estructuras_revision", "PizarraEstructuraRevision")

    id = PrimaryKey(int, auto=True)
    desde = Required(date, index=True)
    hasta = Required(date)
    estado = Required(str, default="armando")       # armando | lista | sin_historias | error
    dias = Required(int, default=0)
    nuevas = Required(int, default=0)
    error = Optional(str, nullable=True)
    origen = Required(str, default="programado")    # programado | manual
    creado_at = Required(datetime, default=datetime.utcnow)


class PizarraContexto(db.Entity):
    """Lo fijo que acompaña cada llamada: dolores, diferenciales, objeciones y narrativa.
    Texto libre que escribe marketing."""

    _table_ = _tabla("pizarra_contexto", "PizarraContexto")

    clave = PrimaryKey(str)
    texto = Optional(LongStr, nullable=True)
    editado_por = Optional(str, nullable=True)
    editado_at = Optional(datetime, nullable=True)


# ------------------------------------------------------------------ recursos de Juan
#
# Lo que Juan regala en los reels ("comentá ONBOARDING y te lo mando"). Uno está en la
# landing (la raíz de recursos.atvos.io) y ahí puede descargarse directo; el resto vive en la
# biblioteca y solo se pide por WhatsApp. Marketing lo maneja desde Ops.

class Recurso(db.Entity):
    _table_ = _tabla("recursos", "Recurso")

    id = PrimaryKey(int, auto=True)
    slug = Required(str, unique=True)               # la palabra normalizada: "onboarding"
    palabra = Required(str)                         # como se muestra: "ONBOARDING"
    titulo = Required(str)
    # El titular grande de la landing. Lo que va entre *asteriscos* sale en rojo.
    titular = Optional(str, nullable=True)
    tema = Optional(str, nullable=True)
    gancho = Optional(str, nullable=True)           # el texto sobre la miniatura
    video_url = Optional(str, nullable=True)
    duracion = Optional(str, nullable=True)
    entrega = Required(str, default="whatsapp")     # regalo | whatsapp (solo cuenta en la landing)
    link = Optional(str, nullable=True)             # el documento: nunca sale por la API pública
    reel_id = Optional(str, nullable=True, index=True)
    destacado = Required(bool, default=False)
    activo = Required(bool, default=True)           # si se ve en la biblioteca
    creado_at = Required(datetime, default=datetime.utcnow)
    actualizado_at = Required(datetime, default=datetime.utcnow)
    actualizado_por = Optional(str, nullable=True)
    eventos = Set("RecursoEvento")


class RecursoEvento(db.Entity):
    """Lo que pasa en la landing y la biblioteca. Una fila por persona (sesión del navegador),
    tipo y día: recargar la página no suma visitas."""

    _table_ = _tabla("recursos_eventos", "RecursoEvento")

    id = PrimaryKey(int, auto=True)
    recurso = Required(Recurso)
    tipo = Required(str, index=True)                # visita | play | p25 | p50 | p75 | p100 | descarga | whatsapp
    origen = Required(str, default="landing")       # landing | biblioteca
    sesion = Required(str, index=True)
    dia = Required(date, index=True)
    at = Required(datetime, default=datetime.utcnow)
    composite_key(recurso, tipo, sesion, dia)


class RecursosAjuste(db.Entity):
    """El WhatsApp al que llegan los pedidos y el mensaje que se precarga."""

    _table_ = _tabla("recursos_ajustes", "RecursosAjuste")

    id = PrimaryKey(int)                            # siempre 1
    whatsapp = Required(str, default="5491162626702")
    mensaje = Required(str, default="Hola Juan, quiero el recurso {palabra}")
    actualizado_por = Optional(str, nullable=True)


class RecursosLanding(db.Entity):
    """Lo que muestra recursos.atvos.io: qué video, qué texto y qué recurso se lleva.
    Una sola fila. El video puede ser de YouTube, un reel, una secuencia de historias o un
    link de Loom o Vimeo."""

    _table_ = _tabla("recursos_landing", "RecursosLanding")

    id = PrimaryKey(int)                            # siempre 1
    recurso_id = Optional(int, nullable=True)
    media_tipo = Required(str, default="youtube")   # youtube | reel | secuencia | loom | vimeo
    media_id = Optional(str, nullable=True)         # yt_id | ig_id del reel | AAAA-MM-DD | url
    etiqueta = Optional(str, nullable=True)
    titular = Optional(str, nullable=True)          # lo que va entre *asteriscos* sale en rojo
    bajada = Optional(str, nullable=True)           # lo que va entre **dobles** sale en negrita
    boton = Optional(str, nullable=True)
    duracion = Optional(str, nullable=True)
    actualizado_at = Required(datetime, default=datetime.utcnow)
    actualizado_por = Optional(str, nullable=True)


class ClasesPagina(db.Entity):
    """Los textos de recursos.atvos.io: el título, la bajada y la nota de cada número.
    Los números (cuántas llamadas, cuántos playbooks, cuántas horas) se cuentan solos."""

    _table_ = _tabla("clases_pagina", "ClasesPagina")

    id = PrimaryKey(int)                            # siempre 1
    titulo = Required(str, default="Fathoms + Playbooks")
    autor = Required(str, default="Por Juan Carrizo · @juanxcarrizo")
    bajada = Optional(LongStr, nullable=True)       # lo que va entre *asteriscos* sale en rojo
    nota_llamadas = Optional(str, nullable=True)
    nota_playbooks = Optional(str, nullable=True)
    nota_contenido = Optional(str, nullable=True)
    cta_titulo = Required(str, default="¿Querés que esto lo instalemos con vos?")
    cta_texto = Optional(LongStr, nullable=True)
    instagram = Optional(str, nullable=True)        # el link del DM del pie
    actualizado_at = Required(datetime, default=datetime.utcnow)
    actualizado_por = Optional(str, nullable=True)


class ClaseSerie(db.Entity):
    """Una serie de la landing: una llamada completa y los playbooks que salen de ella."""

    _table_ = _tabla("clases_series", "ClaseSerie")

    id = PrimaryKey(int, auto=True)
    slug = Required(str, unique=True)
    numero = Required(int)                          # el 01..06 que se ve en la página
    titulo = Required(str)
    activa = Required(bool, default=True)
    creado_at = Required(datetime, default=datetime.utcnow)
    actualizado_at = Required(datetime, default=datetime.utcnow)
    actualizado_por = Optional(str, nullable=True)
    recursos = Set("ClaseRecurso")


class ClaseRecurso(db.Entity):
    """Lo que se mira o se baja: la llamada de Fathom o un playbook en PDF.
    El link nunca viaja en el JSON público: se llega por /ir, que además cuenta el clic."""

    _table_ = _tabla("clases_recursos", "ClaseRecurso")

    id = PrimaryKey(int, auto=True)
    slug = Required(str, unique=True)
    serie = Required(ClaseSerie)
    tipo = Required(str)                            # llamada | playbook
    orden = Required(int, default=1)
    titulo = Required(str)
    descripcion = Optional(LongStr, nullable=True)
    url = Required(str)
    minutos = Optional(int, nullable=True)          # llamadas
    paginas = Optional(int, nullable=True)          # playbooks
    portada = Optional(str, nullable=True)          # archivo en /uploads/clases
    activo = Required(bool, default=True)
    creado_at = Required(datetime, default=datetime.utcnow)
    actualizado_at = Required(datetime, default=datetime.utcnow)
    actualizado_por = Optional(str, nullable=True)
    eventos = Set("ClaseEvento")
    composite_key(serie, tipo, orden)


class ClaseEvento(db.Entity):
    """Un clic en una llamada o en un playbook. Una fila por persona, recurso y día."""

    _table_ = _tabla("clases_eventos", "ClaseEvento")

    id = PrimaryKey(int, auto=True)
    recurso = Required(ClaseRecurso)
    tipo = Required(str, index=True)                # ver | abrir
    sesion = Required(str, index=True)
    dia = Required(date, index=True)
    at = Required(datetime, default=datetime.utcnow)
    composite_key(recurso, tipo, sesion, dia)


class ClaseVisita(db.Entity):
    """Quién entró a la página. Una fila por persona y día: recargar no suma."""

    _table_ = _tabla("clases_visitas", "ClaseVisita")

    id = PrimaryKey(int, auto=True)
    sesion = Required(str, index=True)
    dia = Required(date, index=True)
    at = Required(datetime, default=datetime.utcnow)
    composite_key(sesion, dia)
