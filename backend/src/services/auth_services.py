from __future__ import annotations

import hashlib
import logging
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from decouple import config
from fastapi import HTTPException
from pony.orm import db_session

from src.db import _BACKEND_ROOT
from src.models import Usuario

_PBKDF2_ROUNDS = 120_000
# Sesiones validadas en memoria por este tiempo antes de volver a consultar la base.
_CACHE_SESION_SEGUNDOS = 300
_CACHE_SESION: dict[int, tuple[float, dict]] = {}


def olvidar_sesiones() -> None:
    """Cambiaron los roles de alguien: la próxima consulta relee la base."""
    _CACHE_SESION.clear()
_TOKEN_DIAS = 7
# Cuando al token le queda menos que esto, la request siguiente se vuelve con uno nuevo.
_TOKEN_RENOVAR_DIAS = 3
_LOCAL_USERNAME = "franco"
_LOCAL_PASSWORD = "franco"
_LOCAL_NOMBRE = "Franco"
_LOCAL_ROL = "admin"

# Usuarios sembrados al arrancar: (username, variable de entorno con la clave,
# clave de desarrollo, nombre, rol). En SQLite local vale la clave de desarrollo;
# en Postgres (server) la clave TIENE que venir del .env, si no el usuario no se crea.
_USUARIOS_SEMILLA = (
    (_LOCAL_USERNAME, "SEED_FRANCO_PASSWORD", _LOCAL_PASSWORD, _LOCAL_NOMBRE, _LOCAL_ROL),
    ("mauri", "SEED_MAURI_PASSWORD", "mauri", "Mauri", "csm"),  # CSM: clientes y fulfillment
    ("lucas", "SEED_LUCAS_PASSWORD", "lucas", "Lucas", "ventas"),  # Director de Ventas
    ("nick", "SEED_NICK_PASSWORD", "nick", "Nick", "closer"),  # Closer: Mi día
    ("cris", "SEED_CRIS_PASSWORD", "cris", "Cris", "setter"),  # Setter: Mi progreso
)


def _password_semilla(env_var: str, dev_default: str) -> str | None:
    from src.db import ES_POSTGRES

    valor = (config(env_var, default="") or "").strip()
    if valor:
        return valor
    return None if ES_POSTGRES else dev_default

ROLES_VALIDOS = frozenset({
    "closer",
    "setter",
    "csm",
    "operaciones",
    "ventas",
    "marketing",
    "founder",
    "admin",
})


def _secret() -> str:
    return config("SECRET_KEY", default="atv-ops-local-dev")


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PBKDF2_ROUNDS,
    )
    return f"{salt}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PBKDF2_ROUNDS,
    )
    return secrets.compare_digest(check.hex(), digest)


def _to_response(usuario: Usuario) -> dict:
    rol = getattr(usuario, "rol", None) or "operaciones"
    if rol not in ROLES_VALIDOS:
        rol = "operaciones"
    from src.services import equipo_services

    return {
        "id": usuario.id,
        "username": usuario.username,
        "nombre": usuario.nombre,
        "rol": rol,
        # Los roles de ventas que le asignó el director (closer, setter), además del rol
        # principal: Cris es setter y también cierra.
        "rolesVentas": equipo_services.roles_de_usuario(usuario.username),
        "foto_url": getattr(usuario, "foto_url", None),
        "cargo": getattr(usuario, "cargo", None),
    }


def _emitir_token(usuario: Usuario, por: str | None = None) -> dict:
    """`por`: si un admin entró como otra persona, quién es. La sesión es la de esa persona."""
    claims = {
        "sub": str(usuario.id),
        "username": usuario.username,
        "rol": getattr(usuario, "rol", None) or "operaciones",
        "exp": datetime.now(timezone.utc) + timedelta(days=_TOKEN_DIAS),
    }
    if por:
        claims["por"] = por
    token = jwt.encode(claims, _secret(), algorithm="HS256")
    return {"token": token, "user": {**_to_response(usuario), "por": por}}


