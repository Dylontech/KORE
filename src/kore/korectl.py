import argparse
import json
import os
import sys
from pathlib import Path

import httpx

from .config import CHAT_BRIDGE_TIMEOUT


def _socket() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        raise RuntimeError("XDG_RUNTIME_DIR no está definido.")
    return Path(runtime) / "kore" / "kored.sock"


def main() -> None:
    parser = argparse.ArgumentParser(prog="korectl")
    parser.add_argument("operation", choices=("health", "chat", "chats", "clear", "settings", "save-settings", "models", "voice", "voice-correct"))
    args = parser.parse_args()
    if args.operation == "voice":
        from . import voice
        voice.main()
        return
    try:
        transport = httpx.HTTPTransport(uds=str(_socket()))
        timeout = CHAT_BRIDGE_TIMEOUT if args.operation in {"chat", "voice-correct"} else 65
        with httpx.Client(transport=transport, base_url="http://kore", timeout=timeout) as client:
            if args.operation == "health":
                response = client.get("/v1/health")
            elif args.operation == "settings":
                response = client.get("/v1/settings")
            else:
                line = sys.stdin.readline(1_000_001)
                if not line or len(line) > 1_000_000:
                    raise ValueError("Se esperaba una línea JSON válida.")
                endpoint = "/v1/settings" if args.operation == "save-settings" else f"/v1/{args.operation}"
                method = client.put if args.operation == "save-settings" else client.post
                response = method(endpoint, content=line, headers={"content-type": "application/json"})
            print(json.dumps(response.json(), ensure_ascii=False, separators=(",", ":")))
            if response.is_error:
                raise SystemExit(1)
    except (OSError, ValueError, httpx.HTTPError) as exc:
        print(json.dumps({"ok": False, "request_id": None, "error": {"code": "service_unavailable", "message": str(exc), "retryable": True}}, ensure_ascii=False, separators=(",", ":")))
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()

