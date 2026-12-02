"""Daily, semana por rol, Backbone y el chequeo de Theo de las 23:00."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from src.controllers.auth_controller import get_current_user
from src.controllers.webhooks_controller import _agente
from src.services import daily_importar_services as importar
from src.services import daily_services as svc

router = APIRouter()


class TareaNueva(BaseModel):
    semana: str
    texto: str
    tipo: str = "desplazamiento"
    dia: int | None = None  # 0=lunes … 4=viernes; sin día = abierta en la semana


class TareaEdicion(BaseModel):
    texto: str | None = None
    tipo: str | None = None


class Marca(BaseModel):
    tarea_id: int
    estado: str | None = None
    motivo: str | None = None


class DiaGuardado(BaseModel):
    fecha: str
    marcas: list[Marca]
    parcial: bool = False


class Importacion(BaseModel):
    """El documento del domingo: su link de Google Docs o su texto pegado."""

    url: str | None = None
    texto: str | None = None


class TareaImportada(BaseModel):
    texto: str
    tipo: str = "velocidad"
    dia: int | None = None


class Lote(BaseModel):
    semana: str
    tareas: list[TareaImportada]


class TareaRolIn(BaseModel):
    id: int | None = None
    texto: str
    frecuencia: str
    dia: int | None = None
    destinatario: str | None = None


class PersonaEdicion(BaseModel):
    nombre: str | None = None
    cargo: str | None = None
    area: str | None = None
    jefe: str | list[str] | None = None
    daily: bool | None = None
    emails: list[str] | None = None
    whatsapp: str | None = None
    baja: bool | None = None
    rol: str | None = None


class PersonaNueva(BaseModel):
    nombre: str
    rol: str = "operaciones"
    cargo: str | None = None
    area: str = "ventas"
    jefe: str | list[str] | None = None
    daily: bool = True
    emails: list[str] = []
    whatsapp: str | None = None


def _ve_backbone(user: dict) -> dict:
    if user.get("rol") not in svc.ROLES_BACKBONE:
        raise HTTPException(status_code=403, detail="Backbone es de dirección.")
    return user


def _admin(user: dict) -> dict:
    """Editan el equipo (mails, cargos, tareas del rol) admin y sistemas/ops; founder no."""
    if user.get("rol") not in ("admin", "operaciones"):
        raise HTTPException(status_code=403, detail="El equipo lo editan sistemas y operaciones.")
    return user


# ---------------------------------------------------------------- mi daily


@router.get("/semana")
def mi_semana(semana: str | None = None, user: dict = Depends(get_current_user)):
    return svc.ver_semana(user["username"], svc._parse_fecha(semana, "semana"))


@router.post("/tareas")
def agregar(body: TareaNueva, user: dict = Depends(get_current_user)):
    return svc.agregar_tarea(user["username"], svc._parse_fecha(body.semana, "semana"), body.texto, body.tipo, body.dia)


@router.patch("/tareas/{tarea_id}")
def editar(tarea_id: int, body: TareaEdicion, user: dict = Depends(get_current_user)):
    return svc.editar_tarea(user["username"], tarea_id, body.texto, body.tipo)


@router.delete("/tareas/{tarea_id}")
def borrar(tarea_id: int, user: dict = Depends(get_current_user)):
    svc.borrar_tarea(user["username"], tarea_id)
    return {"ok": True}


@router.post("/importar")
def importar_documento(body: Importacion, user: dict = Depends(get_current_user)):
    """Lee el documento y propone las tareas repartidas por día. No guarda nada."""
    return importar.proponer(body.url, body.texto)


@router.post("/tareas/lote")
def agregar_lote(body: Lote, user: dict = Depends(get_current_user)):
    """Carga la propuesta ya revisada. Devuelve la semana al día, como la ve la pantalla."""
    semana = svc._parse_fecha(body.semana, "semana")
    puestas = svc.agregar_tareas(user["username"], semana, [t.model_dump() for t in body.tareas])
    return {"cargadas": puestas, "semana": svc.ver_semana(user["username"], semana)}


@router.put("/dia")
def guardar_dia(body: DiaGuardado, user: dict = Depends(get_current_user)):
    return svc.guardar_dia(user["username"], svc._parse_fecha(body.fecha), [m.model_dump() for m in body.marcas],
                           parcial=body.parcial)


# ---------------------------------------------------------------- Backbone


@router.get("/backbone")
def backbone(semana: str | None = None, user: dict = Depends(get_current_user)):
    _ve_backbone(user)
    datos = svc.backbone(svc._parse_fecha(semana, "semana"))
    # Los motivos de lo que no se hizo los ve solo Juan.
    return datos if user.get("rol") == "founder" else svc.sin_motivos(datos)


@router.get("/equipo")
def equipo(todos: bool = False, user: dict = Depends(get_current_user)):
    """`todos` suma a los que ya no están en ATV: solo los necesita la pantalla que los edita."""
    _ve_backbone(user)
    return svc.listar_equipo(todos)


def _rol_admin_solo_admin(user: dict, rol_nuevo: str | None, rol_actual: str | None = None) -> None:
    """Operaciones edita el equipo, pero dar o sacar el rol admin es solo de admin."""
    if user.get("rol") != "admin" and "admin" in (rol_nuevo, rol_actual) and rol_nuevo != rol_actual:
        raise HTTPException(status_code=403, detail="El rol admin lo da o lo saca solo un admin.")


@router.post("/equipo")
def crear_persona(body: PersonaNueva, user: dict = Depends(get_current_user)):
    _admin(user)
    _rol_admin_solo_admin(user, body.rol)
    return svc.crear_persona(body.model_dump())


@router.patch("/equipo/{username}")
def editar_persona(username: str, body: PersonaEdicion, user: dict = Depends(get_current_user)):
    _admin(user)
    datos = body.model_dump(exclude_unset=True)
    if datos.get("rol"):
        _rol_admin_solo_admin(user, datos["rol"], svc.rol_de(username))
    return svc.actualizar_persona(username, datos)


@router.get("/equipo/{username}/rol")
def ver_rol(username: str, user: dict = Depends(get_current_user)):
    _ve_backbone(user)
    return svc.tareas_rol(username)


@router.put("/equipo/{username}/rol")
def guardar_rol(username: str, body: list[TareaRolIn], user: dict = Depends(get_current_user)):
    _admin(user)
    return svc.guardar_tareas_rol(username, [t.model_dump() for t in body])


# ---------------------------------------------------------------- Theo


@router.get("/theo")
def theo(request: Request, fecha: str | None = None):
    """Theo (X-Agent-Key) a las 23:00: quién guardó su daily hoy y el mensaje ya armado."""
    _agente(request)
    return svc.theo(svc._parse_fecha(fecha))
