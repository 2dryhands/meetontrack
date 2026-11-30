"""Add contact (MEETONTRACK-213): the outside people of an invite, written to the connected CRM and/or a contact
card in a connected knowledge-base folder, in that folder's own layout. Never a fixed repository structure."""
from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path

# The name of a directory that collects contacts (an optional "01-" style prefix allowed); an entry inside it is
# anything else, so clients/acme-company/ is an entry of clients/. ponytail: a word list, a folder with other
# names falls back to contacts/.
COLLECTION = re.compile(r"[\d\W_]*(?:contacts?|clients?|customers?|compan(?:y|ies)|accounts?|people|persons?|leads?"
                        r"|partners?|crm|контакты|клиенты|компании|заказчики|люди|партнеры|лиды)", re.I)
# Of those, the ones keyed by company rather than by person.
COMPANY_DIR = re.compile(r"client|customer|compan|account|клиент|компан|заказчик", re.I)
MARKDOWN = {".md", ".markdown"}
SKIPPED = {"node_modules", "vendor", "build", "dist", "__pycache__", "Library", "AppData"}
FALLBACK = {"base": ("contacts",), "per": "file", "name": "", "key": "person"}
CARD_TEXT = {
    "en": {"company": "Company", "people": "People", "added": "Added by MeetOnTrack from the invite «{title}», {date}."},
    "ru": {"company": "Компания", "people": "Люди", "added": "Добавлено MeetOnTrack из приглашения «{title}», {date}."}}


def targets(crm: str | None, folder: str | None) -> list[dict]:
    """Where Add contact writes, as the dialog names them: the CRM (its address), a folder (its path), both, or
    nowhere (then there is no button)."""
    return [{"kind": "crm", "label": crm}] * (crm is not None) + [{"kind": "folder", "path": folder}] * bool(folder)


def layout(root: Path, limit: int = 3000) -> dict | None:
    """How the folder already keeps contact cards: under `base` (a collection directory such as clients/ or
    contacts/), one Markdown file per entry (`per` "file") or one directory per entry holding the file `name`
    (`per` "dir"), keyed by person or company. None when the folder holds no such cards."""
    shapes: Counter = Counter()
    seen = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIPPED)
        seen += len(files)
        if seen > limit:
            break
        parts = Path(directory).relative_to(root).parts
        marks = [n for n, part in enumerate(parts) if COLLECTION.fullmatch(part)]
        if not marks or len(parts) - marks[-1] > 2:
            continue
        base, depth = parts[:marks[-1] + 1], len(parts) - marks[-1] - 1
        for name in files:
            if Path(name).suffix.lower() in MARKDOWN and not name.startswith("."):
                shapes[(base, "file", "") if depth == 0 else (base, "dir", name)] += 1
    if not shapes:
        return None
    (base, per, name), _ = shapes.most_common(1)[0]
    return {"base": base, "per": per, "name": name, "key": "company" if COMPANY_DIR.search(base[-1]) else "person"}


def pick_folder(paths: list[str]) -> str | None:
    """The first connected folder that already keeps contacts, else the first one (it gets contacts/)."""
    roots = [p for p in paths if Path(p).is_dir()]
    return next((p for p in roots if layout(Path(p))), roots[0] if roots else None)


def slug(value: str) -> str:
    return re.sub(r"[^\w]+", "-", value.casefold()).strip("-_")[:80]


def _cards(root: Path, shape: dict) -> list[Path]:
    base = root.joinpath(*shape["base"])
    found = base.glob(f"*/{shape['name']}") if shape["per"] == "dir" else base.glob("*.md")
    return sorted(path for path in found if path.is_file() and not path.is_symlink())[:2000]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:200_000].casefold()
    except OSError:
        return ""


def _names(body: str, key: str) -> bool:
    """The card text names this e-mail (or, for "@domain", an e-mail at that domain) as a whole address."""
    before = "" if key.startswith("@") else r"(?<![\w.+-])"
    return re.search(before + re.escape(key.casefold()) + r"(?![\w-]|\.\w)", body) is not None


def write_cards(root: Path, shape: dict, people: list[dict], title: str, date: str, language: str = "en") -> list[str]:
    """One card per person keyed by e-mail (or per company keyed by e-mail domain when the folder keys by company).
    The card that already names that key gets only the people it does not name yet; a new card never lands in
    someone else's file (a taken name gets -2, -3...). Returns the paths written, relative to the folder."""
    text = CARD_TEXT.get(language, CARD_TEXT["en"])
    groups: dict[str, list[dict]] = {}
    for person in people:
        by_company = shape["key"] == "company" and person.get("domain")
        groups.setdefault("@" + person["domain"] if by_company else person["email"], []).append(person)
    root = root.resolve()
    cards = {path: _read(path) for path in _cards(root, shape)}
    written = []
    for key, members in groups.items():
        lines = [f"- {p['name']} <{p['email']}>" if p["name"] else f"- <{p['email']}>" for p in members]
        own = next((path for path, body in cards.items() if _names(body, key)), None)
        if own is not None:
            new = [line for line, p in zip(lines, members) if not _names(cards[own], p["email"])]
            if not new:
                continue
            with own.open("a", encoding="utf-8") as file:
                file.write("\n" + "\n".join(new) + "\n")
            cards[own] += "\n".join(new).casefold()
            written.append(str(own.relative_to(root)))
            continue
        company = key.startswith("@")
        heading = members[0]["company"] if company else members[0]["name"] or members[0]["email"]
        name = slug(heading) or slug(members[0]["email"]) or "contact"
        for number in range(1, 100):
            entry = name if number == 1 else f"{name}-{number}"
            path = root.joinpath(*shape["base"], *((entry, shape["name"]) if shape["per"] == "dir" else (entry + ".md",)))
            if not path.exists() and not (shape["per"] == "dir" and path.parent.exists()):
                break
        else:
            continue
        if not path.resolve().is_relative_to(root):
            continue
        body = [f"# {heading}", ""]
        if company:
            body += [f"{text['company']}: {members[0]['company']} ({members[0]['domain']})", "", f"## {text['people']}", ""]
        elif members[0].get("domain"):
            body += [f"{text['company']}: {members[0]['company']} ({members[0]['domain']})", ""]
        body += [*lines, "", text["added"].format(title=title, date=date), ""]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:  # never over a card created meanwhile
            file.write("\n".join(body))
        cards[path] = "\n".join(body).casefold()
        written.append(str(path.relative_to(root)))
    return written