def renovar_token(token: str) -> str | None:
    """El mismo token con el reloj a cero, si ya le queda poco. `None` si le sobra tiempo.

    La sesión duraba 7 días desde el login y no se renovaba nunca: al que usa Ops todos
    los días lo cortaba igual, en medio de lo que estuviera haciendo. Ahora cada request
    que llega con un token por vencerse se vuelve con uno nuevo. El que no entra en una
    semana sí tiene que poner la clave de nuevo.

    No toca la base: el token no guarda nada de la persona más que su id, su usuario y su
    rol, así que se rehace con lo que ya trae.
    """
    try:
        payload = jwt.decode(token, _secret(), algorithms=["HS256"])
        vence = datetime.fromtimestamp(payload["exp"], timezone.utc)
    except (jwt.InvalidTokenError, KeyError, ValueError, TypeError, OSError):
        return None
    if vence - datetime.now(timezone.utc) > timedelta(days=_TOKEN_RENOVAR_DIAS):
        return None
    claims = {k: v for k, v in payload.items() if k != "exp"}
    claims["exp"] = datetime.now(timezone.utc) + timedelta(days=_TOKEN_DIAS)
    return jwt.encode(claims, _secret(), algorithm="HS256")


def google_client_id() -> str:
    return (config("GOOGLE_CLIENT_ID", default="") or "").strip()


