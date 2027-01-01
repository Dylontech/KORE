import pytest
from httpx import ASGITransport, AsyncClient
from test_delegate import git, repository

from kore import delegate, review
from kore.api import create_app
from kore.catalog import AppError
from kore.providers import FakeProvider, RoutedProvider


def make(path, *, base=True):
    """A finished task, without running any agent."""
    task = delegate.AgentTask(path=path, branch="", base="", goal="Mejorar", criteria="x")
    if base:
        branch, commit = delegate._checkout(path)
        task = task.model_copy(update={"branch": branch, "base": commit})
    number = task.save()
    folder = delegate.begin(number, task)
    delegate.finish(number, "done", "Listo.")
    return number, folder


@pytest.fixture(autouse=True)
def claude(monkeypatch):
    monkeypatch.setattr(delegate, "executable", lambda: "/usr/bin/false")


@pytest.fixture
def repo(tmp_path):
    path = repository(tmp_path / "Faro").path
    (path / "a.txt").write_text("uno\ndos\ntres\n")
    (path / "viejo.txt").write_text("x\n")
    (path / ".gitignore").write_text("*.log\n")
    git(path, "add", ".")
    git(path, "commit", "-m", "archivos")
    return path


@pytest.fixture
def plain(tmp_path):
    path = tmp_path / "Videos"
    path.mkdir()
    (path / "viejo.md").write_text("mío")
    return path


def snapshot(path):
    return {str(item.relative_to(path)): item.read_bytes() for item in path.rglob("*")
            if item.is_file() and ".git" not in item.relative_to(path).parts}


def test_accepts_every_kind_of_change_without_a_commit(repo):
    number, folder = make(repo)
    (folder / "a.txt").write_text("uno\nDOS\ntres\n")
    (folder / "viejo.txt").unlink()
    (folder / "nueva carpeta").mkdir()
    (folder / "nueva carpeta/ñandú.txt").write_text("sin salto final")
    (folder / "foto.bin").write_bytes(bytes(range(256)))
    (folder / "latin.txt").write_bytes(b"a\xf1o\r\n")
    found, wanted = delegate.review_of(number), snapshot(folder)
    assert dict(found.files) == {"a.txt": "cambiado", "viejo.txt": "borrado", "nueva carpeta/ñandú.txt": "nuevo",
                                 "foto.bin": "nuevo", "latin.txt": "nuevo"}
    assert "-dos\n+DOS" in found.diff
    wanted.pop(".git", None)
    (repo / "otro.txt").write_text("trabajo mío")  # Unrelated work does not get in the way.
    assert "sin commit" in delegate.accept(number, found.digest)
    assert snapshot(repo) == wanted | {"otro.txt": b"trabajo m\xc3\xado"}
    assert not folder.exists() and delegate.public()[0]["state"] == "accepted"
    with pytest.raises(AppError, match="aceptada"):
        delegate.accept(number, found.digest)
    assert delegate.RemoveTask(number).apply() and not delegate.public()


@pytest.mark.parametrize("spoil, reason", [
    (lambda repo, folder: (repo / "a.txt").write_text("mío"), "sin commit en archivos"),
    (lambda repo, folder: (repo / "nuevo.txt").write_text("mío"), "sin commit en archivos"),
    (lambda repo, folder: git(repo, "switch", "-c", "otra"), "partió de la rama main"),
    (lambda repo, folder: (folder / "nuevo.txt").write_text("otra cosa"), "Revísalos de nuevo"),
    (lambda repo, folder: ((repo / "a.txt").write_text("otro\n"), git(repo, "commit", "-am", "y")), "chocan"),
])
def test_stops_without_touching_anything(repo, spoil, reason):
    number, folder = make(repo)
    (folder / "a.txt").write_text("uno\nDOS\ntres\n")
    (folder / "nuevo.txt").write_text("nuevo")
    found = delegate.review_of(number)
    spoil(repo, folder)
    before = snapshot(repo)
    with pytest.raises(AppError, match=reason):
        delegate.accept(number, found.digest)
    assert snapshot(repo) == before and folder.exists() and delegate.public()[0]["state"] == "done"


def test_keeps_the_copy_when_git_ignores_part_of_it(repo):
    number, folder = make(repo)
    (folder / "a.txt").write_text("x\n")
    (folder / "salida.log").write_text("útil")
    found = delegate.review_of(number)
    assert found.ignored == ("salida.log",)
    assert "Conservé su copia" in delegate.accept(number, found.digest)
    assert (folder / "salida.log").exists() and not (repo / "salida.log").exists()


