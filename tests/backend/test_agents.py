import asyncio
import json
import os
import subprocess
import sys

import pytest

from kore import activity, agents, delegate
from kore.catalog import AppError

CLAUDE = f"""#!{sys.executable}
import json, os, pathlib, sys, time
prompt = sys.stdin.read()
order = prompt.lower()
here = pathlib.Path.cwd()
pathlib.Path({{log!r}}).write_text(json.dumps(dict(argv=sys.argv[1:], env=dict(os.environ), prompt=prompt, pid=os.getpid())))
(here / "guion.md").write_text("hola")
if "espera" in order: time.sleep(60)
print(json.dumps(dict(is_error="falla" in order, result="Sin saldo" if "falla" in order else "Escribí el guion.")))
"""


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), "-c", "user.name=x", "-c", "user.email=x@example.com", *args],
                          check=True, capture_output=True, text=True).stdout


class Service:
    def __init__(self, tmp_path):
        self.log, self.notices = tmp_path / "log.json", []
        self.runner = agents.Runner(self.announce)

    async def announce(self, title, body):
        self.notices.append(title)

    async def start(self, goal, path):
        task = delegate.parse(f"encárgale a Claude que {goal} en {path.name}")
        return await self.runner.approve(task)

    async def finish(self, goal, path):
        reply = await self.start(goal, path)
        await self.runner.work
        return reply

    async def called(self):
        for _ in range(250):
            if self.log.exists() and self.log.read_text().endswith("}"):
                return json.loads(self.log.read_text())
            await asyncio.sleep(0.02)
        pytest.fail("Claude Code no se inició")


@pytest.fixture
def service(tmp_path, monkeypatch):
    service = Service(tmp_path)
    fake = tmp_path / "claude-falso"
    fake.write_text(CLAUDE.format(log=str(service.log)))
    fake.chmod(0o700)
    monkeypatch.setattr(delegate, "executable", lambda: str(fake))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config-claude"))
    monkeypatch.setenv("KORE_API_KEY", "privada")
    service.repo, service.folder = tmp_path / "Faro", tmp_path / "Videos"
    service.repo.mkdir()
    service.folder.mkdir()
    (service.folder / "viejo.md").write_text("x")
    git(service.repo, "init", "-b", "main")
    (service.repo / "a.txt").write_text("uno")
    git(service.repo, "add", ".")
    git(service.repo, "commit", "-m", "x")
    monkeypatch.setattr(activity, "recent_projects",
                        lambda limit=30: [activity.Project(service.repo), activity.Project(service.folder)])
    return service


def settings(argv):
    return json.loads(argv[argv.index("--settings") + 1])["permissions"]["deny"]


async def test_repository_task_works_in_a_copy(service):
    hook = service.repo / ".git/hooks/post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch {service.repo}/hook\n")
    hook.chmod(0o700)
    assert "empezó la tarea 1" in await service.finish("escriba un guion", service.repo)
    call = await service.called()
    assert {"--restricted", "--strict-mcp-config"} <= set(call["argv"]) and "--add-dir" not in call["argv"]
    assert call["argv"][call["argv"].index("--tools") + 1] == "Read,Glob,Grep,Edit,Write"
    assert "KORE_API_KEY" not in call["env"] and "Escriba un guion" in call["prompt"]
    assert os.listdir(service.repo) and not (service.repo / "guion.md").exists() and not (service.repo / "hook").exists()
    assert git(service.repo, "status", "--porcelain") == "" and git(service.repo, "branch", "--show-current") == "main\n"
    shown = delegate.parse("muestra la tarea 1 de Claude")
    assert "terminada" in shown and "Escribí el guion." in shown and "guion.md (nuevo)" in shown
    assert service.notices == ["Claude Code terminó la tarea 1"]


