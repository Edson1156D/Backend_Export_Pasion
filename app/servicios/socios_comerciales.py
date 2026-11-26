MIN_NOMBRE = 3
MAX_NOMBRE = 255
MIN_PAIS = 2
MAX_PAIS = 120


class ReglaSocio(Exception):
    def __init__(self, codigo: int, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje


def desde_fila(fila: dict) -> dict | None:
    nombre = " ".join((fila.get("name") or "").split())
    pais = " ".join((fila.get("country") or "").split())
    if not nombre or not pais:
        return None
    return {"id": fila["id"], "nombre": nombre, "pais": pais}


def listar(filas: list[dict]) -> list[dict]:
    socios = (desde_fila(fila) for fila in filas)
    return sorted((s for s in socios if s), key=lambda s: s["id"])


def por_id(socio_id: int, socios: list[dict]) -> dict | None:
    return next((s for s in socios if s["id"] == socio_id), None)


def por_nombre(nombre: str | None, socios: list[dict]) -> dict | None:
    buscado = " ".join((nombre or "").split()).lower()
    return next((s for s in socios if " ".join(s["nombre"].split()).lower() == buscado), None)


def validar_nuevo(nombre: str | None, pais: str | None, existentes: list[dict]) -> tuple[str, str]:
    limpio = " ".join((nombre or "").split())
    pais_limpio = " ".join((pais or "").split())
    if len(limpio) < MIN_NOMBRE:
        raise ReglaSocio(422, f"El nombre debe tener al menos {MIN_NOMBRE} caracteres")
    if len(limpio) > MAX_NOMBRE:
        raise ReglaSocio(422, f"El nombre no puede superar los {MAX_NOMBRE} caracteres")
    if ";" in limpio:
        raise ReglaSocio(422, "El nombre no puede contener el signo ';'")
    if not (MIN_PAIS <= len(pais_limpio) <= MAX_PAIS):
        raise ReglaSocio(422, f"El país debe tener entre {MIN_PAIS} y {MAX_PAIS} caracteres")
    if por_nombre(limpio, existentes) is not None:
        raise ReglaSocio(409, "Ya existe un socio con ese nombre")
    return limpio, pais_limpio
