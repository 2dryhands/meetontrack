"""Add contact (MEETONTRACK-213): the outside people of an invite, written to the connected CRM and/or a contact
card in a connected knowledge-base folder, in that folder's own layout. Never a fixed repository structure."""
from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path

# A directory that holds contacts. ponytail: a word list, a folder with other names falls back to contacts/.
CONTACT_DIR = re.compile(r"contact|client|customer|compan|account|people|person|lead|partner|crm"
                         r"|контакт|клиент|компан|заказчик|люди|партн|лид", re.I)
# Of those, the ones keyed by company rather than by person.
COMPANY_DIR = re.compile(r"client|customer|compan|account|клиент|компан|заказчик", re.I)
MARKDOWN = {".md", ".markdown"}
SKIPPED = {"node_modules", "vendor", "build", "dist", "__pycache__", "Library", "AppData"}
FALLBACK = {"base": ("contacts",), "per": "file", "name": "", "key": "person"}
CARD_TEXT = {
    "en": {"company": "Company", "people": "People", "added": "Added by MeetOnTrack from the invite «{title}», {date}."},
    "ru": {"company": "Компания", "people": "Люди", "added": "Добавлено MeetOnTrack из приглашения «{title}», {date}."}}


def targets(crm_connected: bool, folders: list) -> list[str]:
    """Where Add contact writes: the CRM, a folder, both, or nowhere (then there is no button)."""
    return ["crm"] * bool(crm_connected) + ["folder"] * bool(folders)


def layout(root: Path, limit: int = 3000) -> dict | None:
    """How the folder already keeps contact cards: under `base` (a directory whose name says contacts or clients),
    one Markdown file per entry (`per` "file") or one directory per entry holding the file `name` (`per` "dir"),
    keyed by person or company. None when the folder holds no such cards."""
    shapes: Counter = Counter()
    seen = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIPPED)
        seen += len(files)
        if seen > limit:
            break
        parts = Path(directory).relative_to(root).parts
        marks = [n for n, part in enumerate(parts) if CONTACT_DIR.search(part)]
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


def pick_folder(paths: list[str]) -> tuple[Path, dict] | None:
    """The first connected folder that already keeps contacts, else the first one with the fallback layout."""
    roots = [Path(p) for p in paths if Path(p).is_dir()]
    for root in roots:
        if found := layout(root):
            return root, found
    return (roots[0], FALLBACK) if roots else None


def slug(value: str) -> str:
    return re.sub(r"[^\w]+", "-", value.casefold()).strip("-_")[:80]


def write_cards(root: Path, shape: dict, people: list[dict], title: str, date: str, language: str = "en") -> list[str]:
    """One card per person (or per company when the folder keys by company). An existing card gets only the people
    it does not name yet; nothing is ever overwritten. Returns the paths written, relative to the folder."""
    text = CARD_TEXT.get(language, CARD_TEXT["en"])
    groups: dict[str, list[dict]] = {}
    for person in people:
        key = person.get("company") if shape["key"] == "company" and person.get("company") else person["name"] or person["email"]
        groups.setdefault(key, []).append(person)
    root = root.resolve()
    written = []
    for heading, members in groups.items():
        name = slug(heading) or slug(members[0]["email"])
        path = root.joinpath(*shape["base"], *((name, shape["name"]) if shape["per"] == "dir" else (name + ".md",)))
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            continue
        lines = [f"- {p['name']} <{p['email']}>" if p["name"] else f"- <{p['email']}>" for p in members]
        if path.exists():
            existing = path.read_text(encoding="utf-8", errors="replace").casefold()
            new = [line for line, p in zip(lines, members) if p["email"].casefold() not in existing]
            if not new:
                continue
            with path.open("a", encoding="utf-8") as file:
                file.write("\n" + "\n".join(new) + "\n")
        else:
            company = next((f"{p['company']} ({p['domain']})" for p in members if p.get("domain")), "")
            body = [f"# {heading}", ""]
            body += [f"{text['company']}: {company}", ""] if company and heading != members[0].get("company") else []
            body += [f"## {text['people']}", ""] if len(members) > 1 or heading == members[0].get("company") else []
            body += [*lines, "", text["added"].format(title=title, date=date), ""]
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as file:  # never over a card created meanwhile
                file.write("\n".join(body))
        written.append(str(path.relative_to(root)))
    return written