def _verificar_google(credencial: str) -> dict:
    """El navegador trae un ID token de Google Identity Services. Se valida firma, emisor,
    audiencia (nuestro client id) y que el mail esté verificado. Igual que el classroom."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    cid = google_client_id()
    if not cid:
        raise HTTPException(status_code=503, detail="El ingreso con Google todavía no está configurado.")
    try:
        datos = id_token.verify_oauth2_token(credencial, google_requests.Request(), cid, clock_skew_in_seconds=10)
    except ValueError:
        raise HTTPException(status_code=401, detail="No pudimos validar tu cuenta de Google. Probá de nuevo.")
    if not datos.get("email_verified") or not datos.get("email"):
        raise HTTPException(status_code=401, detail="Tu cuenta de Google no tiene el mail verificado.")
    return {"sub": str(datos["sub"]), "email": str(datos["email"]).strip().lower(), "foto": datos.get("picture")}


def ensure_usuario_rol_column() -> None:
    """SQLite ya creado sin `rol`: agrega la columna sin romper la DB local."""
    provider = config("DB_PROVIDER", default="sqlite")
    if provider != "sqlite":
        return
    filename = config("DB_FILENAME", default="data/atv_ops.db")
    if filename in {":memory:", ":sharedmemory:"}:
        return
    path = Path(filename)
    if not path.is_absolute():
        path = _BACKEND_ROOT / path
    if not path.exists():
        return
    con = sqlite3.connect(path)
    try:
        cols = {row[1] for row in con.execute("PRAGMA table_info(Usuario)")}
        if "rol" not in cols:
            con.execute(
                "ALTER TABLE Usuario ADD COLUMN rol TEXT NOT NULL DEFAULT 'operaciones'"
            )
            con.execute(
                "UPDATE Usuario SET rol = ? WHERE username = ?",
                (_LOCAL_ROL, _LOCAL_USERNAME),
            )
            con.commit()
    finally:
        con.close()


def ensure_reunion_usuario_column() -> None:
    """SQLite ya creado sin `Reunion.usuario`: agrega la columna y asigna las
    reuniones huérfanas al usuario local (Franco) para no perder nada."""
    provider = config("DB_PROVIDER", default="sqlite")
    if provider != "sqlite":
        return
    filename = config("DB_FILENAME", default="data/atv_ops.db")
    if filename in {":memory:", ":sharedmemory:"}:
        return
    path = Path(filename)
    if not path.is_absolute():
        path = _BACKEND_ROOT / path
    if not path.exists():
        return
    con = sqlite3.connect(path)
    try:
        tablas = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "Reunion" not in tablas:
            return
        cols = {row[1] for row in con.execute("PRAGMA table_info(Reunion)")}
        if "usuario" not in cols:
            con.execute("ALTER TABLE Reunion ADD COLUMN usuario INTEGER REFERENCES Usuario(id)")
        if "Usuario" in tablas:
            con.execute(
                "UPDATE Reunion SET usuario = (SELECT id FROM Usuario WHERE username = ?) WHERE usuario IS NULL",
                (_LOCAL_USERNAME,),
            )
        con.commit()
    finally:
        con.close()


def ensure_integracion_columns() -> None:
    """`base` llegó después: es el piso desde el que el script empieza a sumar."""
    _agregar_columnas("integraciones", "Integracion", [("base", "TEXT")])


def ensure_equipo_roles_column() -> None:
    """Una persona del equipo de ventas puede tener varios roles (setter y closer)."""
    _agregar_columnas("equipo", "MiembroEquipo", [("roles", "TEXT")])


def ensure_webinar_columns() -> None:
    """`zoom_webinar_id` llegó cuando se compró Zoom Webinars, con webinars ya cargados."""
    _agregar_columnas("webinars", "Webinar", [("zoom_webinar_id", "TEXT")])


def ensure_pizarra_columns() -> None:
    """Las ideas de historias pasaron a apoyarse en una estructura real de Juan, y las
    llamadas a guardar los dibujos de Juan."""
    _agregar_columnas("pizarra_variantes", "PizarraVariante", [("estructura", "TEXT")])
    # Los dibujos de Juan en la llamada se buscan en el video.
    _agregar_columnas("pizarra_llamadas", "PizarraLlamada", [("dibujos_estado", "TEXT"), ("dibujos_error", "TEXT")])
    _agregar_columnas("pizarra_dibujos", "PizarraDibujo", [("descripcion", "TEXT")])
    # Las secuencias se editan en la pizarra y se guarda lo que armó la IA para aprender.
    _agregar_columnas("pizarra_secuencias", "PizarraSecuencia", [
        ("editada_json", "TEXT"), ("original_json", "TEXT"), ("editada_por", "TEXT"), ("editada_at", "TIMESTAMP"),
    ])


def ensure_reunion_crm_columns() -> None:
    """La tabla de llamadas de ATV Ops nació solo con la referencia al CRM. Se le agregan
    las columnas del resultado, que es lo que ahora guarda el sistema por su cuenta."""
    from src.db import DB_SCHEMA, ES_POSTGRES

    columnas = [
        ("resultado", "TEXT"), ("es_venta", "BOOLEAN DEFAULT TRUE NOT NULL"), ("closer", "TEXT"), ("programa", "TEXT"), ("cash_usd", "DOUBLE PRECISION"),
        ("saldo_usd", "DOUBLE PRECISION"), ("nota", "TEXT"),
        ("descartada", "BOOLEAN DEFAULT FALSE NOT NULL"),
        ("actualizado_por", "TEXT"), ("actualizado_at", "TIMESTAMP"),
        # La ficha completa de la llamada: llegó cuando la reunión pasó a ser un registro
        # propio en vez de armarse en vivo desde el CRM y el calendario.
        ("email", "TEXT"), ("telefono", "TEXT"), ("ig", "TEXT"), ("setter", "TEXT"),
        ("origen", "TEXT"), ("calificacion", "TEXT"),
        ("segunda", "BOOLEAN DEFAULT FALSE NOT NULL"),
        ("titulo", "TEXT"), ("url", "TEXT"), ("link_llamada", "TEXT"),
        ("agendo_at", "TIMESTAMP"), ("agendo_en", "TEXT"), ("ingresos_rango", "TEXT"),
        ("vino_de_ads", "BOOLEAN DEFAULT FALSE NOT NULL"),
        ("lead_creado_at", "TIMESTAMP"),
        ("fuente", "TEXT DEFAULT 'calendario' NOT NULL"),
        ("sincronizado_at", "TIMESTAMP"),
        # Arrastrar una llamada a otro día en el calendario de ATV Ops.
        ("movida_at", "TIMESTAMP"), ("movida_por", "TEXT"),
        # El reporte que arma Fathom al terminar la llamada, aparte de lo que carga
        # el equipo: la IA propone y no pisa, así que conviven.
        ("fathom_url", "TEXT"), ("reporte_ia", "TEXT"), ("reporte_mensaje", "TEXT"),
        ("reporte_at", "TIMESTAMP"), ("reporte_enviado_at", "TIMESTAMP"),
        # El avatar y la objeción que la IA saca de la transcripción, para el reporte
        # mensual de closing.
        ("avatar", "TEXT"), ("objecion", "TEXT"), ("analisis_closing", "TEXT"),
        # Una seña que termina de cerrar meses después. La llamada no se toca —sigue
        # siendo la seña del mes en que pasó, con el cash que entró entonces— y lo que
        # entra al cerrar se anota en el mes en que entró. Cada plata en su mes.
        ("cierre_mes", "TEXT"), ("cierre_cash_usd", "DOUBLE PRECISION DEFAULT 0 NOT NULL"),
        ("cierre_at", "TIMESTAMP"), ("cierre_por", "TEXT"),
        # La vista Theo: el reporte se puede editar o frenar antes de que salga al grupo.
        ("reporte_editado_por", "TEXT"), ("reporte_frenado_por", "TEXT"),
        # El programa ofrecido en la llamada, aparte del comprado: no toca la plata.
        ("programa_propuesto", "TEXT"),
        # El segundo closer de una llamada compartida: cuenta para los dos (la plata no).
        ("closer2", "TEXT"),
    ]
    if ES_POSTGRES:
        import psycopg2

        from src.db import _postgres_kwargs

        kw = _postgres_kwargs()
        conn = psycopg2.connect(
            user=kw["user"], password=kw["password"], host=kw["host"], port=kw["port"],
            dbname=kw["database"], **({"sslmode": kw["sslmode"]} if "sslmode" in kw else {}),
        )
        try:
            with conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name='reuniones_crm'",
                    (DB_SCHEMA,),
                )
                if cur.fetchone() is None:
                    return  # la crea Pony con las columnas incluidas
                for nombre, tipo in columnas:
                    cur.execute(f'ALTER TABLE "{DB_SCHEMA}".reuniones_crm ADD COLUMN IF NOT EXISTS {nombre} {tipo}')
        finally:
            conn.close()
        return

    import sqlite3

    filename = config("DB_FILENAME", default="data/atv_ops.db")
    if filename in {":memory:", ":sharedmemory:"}:
        return
    path = Path(filename)
    # Igual que el bind de Pony: `DB_FILENAME` viene relativo y acá se resolvía contra el
    # directorio desde el que se arrancó el proceso. Arrancando uvicorn desde la raíz del
    # repo el archivo "no existía", los ALTER no corrían, y el backend moría al arrancar
    # porque Pony esperaba una columna que nunca se agregó.
    if not path.is_absolute():
        path = _BACKEND_ROOT / path
    if not path.exists():
        return
    con = sqlite3.connect(path)
    try:
        tablas = {f[0] for f in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "ReunionCrm" not in tablas:
            return
        tiene = {f[1] for f in con.execute('PRAGMA table_info("ReunionCrm")')}
        for nombre, tipo in columnas:
            if nombre not in tiene:
                con.execute(f'ALTER TABLE "ReunionCrm" ADD COLUMN {nombre} {tipo.replace("DOUBLE PRECISION", "REAL")}')
        con.commit()
    finally:
        con.close()


def _columnas_publicaciones_ig() -> None:
    """La palabra clave del reel pasa a vivir acá: antes salía del `reelcontent` de atv-mkt."""
    _agregar_columnas("publicaciones_ig", "PublicacionIg", [("keyword", "TEXT")])


def _agregar_columnas(tabla_pg: str, tabla_sqlite: str, columnas: list[tuple[str, str]]) -> None:
    from src.db import DB_SCHEMA, ES_POSTGRES

    if ES_POSTGRES:
        import psycopg2

        from src.db import _postgres_kwargs

        kw = _postgres_kwargs()
        conn = psycopg2.connect(
            user=kw["user"], password=kw["password"], host=kw["host"], port=kw["port"],
            dbname=kw["database"], **({"sslmode": kw["sslmode"]} if "sslmode" in kw else {}),
        )
        try:
            with conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name=%s",
                    (DB_SCHEMA, tabla_pg),
                )
                if cur.fetchone() is None:
                    return
                for nombre, tipo in columnas:
                    cur.execute(f'ALTER TABLE "{DB_SCHEMA}".{tabla_pg} ADD COLUMN IF NOT EXISTS {nombre} {tipo}')
        finally:
            conn.close()
        return

    import sqlite3

    filename = config("DB_FILENAME", default="data/atv_ops.db")
    if filename in {":memory:", ":sharedmemory:"}:
        return
    path = Path(filename)
    # Igual que el bind de Pony: `DB_FILENAME` viene relativo y acá se resolvía contra el
    # directorio desde el que se arrancó el proceso. Arrancando uvicorn desde la raíz del
    # repo el archivo "no existía", los ALTER no corrían, y el backend moría al arrancar
    # porque Pony esperaba una columna que nunca se agregó.
    if not path.is_absolute():
        path = _BACKEND_ROOT / path
    if not path.exists():
        return
    con = sqlite3.connect(path)
    try:
        tablas = {f[0] for f in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tabla_sqlite not in tablas:
            return
        tiene = {f[1] for f in con.execute(f'PRAGMA table_info("{tabla_sqlite}")')}
        for nombre, tipo in columnas:
            if nombre not in tiene:
                con.execute(f'ALTER TABLE "{tabla_sqlite}" ADD COLUMN {nombre} {tipo}')
        con.commit()
    finally:
        con.close()


def ensure_conversacion_columns() -> None:
    """La tabla de conversaciones nació contando solo los avisos de ManyChat. Ahora también
    entran los de Instagram, así que cada fila dice de dónde salió."""
    from src.db import DB_SCHEMA, ES_POSTGRES

    columnas = [("fuente", "TEXT")]
    _columnas_publicaciones_ig()
    if ES_POSTGRES:
        import psycopg2

        from src.db import _postgres_kwargs

        kw = _postgres_kwargs()
        conn = psycopg2.connect(
            user=kw["user"], password=kw["password"], host=kw["host"], port=kw["port"],
            dbname=kw["database"], **({"sslmode": kw["sslmode"]} if "sslmode" in kw else {}),
        )
        try:
            with conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name='conversaciones_ig'",
                    (DB_SCHEMA,),
                )
                if cur.fetchone() is None:
                    return  # la crea Pony con las columnas incluidas
                for nombre, tipo in columnas:
                    cur.execute(f'ALTER TABLE "{DB_SCHEMA}".conversaciones_ig ADD COLUMN IF NOT EXISTS {nombre} {tipo}')
        finally:
            conn.close()
        return

    import sqlite3

    filename = config("DB_FILENAME", default="data/atv_ops.db")
    if filename in {":memory:", ":sharedmemory:"}:
        return
    path = Path(filename)
    # Igual que el bind de Pony: `DB_FILENAME` viene relativo y acá se resolvía contra el
    # directorio desde el que se arrancó el proceso. Arrancando uvicorn desde la raíz del
    # repo el archivo "no existía", los ALTER no corrían, y el backend moría al arrancar
    # porque Pony esperaba una columna que nunca se agregó.
    if not path.is_absolute():
        path = _BACKEND_ROOT / path
    if not path.exists():
        return
    con = sqlite3.connect(path)
    try:
        tablas = {f[0] for f in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "ConversacionIg" not in tablas:
            return
        tiene = {f[1] for f in con.execute('PRAGMA table_info("ConversacionIg")')}
        for nombre, tipo in columnas:
            if nombre not in tiene:
                con.execute(f'ALTER TABLE "ConversacionIg" ADD COLUMN {nombre} {tipo}')
        con.commit()
    finally:
        con.close()


def ensure_idea_usuario_column() -> None:
    """Tabla de ideas creada antes de que fueran por usuario: agrega la columna
    y asigna las huérfanas a Franco. Cubre SQLite (local) y Postgres (server)."""
    from src.db import DB_SCHEMA, ES_POSTGRES

    if ES_POSTGRES:
        import psycopg2
        from src.db import _postgres_kwargs

        kw = _postgres_kwargs()
        conn = psycopg2.connect(
            user=kw["user"], password=kw["password"], host=kw["host"], port=kw["port"],
            dbname=kw["database"], **({"sslmode": kw["sslmode"]} if "sslmode" in kw else {}),
        )
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name='ideas'",
                        (DB_SCHEMA,),
                    )
                    if cur.fetchone() is None:
                        return  # la crea Pony con la columna incluida
                    cur.execute(
                        f'ALTER TABLE "{DB_SCHEMA}".ideas ADD COLUMN IF NOT EXISTS usuario INTEGER REFERENCES "{DB_SCHEMA}".usuarios(id)'
                    )
                    cur.execute(
                        f'UPDATE "{DB_SCHEMA}".ideas SET usuario = (SELECT id FROM "{DB_SCHEMA}".usuarios WHERE username = %s) WHERE usuario IS NULL',
                        (_LOCAL_USERNAME,),
                    )
        finally:
            conn.close()
        return

    filename = config("DB_FILENAME", default="data/atv_ops.db")
    if filename in {":memory:", ":sharedmemory:"}:
        return
    path = Path(filename)
    if not path.is_absolute():
        path = _BACKEND_ROOT / path
    if not path.exists():
        return
    con = sqlite3.connect(path)
    try:
        tablas = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "Idea" not in tablas:
            return
        cols = {row[1] for row in con.execute("PRAGMA table_info(Idea)")}
        if "usuario" not in cols:
            con.execute("ALTER TABLE Idea ADD COLUMN usuario INTEGER REFERENCES Usuario(id)")
        if "Usuario" in tablas:
            con.execute(
                "UPDATE Idea SET usuario = (SELECT id FROM Usuario WHERE username = ?) WHERE usuario IS NULL",
                (_LOCAL_USERNAME,),
            )
        con.commit()
    finally:
        con.close()


def _sigue_en_atv(usuario: Usuario) -> None:
    """Quien dejó ATV no entra más: la cuenta queda para que Backbone siga mostrando lo suyo."""
    if usuario.baja is not None:
        raise HTTPException(status_code=403, detail="Esa cuenta ya no tiene acceso a ATV Ops.")


class AuthServices:
    def ensure_local_user(self) -> None:
        """Crea los usuarios locales de desarrollo que todavía no existan."""
        ensure_usuario_rol_column()
        with db_session:
            for username, env_var, dev_default, nombre, rol in _USUARIOS_SEMILLA:
                existente = Usuario.get(username=username)
                if existente is None:
                    password = _password_semilla(env_var, dev_default)
                    if password is None:
                        logging.getLogger("atv_ops").warning(
                            "Usuario %s no sembrado: falta %s en el .env.", username, env_var
                        )
                        continue
                    Usuario(
                        username=username,
                        password_hash=_hash_password(password),
                        nombre=nombre,
                        rol=rol,
                    )
                    continue
                # Dev local: franco siempre admin; los demás conservan su rol si es válido.
                if username == _LOCAL_USERNAME:
                    existente.rol = _LOCAL_ROL
                elif not getattr(existente, "rol", None) or existente.rol not in ROLES_VALIDOS:
                    existente.rol = rol
                # La clave del .env manda: si cambió, se actualiza al arrancar.
                deseada = (config(env_var, default="") or "").strip()
                if deseada and not _verify_password(deseada, existente.password_hash):
                    existente.password_hash = _hash_password(deseada)
                    logging.getLogger("atv_ops").info("Clave de %s actualizada desde %s.", username, env_var)

    def login(self, username: str, password: str) -> dict:
        with db_session:
            usuario = Usuario.get(username=username.strip())
            if usuario is None or not _verify_password(password, usuario.password_hash):
                raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos.")
            _sigue_en_atv(usuario)
            return _emitir_token(usuario)

    def login_google(self, credencial: str) -> dict:
        """Entra quien tenga ese mail cargado en el equipo. El primer ingreso ata la cuenta."""
        from src.services.daily_services import usuario_por_email

        datos = _verificar_google(credencial)
        with db_session:
            usuario = usuario_por_email(datos["email"])
            if usuario is None:
                raise HTTPException(
                    status_code=403,
                    detail=f"{datos['email']} no está en el equipo de ATV Ops. Pedile a Franco que lo agregue.")
            if usuario.google_sub and usuario.google_sub != datos["sub"]:
                raise HTTPException(status_code=403, detail="Esa cuenta de Google no coincide con la registrada.")
            _sigue_en_atv(usuario)
            usuario.google_sub = datos["sub"]
            if datos.get("foto"):
                usuario.foto_url = datos["foto"]
            _CACHE_SESION.pop(usuario.id, None)
            return _emitir_token(usuario)

    def entrar_como(self, admin: dict, username: str) -> dict:
        """Franco entra a la cuenta de cualquiera para ver y cargar lo que esa persona ve."""
        if admin.get("rol") != "admin" or admin.get("por"):
            raise HTTPException(status_code=403, detail="Solo un admin puede entrar como otra persona.")
        with db_session:
            usuario = Usuario.get(username=username)
            if usuario is None:
                raise HTTPException(status_code=404, detail="No existe esa persona.")
            _sigue_en_atv(usuario)
            return _emitir_token(usuario, por=admin["username"])

    def usuario_desde_token(self, token: str) -> dict:
        try:
            payload = jwt.decode(token, _secret(), algorithms=["HS256"])
            user_id = int(payload["sub"])
            por = payload.get("por")
        except (jwt.InvalidTokenError, KeyError, ValueError, TypeError):
            raise HTTPException(status_code=401, detail="Sesión inválida o vencida.")

        # Caché en memoria: el frontend relee los chats cada 15 s y cada request
        # valida la sesión. Sin esto, cada relectura es una consulta a la base
        # (que en el server es Neon y cobra por tiempo despierto).
        ahora = time.monotonic()
        cacheado = _CACHE_SESION.get(user_id)
        if cacheado and ahora - cacheado[0] < _CACHE_SESION_SEGUNDOS:
            return {**cacheado[1], "por": por}

        with db_session:
            usuario = Usuario.get(id=user_id)
            if usuario is None or usuario.baja is not None:
                _CACHE_SESION.pop(user_id, None)
                raise HTTPException(status_code=401, detail="Sesión inválida o vencida.")
            datos = _to_response(usuario)
        _CACHE_SESION[user_id] = (ahora, datos)
        return {**datos, "por": por}


def ensure_usuario_equipo_columns() -> None:
    """El equipo entra con Google y arma el organigrama de Backbone: columnas nuevas en usuarios."""
    _agregar_columnas("usuarios", "Usuario", [
        ("emails", "TEXT"), ("google_sub", "TEXT"), ("foto_url", "TEXT"), ("cargo", "TEXT"),
        ("area", "TEXT"), ("jefe", "TEXT"), ("daily", "BOOLEAN DEFAULT FALSE NOT NULL"),
        ("orden", "INTEGER DEFAULT 0 NOT NULL"), ("whatsapp", "TEXT"), ("baja", "DATE"),
    ])


def ensure_theo_columns() -> None:
    """Etiquetar al equipo llegó después de crear las tablas de Theo."""
    _agregar_columnas("theo_envios", "TheoEnvio", [("etiquetar", "BOOLEAN DEFAULT FALSE NOT NULL")])
    _agregar_columnas("theo_mensajes", "TheoMensaje", [("etiquetar", "BOOLEAN DEFAULT FALSE NOT NULL")])


def ensure_daily_columns() -> None:
    """"Pasar a mañana" llegó después: la copia del día siguiente sabe de qué tarea viene.
    `hasta`: una tarea que sale del rol a mitad de semana deja de pedirse sin borrar lo marcado."""
    _agregar_columnas("daily_tareas_semana", "TareaSemana", [("pasada_de", "INTEGER"), ("hasta", "DATE")])


def ensure_pitch_setting_columns() -> None:
    """`borrado_at` llegó después de crear la tabla de pitches: borrar es esconder."""
    _agregar_columnas("pitches_setting", "PitchSetting", [("borrado_at", "TIMESTAMP")])
