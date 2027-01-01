"""What a Claude Code task changed, and how it reaches the project: all of it or nothing, and only as it was reviewed."""
import hashlib
import unicodedata
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from . import activity
from .catalog import AppError

MAX_DIFF = 200_000  # Characters shown.
_LABELS = {"A": "nuevo", "D": "borrado"}
_lock = Lock()  # git allows one change of an index at a time, and a task is accepted once.


@dataclass(frozen=True)
class Review:
    files: tuple[tuple[str, str], ...]  # Path and what happened to it.
    diff: str
    digest: str  # Of everything, not only of what is shown.
    ignored: tuple[str, ...] = ()  # Written, but git leaves it out.

    def public(self) -> dict:
        return {"files": [{"path": visible(path), "change": change} for path, change in self.files],
                "diff": self.diff, "digest": self.digest, "ignored": [visible(path) for path in self.ignored]}


def visible(text: str) -> str:
    """Invisible characters can make a line look different from what it does."""
    return "".join(char if char in "\n\t" or unicodedata.category(char) not in {"Cc", "Cf"}
                   else f"\\u{ord(char):04x}" for char in text)


def _shown(text: str) -> str:
    text = visible(text)
    return text if len(text) <= MAX_DIFF else text[:MAX_DIFF] + "\n[… Hay más. Revisa el resto en la carpeta de la tarea.]"


def _git(folder: Path, *arguments: str) -> str:
    output = activity.git(folder, *arguments, limit=30)
    if output is None:
        raise AppError(f"git no pudo leer los cambios de {folder}.")
    return output


def _repository(folder: Path, base: str, patch: Path) -> Review:
    _git(folder, "add", "-A")  # In the index of the copy, not in the one of the project.
    parts = _git(folder, "diff", "--cached", "--name-status", "-z", "--no-renames", base).split("\0")
    files = tuple((path, _LABELS.get(change, "cambiado")) for change, path in zip(parts[::2], parts[1::2], strict=False))
    _git(folder, "diff", "--cached", "--binary", "--no-renames", "--no-ext-diff", "--no-textconv", "--no-color", "-U3",
         "--src-prefix=a/", "--dst-prefix=b/", f"--output={patch}", base)
    data = patch.read_bytes()
    ignored = tuple(line[3:] for line in _git(folder, "status", "--porcelain", "-z", "--ignored").split("\0")
                    if line.startswith("!! "))
    return Review(files, _shown(data.decode("utf-8", "replace")), hashlib.sha256(data).hexdigest(), ignored)


def _folder(folder: Path) -> Review:
    files, pieces, digest = [], [], hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        name, data = str(path.relative_to(folder)), path.read_bytes()
        files.append((name, "nuevo"))
        digest.update(f"{len(name.encode())}:{name}:{len(data)}:".encode() + data)
        try:
            text = "\n".join("+" + line for line in data.decode().splitlines())
        except UnicodeDecodeError:
            text = f"[Archivo binario de {len(data)} bytes]"
        pieces.append(f"+++ {name}\n{text}")
    return Review(tuple(files), _shown("\n\n".join(pieces)), digest.hexdigest())


def _read(row, patch: Path) -> Review:
    folder = Path(row["folder"])
    try:
        if not folder.is_dir():
            return Review((), "", "")
        return _repository(folder, row["base"], patch) if row["base"] else _folder(folder)
    except OSError as exc:
        raise AppError(f"No pude leer los cambios de {folder}.") from exc


def read(row) -> Review:
    with _lock, TemporaryDirectory(prefix="kore-") as temp:
        return _read(row, Path(temp) / "patch")


def apply(row, digest: str) -> Review:
    """Bring the reviewed changes to the project. Nothing is written if something does not fit."""
    with _lock, TemporaryDirectory(prefix="kore-") as temp:
        patch = Path(temp) / "patch"
        review = _read(row, patch)
        if not review.files:
            raise AppError("Esa tarea no tiene cambios que aceptar.")
        if review.digest != digest:
            raise AppError("Los archivos de la tarea cambiaron desde que los revisaste. Revísalos de nuevo.")
        if row["base"]:
            _apply_patch(Path(row["path"]), row["branch"], review, patch)
        else:
            _copy(Path(row["folder"]), Path(row["path"]), [path for path, _ in review.files])
        return review


def _apply_patch(project: Path, branch: str, review: Review, patch: Path) -> None:
    current = (activity.git(project, "symbolic-ref", "--short", "-q", "HEAD") or "").strip()
    if current != branch:
        raise AppError(f"La tarea partió de la rama {branch} y {project.name} está en {current or 'ninguna'}. "
                       "Cambia de rama y vuelve a aceptarla. No toqué nada.")
    status = _git(project, "status", "--porcelain", "-z", "-uall", "--no-renames").split("\0")
    mine = {line[3:] for line in status if line} & {path for path, _ in review.files}
    if mine:
        raise AppError("Tienes cambios sin commit en archivos de esta tarea: " + ", ".join(map(visible, sorted(mine)[:10]))
                       + ". Guárdalos en un commit y vuelve a aceptarla. No toqué nada.")
    # git checks the whole patch before it writes the first file.
    if activity.git(project, "apply", "--whitespace=nowarn", str(patch), limit=60) is None:
        raise AppError(f"Los cambios chocan con lo que hay ahora en {project.name}. No toqué nada: pásalos a mano "
                       "o encarga la tarea de nuevo.")


def _copy(folder: Path, project: Path, names: list[str]) -> None:
    root = project.resolve()
    for name in names:
        target = project / name
        if target.is_symlink() or target.exists():
            raise AppError(f"Ya existe {visible(name)} en {project.name}. No sobrescribo nada ni copié ningún archivo.")
        if not target.parent.resolve().is_relative_to(root):
            raise AppError(f"{visible(name)} quedaría fuera de {project.name}. No copié nada.")
    made: list[Path] = []
    try:
        for name in names:
            target = project / name
            for parent in reversed(target.relative_to(project).parents[:-1]):
                if not (project / parent).exists():
                    (project / parent).mkdir()
                    made.append(project / parent)
            with target.open("xb") as stream:
                made.append(target)
                stream.write((folder / name).read_bytes())
    except OSError as exc:
        for path in reversed(made):
            with suppress(OSError):
                path.rmdir() if path.is_dir() else path.unlink()
        raise AppError(f"No pude copiar los archivos a {project.name}. Retiré los que ya había copiado.") from exc
