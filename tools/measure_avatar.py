"""Measure what the panel uses with each avatar and view, visible and hidden.

Usage: python tools/measure_avatar.py [seconds per state]
Opens the panel in simulation, so it needs a Wayland session. GPU time and
memory come from the kernel, which reports them
for AMD and Intel; with NVIDIA they appear as nan.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

SHELL = Path(__file__).resolve().parents[1] / "ui/quickshell/shell.qml"


def sample(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    cpu = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    memory = int(re.search(r"^Pss:\s+(\d+)", Path(f"/proc/{pid}/smaps_rollup").read_text(), re.MULTILINE)[1]) / 1024
    clients = {}
    for entry in Path(f"/proc/{pid}/fdinfo").iterdir():
        try:
            text = entry.read_text()
        except OSError:
            continue
        if client := re.search(r"^drm-client-id:\s+(\d+)", text, re.MULTILINE):
            card = re.search(r"^drm-pdev:\s+(\S+)", text, re.MULTILINE)
            clients[card and card[1], client[1]] = (  # Several descriptors share one client.
                sum(map(int, re.findall(r"^drm-engine-(?:gfx|render|compute|ccs):\s+(\d+) ns", text, re.MULTILINE))) / 1e9,
                sum(map(int, re.findall(r"^drm-total-(?:vram|gtt):\s+(\d+) KiB", text, re.MULTILINE))) / 1024)
    gpu, gpu_memory = map(sum, zip(*clients.values(), strict=True)) if clients else (float("nan"), float("nan"))
    return time.monotonic(), cpu, memory, gpu, gpu_memory


def measure(pid, seconds):
    start = sample(pid)
    time.sleep(seconds)
    end = sample(pid)
    elapsed = end[0] - start[0]
    return {"cpu": 100 * (end[1] - start[1]) / elapsed, "gpu": 100 * (end[3] - start[3]) / elapsed,
            "memory": end[2], "gpu_memory": end[4]}


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 10
    print(f"{'':17}{'CPU %':>8}{'GPU %':>8}{'RAM MiB':>10}{'GPU MiB':>10}")
    for avatar, layout in (("3d", "compact"), ("3d", "wide"), ("2d", "compact")):
        with TemporaryDirectory() as temp:
            folder = Path(temp, "kore")
            folder.mkdir()
            (folder / "panel.json").write_text(json.dumps({"avatar": avatar, "layout": layout}))
            env = dict(os.environ, XDG_CONFIG_HOME=temp, KORE_UI_MOCK="1")
            panel = subprocess.Popen(["qs", "-p", str(SHELL)], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                time.sleep(6)  # Loading and the greeting.
                for state in ("visible", "oculto"):
                    if state == "oculto":
                        subprocess.run(["qs", "ipc", "--pid", str(panel.pid), "call", "kore", "hide"], check=True)
                        time.sleep(1)
                    result = measure(panel.pid, seconds)
                    name = "3d ancha" if layout == "wide" else avatar
                    print(f"{name:9}{state:8}{result['cpu']:8.1f}{result['gpu']:8.1f}"
                          f"{result['memory']:10.0f}{result['gpu_memory']:10.0f}", flush=True)
            finally:
                panel.terminate()
                panel.wait(timeout=10)


if __name__ == "__main__":
    main()
