"""Add contact (MEETONTRACK-213): the outside people of an invite, written to the connected CRM and/or a contact
card in a connected knowledge-base folder, in that folder's own layout. Never a fixed repository structure.
Folder rules as in docs/CONTEXT_SOURCES.md: hidden entries, generated directories and symlinks are never followed,
discovery is bounded by directory entries and time, and nothing is read or written outside the connected folder."""
from __future__ import annotations

import os
import re
import time
from collections import Counter
from pathlib import Path

# The name of a directory that collects contacts (an optional "01-" style prefix allowed); an entry inside it is
# anything else, so clients/acme-company/ is an entry of clients/. The connected folder itself may be the collection.
# ponytail: a word list, a folder with other names falls back to contacts/.
COLLECTION = re.compile(r"[\d\W_]*(?:contacts?|clients?|customers?|compan(?:y|ies)|accounts?|people|persons?|leads?"
                        r"|partners?|crm|контакты|клиенты|компании|заказчики|люди|партнеры|лиды)", re.I)
# Of those, the ones keyed by company rather than by person.
COMPANY_DIR = re.compile(r"client|customer|compan|account|клиент|компан|заказчик", re.I)
MARKDOWN = {".md", ".markdown"}
SKIPPED = {"node_modules", "vendor", "build", "dist", "__pycache__", "Library", "AppData"}
MAX_ENTRIES, MAX_SECONDS = 2000, 3  # as the folder search (local_context.LocalContext)
FALLBACK = {"base": ("contacts",), "per": "file", "name": "", "ext": ".md", "key": "person"}
# A line of a company card that says which company it is: "Domain: x", "Company: Name (x)", front matter "website: x".
IDENTITY = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?(?:domain|website|site|web|url|e-?mail|company|компания|домен|сайт"
                      r"|почта)(?:\*\*)?\s*[:=](.*)$", re.I | re.M)
CARD_TEXT = {
    "en": {"company": "Company", "people": "People", "added": "Added by MeetOnTrack from the invite «{title}», {date}."},
    "ru": {"company": "Компания", "people": "Люди", "added": "Добавлено MeetOnTrack из приглашения «{title}», {date}."}}


def targets(crm: dict | None, folder: str | None) -> list[dict]:
    """Where Add contact writes, as the dialog names them: the CRM (its address, `id` its workspace URL), a folder
    (its path), both, or nowhere (then there is no button)."""
    return ([{"kind": "crm", **crm}] if crm else []) + ([{"kind": "folder", "path": folder}] if folder else [])


def destination_key(item: object) -> tuple[str, str]:
    """A destination's identity: the CRM by its workspace URL, a folder by its path."""
    if not isinstance(item, dict):
        return "", ""
    return str(item.get("kind") or ""), str(item.get("id") if item.get("kind") == "crm" else item.get("path") or "")


def canonical(root: Path) -> bool:
    """The connected folder is still the directory it was saved as (saved resolved): not replaced by a symlink, at
    itself or at any parent, so nothing follows a link to wherever it now points."""
    try:
        return root.is_absolute() and root.resolve(strict=True) == root and root.is_dir()
    except OSError:
        return False


def layout(root: Path) -> dict | None:
    """How the folder already keeps contact cards: under `base` (a collection directory such as clients/ or
    contacts/, or the folder itself when it is named so), one Markdown file per entry (`per` "file", extension `ext`)
    or one directory per entry holding the file `name` (`per` "dir"), keyed by person or company. None when the
    folder holds no such cards (or none were seen within the entry and time budget)."""
    if not canonical(root):
        return None
    shapes: Counter = Counter()
    seen, started = 0, time.monotonic()
    for directory, dirs, files in os.walk(root, followlinks=False):
        seen += len(dirs) + len(files)
        if seen > MAX_ENTRIES or time.monotonic() - started > MAX_SECONDS:
            break
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIPPED
                         and not (Path(directory) / d).is_symlink())
        full = (root.name, *Path(directory).relative_to(root).parts)
        marks = [n for n, part in enumerate(full) if COLLECTION.fullmatch(part)]
        if not marks or len(full) - marks[-1] > 2:
            continue
        mark = marks[-1]
        base, depth = full[1:mark + 1], len(full) - mark - 1
        for name in files:
            suffix = Path(name).suffix.lower()
            if suffix in MARKDOWN and not name.startswith(".") and not (Path(directory) / name).is_symlink():
                shapes[(base, full[mark], "file", "", suffix) if depth == 0 else (base, full[mark], "dir", name, "")] += 1
    if not shapes:
        return None
    (base, collection, per, name, ext), _ = shapes.most_common(1)[0]
    return {"base": base, "per": per, "name": name, "ext": ext,
            "key": "company" if COMPANY_DIR.search(collection) else "person"}


def pick_folder(paths: list[str]) -> str | None:
    """The first connected folder that already keeps contacts, else the first one (it gets contacts/)."""
    roots = [p for p in paths if canonical(Path(p))]
    return next((p for p in roots if layout(Path(p))), roots[0] if roots else None)


def slug(value: str) -> str:
    return re.sub(r"[^\w]+", "-", value.casefold()).strip("-_")[:80]


