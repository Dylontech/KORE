"""Local, typed file operations. The planner supplies data, never commands."""
import ctypes
import errno
import json
import os
import secrets
import stat
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .policy import file_allowed
from .providers import ProviderError


class FileError(Exception):
    pass


@contextmanager
def file_errors():
    try:
        yield
    except FileError as exc:
        raise ProviderError("file_error", str(exc)) from exc
    except UnicodeError as exc:
        raise ProviderError("file_error", "El texto no tiene una codificación UTF-8 válida.") from exc
    except OSError as exc:
        message = {
            errno.ENOENT: "No se encontró la carpeta de trabajo o la ruta cambió.",
            errno.EACCES: "No tengo permisos de acceso en esa ubicación.",
            errno.EPERM: "El sistema no permite esta operación.",
            errno.EROFS: "La ubicación es de solo lectura.",
            errno.ENOSPC: "No hay suficiente espacio disponible.",
            errno.ENAMETOOLONG: "El nombre o la ruta son demasiado largos.",
            errno.EXDEV: "No se puede mover entre sistemas de archivos distintos.",
            errno.EEXIST: "El destino ya existe. Elige otro nombre.",
        }.get(exc.errno, f"No se pudo completar la operación (error del sistema: {exc.errno}).")
        raise ProviderError("file_error", message) from exc


class FileAction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    action: Literal["create", "mkdir", "write", "append", "replace", "copy", "move", "delete"]
    path: str = Field(min_length=1, max_length=4096)
    destination: str | None = Field(None, min_length=1, max_length=4096)
    content: str | None = Field(None, max_length=32000)
    find: str | None = Field(None, min_length=1, max_length=32000)

    @model_validator(mode="after")
    def check_arguments(self):
        if ((self.action in {"copy", "move"}) != (self.destination is not None)
                or (self.action in {"create", "write", "append", "replace"}) != (self.content is not None)
                or (self.action == "replace") != (self.find is not None)):
            raise ValueError("Argumentos incompatibles")
        return self


def parse_action(reply: str) -> FileAction | None:
    text = reply.strip()
    if text.startswith("```json") and text.endswith("```"):
        text = text[7:-3].strip()
    if not text.startswith(("{", "[")):
        return None  # A clarification or a text answer is never executable.
    try:
        return FileAction.model_validate_json(text)
    except ValidationError as exc:
        raise FileError("La API no propuso una operación de archivo válida. No hice cambios.") from exc


_USER_FOLDERS = {
    "DOCUMENTS": ("Documentos", "Documents"),
    "DOWNLOAD": ("Descargas", "Downloads"),
    "DESKTOP": ("Escritorio", "Desktop"),
    "PICTURES": ("Imágenes", "Imagenes", "Pictures"),
    "MUSIC": ("Música", "Musica", "Music"),
    "VIDEOS": ("Videos", "Vídeos"),
}


def _user_folder(root: Path, name: str) -> Path:
    """Translate only missing top-level aliases, never a filename or an existing link."""
    folder = root / name
    key = next((key for key, names in _USER_FOLDERS.items()
                if any(name.casefold() == alias.casefold() for alias in names)), None)
    if not key or os.path.lexists(folder):
        return folder
    if root == Path.home():
        config = Path(os.getenv("XDG_CONFIG_HOME") or root / ".config") / "user-dirs.dirs"
        try:
            lines = config.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            lines = []
        for line in lines:
            field, _, value = line.partition("=")
            if field.strip() != f"XDG_{key}_DIR":
                continue
            # Read the XDG setting as data; do not source shell code or resolve links.
            value = value.strip().strip('"')
            target = root / value[6:] if value.startswith("$HOME/") else Path(value)
            if (not target.is_relative_to(root) or target == root or ".." in target.parts
                    or any(unicodedata.category(c).startswith("C") for c in value)):
                raise FileError(f"La carpeta configurada para {name} no está disponible dentro de {root}.")
            return target
    candidates = [root / alias for alias in _USER_FOLDERS[key] if os.path.lexists(root / alias)]
    if len(candidates) > 1:
        raise FileError(f"Hay varias carpetas para {name}. Indica el nombre exacto.")
    return candidates[0] if candidates else folder


def _path(root: Path, value: str) -> Path:
    if (value != value.strip() or any(unicodedata.category(c).startswith("C") for c in value)
            or ".." in Path(value).parts or (value.startswith("~") and not value.startswith("~/"))):
        raise FileError("Ruta no válida.")
    path = root / Path(value).expanduser()
    if path == root or not path.is_relative_to(root):
        raise FileError(f"La ruta debe estar dentro de {root}.")
    parts = path.relative_to(root).parts
    if len(parts) > 1:
        path = _user_folder(root, parts[0]).joinpath(*parts[1:])
    if not file_allowed(root, path):
        raise FileError("Kore no puede operar sobre rutas privadas o de configuración.")
    return path


@contextmanager
def _parent(root: Path, path: Path):
    # Walk from the trusted root without following links, including during execution.
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    current = root
    fd = os.open(root, flags)
    try:
        for part in path.relative_to(root).parts[:-1]:
            current = current / part
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError as exc:
                raise FileError(
                    f"No existe la carpeta {current}. Corrige la ruta o pide crear la carpeta primero."
                ) from exc
            except NotADirectoryError as exc:
                raise FileError(f"{current} no es una carpeta válida. No se admiten enlaces.") from exc
            except PermissionError as exc:
                raise FileError(f"No tengo permiso para acceder a {current}.") from exc
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _snapshot(fd: int, name: str, *, new: bool) -> tuple[int, ...]:
    parent = os.fstat(fd)
    identity = (parent.st_dev, parent.st_ino)
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        if new:
            return identity
        raise FileError(f"No existe el archivo «{name}». Revisa el nombre y la ruta.") from None
    if new:
        raise FileError(f"«{name}» ya existe. Elige otro nombre para no sobrescribirlo.")
    if not stat.S_ISREG(info.st_mode):
        raise FileError("Solo se admiten archivos normales, sin enlaces ni dispositivos.")
    return (*identity, info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns, info.st_mtime_ns)