async def test_plain_folder_is_read_only(service):
    await service.finish("escriba un guion", service.folder)
    call = await service.called()
    assert call["argv"][call["argv"].index("--add-dir") + 1:] == [str(service.folder)]
    assert settings(call["argv"]) == [f"Edit(/{service.folder}/**)"]
    assert os.listdir(service.folder) == ["viejo.md"]
    assert (delegate.workspace(1) / "guion.md").exists()


async def test_named_skill_is_readable_but_not_writable(service, tmp_path):
    skills = tmp_path / "config-claude/skills"
    (skills / "kore-iceberg").mkdir(parents=True)
    (skills / "kore-iceberg/SKILL.md").write_text("x")
    await service.finish("escriba un guion con kore-iceberg", service.repo)
    call = await service.called()
    assert call["argv"][-1] == str(skills) and settings(call["argv"]) == [f"Edit(/{skills}/**)"]
    assert str(skills / "kore-iceberg/SKILL.md") in call["prompt"]


async def test_failure_is_reported(service):
    await service.finish("falla", service.repo)
    assert "fallida" in delegate.parse("mis tareas de claude")
    assert "Sin saldo" in delegate.parse("muestra la tarea 1 de claude")
    assert service.notices == ["La tarea 1 de Claude Code falló"]


async def test_time_limit_kills_the_process(service, monkeypatch):
    monkeypatch.setattr(agents, "TIME_LIMIT", 0.5)
    await service.finish("espera", service.repo)
    assert "fallida" in delegate.parse("mis tareas de claude")
    with pytest.raises(ProcessLookupError):
        os.kill((await service.called())["pid"], 0)


async def test_one_at_a_time_stop_and_start_later(service):
    await service.start("espera", service.repo)
    call = await service.called()
    assert "Guardé la tarea 2" in await service.start("escriba un guion", service.repo)
    with pytest.raises(AppError, match="sigue en marcha"):
        await service.runner.approve(delegate.parse("empieza la tarea 2 de Claude"))
    with pytest.raises(AppError, match="sigue en marcha"):
        delegate.parse("borra la tarea 1 de Claude")
    assert "no está en marcha" in await service.runner.stop(2)
    stop = delegate.parse("detén la tarea 1 de Claude")
    assert "Detuve" in await service.runner.stop(stop.number)
    with pytest.raises(ProcessLookupError):
        os.kill(call["pid"], 0)
    assert "cancelada" in delegate.parse("mis tareas de claude") and not service.notices
    await service.runner.approve(delegate.parse("empieza la tarea 2 de Claude"))
    await service.runner.work
    with pytest.raises(AppError, match="ya se inició"):
        delegate.parse("empieza la tarea 2 de Claude")


async def test_stopping_before_the_first_step_frees_the_runner(service):
    await service.start("espera", service.repo)
    await service.runner.stop(1)
    assert not service.runner.number and "cancelada" in delegate.parse("mis tareas de claude")


async def test_service_shutdown_interrupts_the_task(service):
    life = asyncio.create_task(service.runner.run())
    await service.start("espera", service.repo)
    await service.called()
    life.cancel()
    await asyncio.gather(life, return_exceptions=True)
    assert "interrumpida" in delegate.parse("mis tareas de claude") and not service.runner.number


async def test_removing_keeps_a_branch_with_commits(service):
    for number in (1, 2):
        await service.finish("escriba un guion", service.repo)
        if number == 2:
            git(delegate.workspace(2), "add", ".")
            git(delegate.workspace(2), "commit", "-m", "mío")
        reply = await service.runner.approve(delegate.parse(f"borra la tarea {number} de Claude"))
        assert ("Conservé la rama kore/tarea-2" in reply) == (number == 2)
        assert not delegate.workspace(number).exists()
    branches = git(service.repo, "branch", "--list", "kore/*")
    assert "tarea-2" in branches and "tarea-1" not in branches
    assert git(service.repo, "worktree", "list").count("\n") == 1


def test_refuses_the_personal_folder(service, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "Videos" / "yo"))
    with pytest.raises(AppError, match="carpeta personal"):
        delegate.parse("encárgale a Claude que ordene todo en Videos")