def inside(root: Path, path: Path) -> bool:
    """The path is inside the connected folder: no symlinked or hidden part on the way, and it resolves there."""
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return False
    current = root
    for part in parts:
        current = current / part
        if part.startswith(".") or current.is_symlink():
            return False
    return path.resolve().is_relative_to(root)


def _cards(root: Path, shape: dict) -> list[Path]:
    base = root.joinpath(*shape["base"])
    if not inside(root, base) or not base.is_dir():
        return []
    found = base.glob(f"*/{shape['name']}") if shape["per"] == "dir" else base.glob("*")
    return sorted(path for path in found if path.suffix.lower() in MARKDOWN and path.is_file()
                  and inside(root, path))[:MAX_ENTRIES]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:200_000].casefold()
    except OSError:
        return ""


def _address(key: str) -> str:
    """A whole e-mail address (or, for "@domain", any address at that domain) as a pattern."""
    before = "" if key.startswith("@") else r"(?<![\w.+-])"
    return before + re.escape(key.casefold()) + r"(?![\w-]|\.\w)"


def _owns(body: str, key: str) -> bool:
    """The card is this key's: a person's card names the e-mail; a company card says its domain in an identity field
    (Domain, Website, Company, E-mail...), not merely somewhere in its text."""
    if not key.startswith("@"):
        return re.search(_address(key), body) is not None
    domain = re.escape(key[1:].casefold())
    return any(re.search(r"(?<![\w.-])(?:www\.)?" + domain + r"(?![\w-]|\.\w)", value) for value in IDENTITY.findall(body))


def write_cards(root: Path, shape: dict, people: list[dict], title: str, date: str, language: str = "en",
                outcomes: dict | None = None) -> list[str]:
    """One card per person keyed by e-mail (or per company keyed by e-mail domain when the folder keys by company).
    The card that is already that key's gets only the people it does not name yet; a new card never lands in
    someone else's file (a taken name gets -2, -3...). Returns the paths written, relative to the folder; `outcomes`
    gets each e-mail's "added", "present" (already on its card) or "skipped" (refused, nothing written). A folder that
    is no longer the saved directory raises OSError and nothing is written."""
    outcomes = {} if outcomes is None else outcomes
    if not canonical(root):
        raise OSError("folder_moved")
    text = CARD_TEXT.get(language, CARD_TEXT["en"])
    groups: dict[str, list[dict]] = {}
    for person in people:
        by_company = shape["key"] == "company" and person.get("domain")
        groups.setdefault("@" + person["domain"] if by_company else person["email"], []).append(person)
    cards = {path: _read(path) for path in _cards(root, shape)}
    written = []
    for key, members in groups.items():
        lines = [f"- {p['name']} <{p['email']}>" if p["name"] else f"- <{p['email']}>" for p in members]
        own = next((path for path, body in cards.items() if _owns(body, key)), None)
        if own is not None:
            fresh = [(line, p) for line, p in zip(lines, members) if not re.search(_address(p["email"]), cards[own])]
            outcomes.update({p["email"]: "present" for p in members})
            new = [line for line, _ in fresh]
            if not new:
                continue
            if not inside(root, own):  # checked again right before the write
                outcomes.update({p["email"]: "skipped" for _, p in fresh})
                continue
            with own.open("a", encoding="utf-8") as file:
                file.write("\n" + "\n".join(new) + "\n")
            cards[own] += "\n".join(new).casefold()
            outcomes.update({p["email"]: "added" for _, p in fresh})
            written.append(str(own.relative_to(root)))
            continue
        company = key.startswith("@")
        heading = members[0]["company"] if company else members[0]["name"] or members[0]["email"]
        name = slug(heading) or slug(members[0]["email"]) or "contact"
        for number in range(1, 100):
            entry = name if number == 1 else f"{name}-{number}"
            path = root.joinpath(*shape["base"], *((entry, shape["name"]) if shape["per"] == "dir"
                                                   else (entry + (shape.get("ext") or ".md"),)))
            if not os.path.lexists(path) and not (shape["per"] == "dir" and os.path.lexists(path.parent)):
                break
        else:
            outcomes.update({p["email"]: "skipped" for p in members})
            continue
        # The deepest part that exists already must be inside: mkdir never creates through a symlinked ancestor.
        existing = next(parent for parent in path.parents if os.path.lexists(parent))
        if not inside(root, existing) or not inside(root, path):
            continue
        outcomes.update({p["email"]: "skipped" for p in members})  # until the card is written
        body = [f"# {heading}", ""]
        if company:
            body += [f"{text['company']}: {members[0]['company']} ({members[0]['domain']})", "", f"## {text['people']}", ""]
        elif members[0].get("domain"):
            body += [f"{text['company']}: {members[0]['company']} ({members[0]['domain']})", ""]
        body += [*lines, "", text["added"].format(title=title, date=date), ""]
        path.parent.mkdir(parents=True, exist_ok=True)
        if not inside(root, path.parent):
            continue
        with path.open("x", encoding="utf-8") as file:  # never over a card created meanwhile
            file.write("\n".join(body))
        cards[path] = "\n".join(body).casefold()
        outcomes.update({p["email"]: "added" for p in members})
        written.append(str(path.relative_to(root)))
    return written