def _move(src: int, name: str, dst: int, target: str) -> None:
    # Linux renameat2(RENAME_NOREPLACE): never overwrite a concurrent creation.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(src, os.fsencode(name), dst, os.fsencode(target), 1) != 0:
        raise OSError(ctypes.get_errno(), "renameat2")


def _trash(root: Path):
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        try:
            os.mkdir(".kore-trash", 0o700, dir_fd=fd)
        except FileExistsError:
            pass
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Proposal:
    action: FileAction
    root: Path
    path: Path
    source_state: tuple[int, ...]
    destination: Path | None
    target_state: tuple[int, ...] | None

    @classmethod
    def prepare(cls, action: FileAction):
        root = Path(os.getenv("KORE_FILES_ROOT") or Path.home()).expanduser().resolve(strict=True)
        path = _path(root, action.path)
        with _parent(root, path) as fd:
            source = _snapshot(fd, path.name, new=action.action in {"create", "mkdir"})
        destination = target = None
        if action.destination:
            destination = _path(root, action.destination)
            with _parent(root, destination) as fd:
                target = _snapshot(fd, destination.name, new=True)
        elif action.action == "delete":
            destination = root / ".kore-trash" / f"{secrets.token_hex(12)}-{path.name[:55]}"
        return cls(action, root, path, source, destination, target)

    def preview(self) -> str:
        label = {
            "mkdir": "Crear carpeta", "create": "Crear archivo", "write": "Sobrescribir TODO el archivo",
            "append": "Añadir al final", "replace": "Sustituir una coincidencia exacta",
            "move": "Mover o renombrar", "copy": "Copiar", "delete": "Borrar (mover a la papelera de Kore)",
        }[self.action.action]
        lines = [f"{label}:\n{self.path}"]
        if self.destination:
            lines.append(f"Destino:\n{self.destination}")
        if self.action.find:
            lines.append("Buscar:\n" + json.dumps(self.action.find, ensure_ascii=False))
        if self.action.content is not None:
            lines.append("Contenido (texto JSON):\n" + json.dumps(self.action.content, ensure_ascii=False))
        return "\n\n".join(lines)

    def _check(self, fd: int):
        current = _snapshot(fd, self.path.name, new=self.action.action in {"create", "mkdir"})
        if current != self.source_state:
            raise FileError("La ruta o el archivo cambió. Solicita una propuesta nueva.")

    def apply(self) -> str:
        op = self.action.action
        name = self.path.name
        with _parent(self.root, self.path) as src:
            self._check(src)
            if op == "mkdir":
                os.mkdir(name, 0o700, dir_fd=src)
            elif self.destination:
                if op == "delete":
                    _trash(self.root)
                with _parent(self.root, self.destination) as dst:
                    if op == "delete":
                        info = os.fstat(dst)
                        if info.st_uid != os.getuid() or info.st_mode & 0o077:
                            raise FileError("La papelera de Kore no es privada.")
                    target = self.destination.name
                    state = _snapshot(dst, target, new=True)
                    if self.target_state and state != self.target_state:
                        raise FileError("La carpeta de destino cambió. Vuelve a solicitar la operación.")
                    if op == "copy":
                        self._write(src, dst, target)
                    else:
                        self._check(src)
                        _move(src, name, dst, target)
            else:
                self._write(src, src, name)
        result = f"Cambio realizado: {self.path}"
        if self.destination:
            result += f" → {self.destination}"
        return result

    def _write(self, src: int, dst: int, target: str):
        op = self.action.action
        temp = ".kore-" + secrets.token_hex(16)
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=dst)
        try:
            with os.fdopen(fd, "wb") as out:
                content = self.action.content or ""
                if op not in {"create", "write"}:
                    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                    with os.fdopen(os.open(self.path.name, flags, dir_fd=src), "rb") as original:
                        info = os.fstat(original.fileno())
                        if (info.st_dev, info.st_ino) != self.source_state[2:4]:
                            raise FileError("El archivo cambió.")
                        if op == "replace":
                            data = original.read(8_388_609)
                            if len(data) > 8_388_608:
                                raise FileError("La sustitución admite hasta 8 MiB de texto.")
                            text = data.decode("utf-8")
                            find = self.action.find
                            if not find or text.count(find) != 1:
                                raise FileError("El texto a sustituir debe aparecer exactamente una vez.")
                            content = text.replace(find, content, 1)
                        else:
                            while chunk := original.read(1024 * 1024):
                                out.write(chunk)
                out.write(content.encode("utf-8"))
                if op not in {"copy", "create"}:
                    mode = os.stat(target, dir_fd=dst, follow_symlinks=False).st_mode
                    os.fchmod(out.fileno(), mode & 0o777)
            self._check(src)
            if op in {"copy", "create"}:
                _move(dst, temp, dst, target)
            else:
                os.replace(temp, target, src_dir_fd=dst, dst_dir_fd=dst)
        finally:
            try:
                os.unlink(temp, dir_fd=dst)
            except FileNotFoundError:
                pass