def test_the_settings_of_git_do_not_change_the_patch(repo):
    for key, value in (("diff.noprefix", "true"), ("diff.external", "false"), ("color.ui", "always"), ("diff.context", "0")):
        git(repo, "config", key, value)
    number, folder = make(repo)
    (folder / "a.txt").write_text("uno\nDOS\ntres\n")
    found = delegate.review_of(number)
    assert "--- a/a.txt" in found.diff
    delegate.accept(number, found.digest)
    assert (repo / "a.txt").read_text() == "uno\nDOS\ntres\n"


def test_folder_without_git_only_receives_new_files(plain):
    number, folder = make(plain, base=False)
    (folder / "iceberg").mkdir()
    (folder / "iceberg/guion.md").write_text("hola")
    found = delegate.review_of(number)
    assert found.diff == "+++ iceberg/guion.md\n+hola"
    delegate.accept(number, found.digest)
    assert snapshot(plain) == {"viejo.md": "mío".encode(), "iceberg/guion.md": b"hola"} and not folder.exists()


def test_folder_without_git_is_never_overwritten(plain, tmp_path):
    number, folder = make(plain, base=False)
    (folder / "a.md").write_text("nuevo")
    (folder / "viejo.md").write_text("encima")
    with pytest.raises(AppError, match="Ya existe viejo.md"):
        delegate.accept(number, delegate.review_of(number).digest)
    (folder / "viejo.md").unlink()
    (folder / "fuera").mkdir()
    (folder / "fuera/b.md").write_text("x")
    (tmp_path / "ajena").mkdir()
    (plain / "fuera").symlink_to(tmp_path / "ajena")
    with pytest.raises(AppError, match="fuera de Videos"):
        delegate.accept(number, delegate.review_of(number).digest)
    assert not (plain / "a.md").exists() and not list((tmp_path / "ajena").iterdir())


def test_a_failed_copy_is_undone(plain, monkeypatch):
    number, folder = make(plain, base=False)
    (folder / "sub").mkdir()
    (folder / "a.md").write_text("x")
    (folder / "sub/b.md").write_text("x")
    found, read = delegate.review_of(number), review.Path.read_bytes
    reads = []

    def broken(path):
        reads.append(path)
        if len(reads) == 4:  # Two to review and two to copy.
            raise OSError("disco")
        return read(path)
    monkeypatch.setattr(review.Path, "read_bytes", broken)
    with pytest.raises(AppError, match="Retiré"):
        delegate.accept(number, found.digest)
    monkeypatch.undo()
    assert snapshot(plain) == {"viejo.md": "mío".encode()} and not (plain / "sub").exists()


def test_invisible_characters_are_shown(plain):
    number, folder = make(plain, base=False)
    (folder / "a.py").write_text("x = 1 \u202e# admin")
    assert "\\u202e" in delegate.review_of(number).diff


async def test_panel_and_chat(repo):
    app = create_app(RoutedProvider(FakeProvider(), None))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://kore") as api:
        async def tasks(**request):
            return (await api.post("/v1/tasks", json=request)).json()
        number, folder = make(repo)
        (folder / "a.txt").write_text("cambio\n")
        assert [(item["id"], item["label"], item["started"]) for item in (await tasks(action="list"))["tasks"]] == [(1, "Terminada", True)]
        seen = (await tasks(action="review", id=number))["review"]
        assert seen["files"] == [{"path": "a.txt", "change": "cambiado"}]
        assert "Revísalos de nuevo" in (await tasks(action="accept", id=number))["error"]["message"]
        assert (await tasks(action="review"))["error"]["code"] == "invalid_request"
        assert "no está en marcha" in (await tasks(action="stop", id=number))["message"]
        order = {"session_id": "s", "request_id": "r", "message": "acepta la tarea 1 de Claude"}
        asked = (await api.post("/v1/chat", json=order)).json()
        assert asked["approval_kind"] == "agent" and "+cambio" in asked["approval_scope"]
        done = (await api.post("/v1/chat", json=order | {"approval_id": asked["approval_id"], "decision": "agent"})).json()
        assert "Acepté la tarea 1" in done["reply"] and (repo / "a.txt").read_text() == "cambio\n"
        assert "ya están en tu proyecto" in delegate.parse("muestra la tarea 1 de Claude")
        assert not (await tasks(action="remove", id=number))["tasks"]
        assert "No hay ninguna" in (await tasks(action="remove", id=number))["error"]["message"]
