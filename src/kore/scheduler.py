"""Fire due reminders by the wall clock, so suspend and clock changes are tolerated."""
import asyncio
import sys
import time
from contextlib import suppress

from . import reminders
from .notify import ALARM, MESSAGE, Desktop
from .providers import ProviderError

TICK = 5
LATE = 120  # Beyond this it was missed: tell it once, without ringing.
RING_LIMIT = 300
NOTICE_LIMIT = 3600
SNOOZE = 10


class Scheduler:
    def __init__(self, desktop=None, clock=time.time):
        self.desktop = desktop or Desktop()
        self.clock = clock
        self.tasks: set[asyncio.Task] = set()
        self.ringing: dict[asyncio.Task, dict] = {}
        self.last: tuple[float, dict] | None = None  # Most recent notice, for «pospón».
        self.wake = asyncio.Event()

    async def run(self) -> None:
        try:
            while True:
                try:
                    await self.tick()
                    due = await asyncio.to_thread(reminders.pending)
                    wait = due[0]["due"] - self.clock() if due else TICK
                except ProviderError as exc:
                    self._log(exc)
                    wait = TICK
                self.wake.clear()
                with suppress(TimeoutError):
                    # An overdue item here could not be shown: retry it at the normal pace.
                    await asyncio.wait_for(self.wake.wait(), wait if 0 < wait < TICK else TICK)
        finally:
            for task in list(self.tasks):
                task.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)

    @staticmethod
    def _log(exc) -> None:
        print(f"kore: planificador: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

    def spawn(self, coroutine) -> asyncio.Task:
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self._done)
        return task

    def _done(self, task) -> None:
        self.tasks.discard(task)
        self.ringing.pop(task, None)
        if not task.cancelled() and task.exception():
            self._log(task.exception())

    async def tick(self) -> None:
        now = self.clock()
        for row in await asyncio.to_thread(reminders.pending):
            if row["due"] > now:
                break
            await self._fire(row, now)

    async def _fire(self, row: dict, now: float) -> None:
        late = now - row["due"] > LATE
        alarm = row["kind"] == "alarm" and not late
        title = "Alarma" if row["kind"] == "alarm" else "Recordatorio"
        body = row["text"]
        if late:
            title += " pendiente"
            body += f"\nEra para el {reminders.spoken(row['due'], now)}."
        actions = {"snooze": f"Posponer {SNOOZE} min"}
        if alarm:
            actions = {"stop": "Detener", **actions}
        notice = await self.desktop.show(title, body, critical=alarm, actions=actions)
        if notice is None:
            return
        await asyncio.to_thread(reminders.mark_fired, row, now)
        self.last = (now, row)
        task = self.spawn(self._attend(row, notice, alarm))
        if alarm:
            self.ringing[task] = row

    async def _attend(self, row: dict, notice, alarm: bool) -> None:
        sound = asyncio.create_task(self._ring() if alarm else self.desktop.play(MESSAGE))
        try:
            async with asyncio.timeout(RING_LIMIT if alarm else NOTICE_LIMIT):
                if await notice.answer() == "snooze":
                    await self.snooze(row)
        except TimeoutError:
            pass  # A silenced alarm keeps nothing playing; its notice is closed below.
        finally:
            sound.cancel()
            await asyncio.gather(sound, return_exceptions=True)
            await (notice.close() if alarm else notice.release())

    async def announce(self, title: str, body: str, limit: float = NOTICE_LIMIT) -> bool:
        """An informative notice, such as new mail. False when it could not be shown."""
        notice = await self.desktop.show(title, body)
        if notice:
            self.spawn(self._informed(notice, limit))
        return notice is not None

    async def _informed(self, notice, limit: float) -> None:
        sound = asyncio.create_task(self.desktop.play(MESSAGE))
        try:
            async with asyncio.timeout(limit):
                await notice.answer()
        except TimeoutError:
            pass
        finally:
            sound.cancel()
            await asyncio.gather(sound, return_exceptions=True)
            await notice.release()

    async def reply(self, notice, limit: float) -> str:
        """The chosen button, or an empty string. An unanswered offer does not stay around."""
        try:
            async with asyncio.timeout(limit):
                return await notice.answer()
        except TimeoutError:
            return ""
        finally:
            await notice.close()

    async def _ring(self) -> None:
        while True:
            await self.desktop.play(ALARM)
            await asyncio.sleep(1)

    async def snooze(self, row: dict, minutes: int = SNOOZE) -> int:
        due = int(self.clock() + minutes * 60)
        await asyncio.to_thread(reminders.add, reminders.Draft(row["kind"], row["text"], due))
        self.wake.set()
        return due

    async def stop(self) -> list[dict]:
        stopped = list(self.ringing.items())
        for task, _ in stopped:
            task.cancel()
        await asyncio.gather(*(task for task, _ in stopped), return_exceptions=True)
        return [row for _, row in stopped]

    async def snooze_last(self, minutes: int) -> tuple[dict, int] | None:
        stopped = await self.stop()
        if stopped:
            row = stopped[-1]
        elif self.last and self.clock() - self.last[0] < 3600:
            row = self.last[1]
        else:
            return None
        self.last = None
        return row, await self.snooze(row, minutes)
