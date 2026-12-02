"""Ключ шифрования данных при хранении (HW_DATA_KEY): создать и поставить в `.env` и на сервер сайта (Railway).

    py scripts/set_data_key.py            # .env и Railway, если ключа там ещё нет
    py scripts/set_data_key.py --local    # только .env

Значение ключа не печатается и в git не попадает: в выводе только «поставлен», «уже есть» или «не получилось».
Дома и на сервере — разные ключи. Уже стоящий ключ не меняется: со сменой ключа старые записи не прочитать.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from apps.common.crypto import new_key  # noqa: E402
from scripts.deploy import railway, target  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"
NAME = "HW_DATA_KEY"


def local() -> str:
    text = ENV.read_text(encoding="utf-8-sig") if ENV.exists() else ""
    if any(line.split("=", 1)[0].strip() == NAME for line in text.splitlines()):
        return ".env: уже есть"
    tail = "" if not text or text.endswith("\n") else "\n"
    with ENV.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(f"{tail}# шифрование данных при хранении (AES-256-GCM); не менять: старые записи не прочитать\n")
        fh.write(f"{NAME}={new_key()}\n")
    return ".env: поставлен"


def server() -> str:
    code, out = railway("variables", *target(), "--json", cwd=ROOT)
    if code != 0:
        return f"Railway: не получилось прочитать настройки (код {code})"
    try:
        have = NAME in json.loads(out[out.index("{") :])
    except ValueError:
        return "Railway: ответ не разобран"
    if have:
        return "Railway: уже есть"
    code, _ = railway("variables", *target(), "--skip-deploys", "--set", f"{NAME}={new_key()}", cwd=ROOT)
    if code != 0:
        return f"Railway: не получилось (код {code})"
    return "Railway: поставлен (вступит в силу со следующей выкладкой)"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--local", action="store_true", help="только .env")
    args = parser.parse_args()
    print(local())
    if not args.local:
        print(server())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
