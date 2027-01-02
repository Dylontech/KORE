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
    parser.add_argument("operation", choices=("health", "chat", "chats", "clear", "stop", "memories", "tasks", "modes", "room", "screen", "settings", "save-settings", "save-stt", "save-permissions", "save-mail", "save-initiative", "save-personality", "whatsapp", "save-whatsapp", "models", "voice", "speak", "converse", "hush", "whatsapp-chat", "whatsapp-media"))
    args = parser.parse_args()
    if args.operation == "voice":
        from . import voice
        voice.main()
        return
    if args.operation == "speak":
        from . import tts
        tts.main()
        return
    if args.operation == "converse":
        from . import converse
        converse.main()
        return
    try:
        transport = httpx.HTTPTransport(uds=str(_socket()))
        timeout = CHAT_BRIDGE_TIMEOUT if args.operation in {"chat", "whatsapp-media"} else 65
        with httpx.Client(transport=transport, base_url="http://kore", timeout=timeout) as client:
            if args.operation == "health":
                response = client.get("/v1/health")
            elif args.operation == "hush":
                response = client.put("/v1/whatsapp", json={"action": "hush"})
            elif args.operation in {"settings", "whatsapp"}:
                response = client.get("/v1/" + args.operation)
            else:
                line = sys.stdin.readline(1_000_001)
                if not line or len(line) > 1_000_000:
                    raise ValueError("Se esperaba una línea JSON válida.")
                endpoint = "/v1/" + args.operation.removeprefix("save-").replace("whatsapp-", "whatsapp/")
                method = client.put if args.operation.startswith("save-") else client.post
                headers = {"content-type": "application/json"}
                if args.operation == "chat":
                    with client.stream("POST", endpoint, content=line, headers=headers) as response:
                        data = {}
                        for text in response.iter_lines():  # Several, if the request asked to follow the answer.
                            data = json.loads(text)
                            print(json.dumps(data, ensure_ascii=False, separators=(",", ":")), flush=True)
                    if data.get("ok") is not True:
                        raise SystemExit(1)
                    return
                response = method(endpoint, content=line, headers=headers)
            print(json.dumps(response.json(), ensure_ascii=False, separators=(",", ":")))
            if response.is_error:
                raise SystemExit(1)
    except (OSError, ValueError, httpx.HTTPError) as exc:
        print(json.dumps({"ok": False, "request_id": None, "error": {"code": "service_unavailable", "message": str(exc), "retryable": True}}, ensure_ascii=False, separators=(",", ":")))
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()

