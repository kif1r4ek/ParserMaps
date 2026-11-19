"""Обезличивание записанных ответов карт для использования в тестах (см. CLAUDE.md).

Заменяет телефоны, email, домены сайтов и ссылки на соцсети синтетическими значениями,
сохраняя структуру JSON. Использование:

    python tools/anonymize_fixture.py <input.json> <output.json>
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_PHONE_RE = re.compile(r"[+]?[0-9][0-9‒–\-\s()]{6,}[0-9]")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _fake_phone(i: int) -> str:
    return f"+7495{i:07d}"


def scrub(obj: object, counter: list[int]) -> object:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in {"value", "text", "print_text"} and isinstance(v, str) and _PHONE_RE.fullmatch(v.strip()):
                counter[0] += 1
                out[k] = _fake_phone(counter[0])
            elif isinstance(v, str) and _EMAIL_RE.search(v):
                out[k] = _EMAIL_RE.sub("mail@example.com", v)
            else:
                out[k] = scrub(v, counter)
        return out
    if isinstance(obj, list):
        return [scrub(x, counter) for x in obj]
    if isinstance(obj, str):
        s = obj
        if "example" not in s:
            s = re.sub(r"https?://([\w.-]+)", lambda m: "http://example.com", s) if "link.2gis" in s else s
        return s
    return obj


def main() -> None:
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    data = json.loads(src.read_text(encoding="utf-8"))
    cleaned = scrub(data, [0])
    dst.write_text(json.dumps(cleaned, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {dst}")


if __name__ == "__main__":
    main()
