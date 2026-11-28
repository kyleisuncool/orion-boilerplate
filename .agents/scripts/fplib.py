"""Shared helpers for the file-plane protocol scripts (fpmove, repoint, fileplane_check, fpfolder).

Everything machine-specific (paths, endpoints, roots) lives in the vault's registry/ folder
(endpoints.md, file-moves.md), never here. The registry is found from $ORION_REGISTRY, else
from the nearest folder at or above the current directory that holds registry/endpoints.md.
Scripts that take a VAULT argument call use_vault() so that vault's registry/ wins.
"""
import os
import re
import datetime

HOME = os.path.expanduser("~")


def _find_registry(start):
    d = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(d, "registry", "endpoints.md")):
            return os.path.join(d, "registry")
        parent = os.path.dirname(d)
        if parent == d:
            return os.path.join(os.path.abspath(start), "registry")
        d = parent


def use_registry(path):
    global REGISTRY, LEDGER, ENDPOINTS
    REGISTRY = path
    LEDGER = os.environ.get("FP_LEDGER") or os.path.join(REGISTRY, "file-moves.md")  # override for tests
    ENDPOINTS = os.path.join(REGISTRY, "endpoints.md")


def require_registry():
    """Exit with a plain message when there is no registry to write to."""
    if not os.path.isfile(ENDPOINTS):
        raise SystemExit(f"no registry at {REGISTRY} — the file plane is not set up. "
                         "Copy 6. Templates/registry/ to registry/ in the vault, or set $ORION_REGISTRY.")


def use_vault(vault):
    """Point the registry at VAULT/registry, unless $ORION_REGISTRY says otherwise."""
    if not os.environ.get("ORION_REGISTRY"):
        use_registry(os.path.join(os.path.abspath(vault), "registry"))


use_registry(os.environ.get("ORION_REGISTRY") or _find_registry(os.getcwd()))

# Vault paths that are ledgers or verbatim captures: never edited, old paths there
# resolve through the moves ledger instead. Generic to every Orion vault.
PROTECTED = ("4. Decisions/", "5. Archive/", "0. Inbox/", "wiki/log.md", "wiki/folds/",
             "wiki/meta/lint-report-")

# A pointer is a backticked absolute or ~-relative path. A path on another machine is written
# `<machine>:~/path` (e.g. `laptop:~/Desktop/Inbox`) and is never checked on this one.
POINTER_RE = re.compile(r"`((?:~|/home/[^/`\s]+|/Users/[^/`\s]+)/[^`\n]+)`")
OTHER_MACHINE_RE = re.compile(r"`([a-z][a-z0-9-]*):(~/[^`\n]+)`")
PLACEHOLDER_RE = re.compile(r"<|>|YYYY|MM-DD|\*|…|\{|\}|\.\.\.|\||\[")


def tilde(path):
    """Absolute or ~ path -> canonical ~-relative form, no trailing slash."""
    p = os.path.expanduser(path)
    if not p.startswith("/"):
        return path.rstrip("/")
    home = HOME.rstrip("/")  # a HOME set with a trailing slash still maps
    m = re.match(r"^/(?:home|Users)/[^/]+(/.*)?$", p)
    if home and (p == home or p.startswith(home + "/")):
        p = "~" + p[len(home):]
    elif m:  # another user's home, as written on another machine
        p = "~" + (m.group(1) or "")
    return p.rstrip("/") or "~"


def expand(path):
    return os.path.expanduser(path)


def table_rows(md_path, first_header):
    """Yield dicts for every markdown table whose header row's first cell == first_header."""
    rows, header = [], None
    with open(md_path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.startswith("|"):
                header = None
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if header is None:
                if cells and cells[0] == first_header:
                    header = cells
                else:
                    header = False
                continue
            if header is False or set("".join(cells)) <= set("-: "):
                continue
            rows.append(dict(zip(header, cells)))
    return rows


def unbacktick(cell):
    m = re.search(r"`([^`]+)`", cell or "")
    return m.group(1) if m else (cell or "").strip()


def load_ledger():
    """List of (old, new) ~-relative pairs, in ledger order."""
    pairs = []
    for r in table_rows(LEDGER, "Date"):
        old, new = unbacktick(r.get("Old path")), unbacktick(r.get("New path"))
        if old and new:
            pairs.append((tilde(old), tilde(new)))
    return pairs


def resolve(path, pairs):
    """Follow the ledger: longest old-path prefix wins, chained. Returns new path or None."""
    p, seen, moved = tilde(path), set(), False
    while p not in seen:
        seen.add(p)
        best = None
        for old, new in pairs:
            if p == old or p.startswith(old + "/"):
                if best is None or len(old) > len(best[0]):
                    best = (old, new)
        if not best:
            break
        p = best[1] + p[len(best[0]):]
        moved = True
    return p if moved else None


# A ledger row is a table row with each path in backticks: | ends a cell, ` ends the pointer,
# a newline ends the row. A path holding one can't be recorded, so it must not be moved either.
LEDGER_BREAKERS = "|`\n\r"


def ledger_cell(path):
    """The form a ledger row stores: absolute, so it means the same from any folder, and ~-relative."""
    return tilde(os.path.abspath(expand(path)))


def unrecordable(*paths):
    """The paths a ledger row can't hold."""
    return [p for p in paths if any(c in ledger_cell(p) for c in LEDGER_BREAKERS)]


def unrecordable_skip(*paths):
    """A SKIP line naming the first path a ledger row can't hold, else "". Callers check this before
    touching the disk, dry run included, so a move or delete never lands without its row."""
    bad = unrecordable(*paths)
    return f"SKIP path can't be recorded in the ledger (contains | ` or a newline): {bad[0]!r}" if bad else ""


def append_ledger(old, new, reason, note=""):
    today = datetime.date.today().isoformat()
    note = " ".join(note.replace("|", "/").split())
    bad = unrecordable(old, new)
    if bad:  # callers check first; this stops a row that would corrupt the table
        raise SystemExit(f"refusing to record a path containing | ` or a newline: {ledger_cell(bad[0])!r}")
    cells = [ledger_cell(old), ledger_cell(new)]
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(f"| {today} | `{cells[0]}` | `{cells[1]}` | {reason} | {note} |\n")


def endpoints():
    out = []
    for r in table_rows(ENDPOINTS, "Endpoint"):
        loc = unbacktick(r.get("Location"))
        out.append({"name": unbacktick(r.get("Endpoint")), "path": tilde(loc),
                    "direction": r.get("Direction", "").strip(), "processed": r.get("Processed", "")})
    return out


def roots():
    return {unbacktick(r.get("Root")): tilde(unbacktick(r.get("Location")))
            for r in table_rows(ENDPOINTS, "Root")}


def scope_prefixes():
    """The file plane check 19 is responsible for: every endpoint and every root except code."""
    pre = {e["path"] for e in endpoints()}
    pre |= {loc for name, loc in roots().items() if name != "code"}
    return sorted(pre)


def in_scope(path, prefixes):
    p = tilde(path)
    return any(p == q or p.startswith(q + "/") for q in prefixes)


def id_registry(vault, fences=()):
    """prefix -> counter (int or None), read from every Area hub's id_prefix: and workstream_counter:."""
    out = {}
    for rel, path in vault_md_files(vault, fences):
        if not rel.endswith("_hub.md"):
            continue
        with open(path, encoding="utf-8") as f:
            head = f.read(4000)
        pre = re.search(r"^id_prefix:\s*([A-Z][A-Z0-9]*)\s*$", head, re.M)
        if not pre:
            continue
        c = re.search(r"^workstream_counter:\s*(\d+)\s*$", head, re.M)
        out[pre.group(1)] = int(c.group(1)) if c else None
    return out


def is_protected(rel):
    return rel.startswith(PROTECTED)


def in_registry(rel, path):
    """True for a file in the vault's registry/ or the active registry. The moves ledger is
    append-only and the endpoint list is the owner's, so neither is ever repointed or reported."""
    if rel.startswith("registry/"):
        return True
    real, registry = os.path.realpath(path), os.path.realpath(REGISTRY)
    return real.startswith(registry + os.sep) or real == os.path.realpath(LEDGER)


FENCE_HEADER = "Fenced path"
FENCE_FORMAT = (f"Fences go in a table headed | {FENCE_HEADER} | Since | Known cost | under a ## Fences heading, "
                "one backticked path per row, relative to the vault (`2. Areas/Private/`), or a single "
                "*(none)* row. Only the owner edits that table.")
NO_FENCE = ("", "(none)")  # a blank cell, or the empty table's *(none)* row once its emphasis is stripped
HEADING_RE = re.compile(r"^(#{1,6})\s")
FENCES_HEADING_RE = re.compile(r"^#{1,6}\s+Fences\s*$")
CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")  # a \| inside [[path\|alias]] is not a column break
SPAN_RE = re.compile(r"`([^`]*)`")
EMPHASIS_RE = re.compile(r"^(\*\*|__|\*|_)(.+)\1$")
WIKILINK_RE = re.compile(r"^\[\[([^\]|\\]+)(?:\\\|[^\]]*)?\]\]$")
TRAILING_GLOB_RE = re.compile(r"(?:/\*{1,2})+/?$")


def refuse_fences(where, why):
    raise SystemExit(f"{where}: {why}. {FENCE_FORMAT} Nothing was scanned.")


def fence_cells(manual, text):
    """The Fenced-path cell of every row in the Fences section's table.

    Code blocks are skipped, and a blank line doesn't end the table, so a row the owner added
    is never silently dropped. Refuses when the section has no fences table, or more than one table."""
    level, in_code, header, separators, cells = None, False, False, 0, []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(("```", "~~~")):
            in_code = not in_code
            continue
        heading = None if in_code else HEADING_RE.match(s)
        if heading:
            if level is not None and len(heading.group(1)) <= level:
                break
            if level is None and FENCES_HEADING_RE.match(s):
                level = len(heading.group(1))
            continue
        if in_code or level is None or not s.startswith("|"):
            continue
        row = [c.strip() for c in CELL_SPLIT_RE.split(s.strip("|"))]
        if set("".join(row)) <= set("-: "):
            separators += 1
        elif not header and row[0] == FENCE_HEADER:
            header = True
        elif not header:
            refuse_fences(manual, "the Fences section holds a table that isn't the fences table")
        else:
            cells.append(row[0])
    if not header:
        refuse_fences(manual, "no Fences table found")
    if separators > 1:
        refuse_fences(manual, "the Fences section holds more than one table")
    return cells


def exists_exactly(vault, rel):
    """True if rel names an entry in the vault spelled exactly so, case included. The fence matcher
    compares strings, so a near miss that a case-insensitive disk would accept must not pass."""
    d = vault
    for part in rel.split("/"):
        try:
            if part not in os.listdir(d):
                return False
        except OSError:
            return False
        d = os.path.join(d, part)
    return True


def normalise_fence(path):
    """Vault-relative form: no leading ./ or /, no trailing /** glob, no doubled or trailing slash."""
    path = re.sub(r"^(?:\./|/)+", "", path.strip())
    path = TRAILING_GLOB_RE.sub("", path)
    return os.path.normpath(path) if path else "."


def fence_path(vault, where, cell):
    """The one vault-relative path a Fences cell names. Refuses a cell that names more than one,
    carries text outside its backticks, or names no path inside the vault."""
    spans = SPAN_RE.findall(cell)
    if len(spans) > 1:
        refuse_fences(where, f"row {cell!r} names more than one path; give each its own row")
    if spans:
        if SPAN_RE.sub("", cell).strip("*_ "):
            refuse_fences(where, f"row {cell!r} has text outside its backticks")
        path = spans[0]
    else:
        path = cell.strip()
        emphasis = EMPHASIS_RE.match(path)
        if emphasis and not exists_exactly(vault, normalise_fence(path)):  # `_drafts/` stays as written
            path = emphasis.group(2)
    link = WIKILINK_RE.match(path.strip())
    if link:
        path = link.group(1)
    path = normalise_fence(path)
    if path == "." or path == ".." or path.startswith("../"):
        refuse_fences(where, f"row {cell!r} doesn't name a path inside the vault")
    if link and not exists_exactly(vault, path) and exists_exactly(vault, path + ".md"):
        path += ".md"
    if not exists_exactly(vault, path):
        refuse_fences(where, f"row {cell!r} names {path!r}, which isn't in the vault (spelling and case must match)")
    return path


def vault_fences(vault, extra=()):
    """Every fenced path, vault-relative: the Fences table in VAULT/AGENTS.md, then any extra ones given.

    Refuses when there is no table to read, or a row it can't turn into one path in the vault.
    A scan that can't see the fences would open them."""
    manual = os.path.join(vault, "AGENTS.md")
    if not os.path.isfile(manual):
        refuse_fences(manual, "no AGENTS.md")
    with open(manual, encoding="utf-8") as f:
        cells = fence_cells(manual, f.read())
    fences = []
    for where, cell in [(manual, c) for c in cells] + [("--fence", e) for e in extra]:
        if cell.strip("*_ ") in NO_FENCE:
            continue
        path = fence_path(vault, where, cell)
        if path not in fences:
            fences.append(path)
    return fences


def vault_md_files(vault, fences=()):
    """Yield (relpath, abspath) for every .md in a vault, skipping .git, .obsidian and fences.
    A fence is a folder (everything under it) or a single file."""
    fenced_files = tuple(f.rstrip("/") for f in fences)
    fences = tuple(f + "/" for f in fenced_files)
    for dirpath, dirnames, filenames in os.walk(vault):
        rel_dir = os.path.relpath(dirpath, vault)
        rel_dir = "" if rel_dir == "." else rel_dir + "/"
        dirnames[:] = [d for d in dirnames
                       if not d.startswith(".") and not (rel_dir + d + "/").startswith(fences)]
        for fn in filenames:
            if fn.endswith(".md") and not os.path.islink(os.path.join(dirpath, fn)):
                rel = rel_dir + fn
                if not rel.startswith(fences) and rel not in fenced_files:
                    yield rel, os.path.join(dirpath, fn)


def pointers(text):
    """Yield (raw, canonical) for every real file-plane pointer in text."""
    for m in POINTER_RE.finditer(text):
        raw = m.group(1)
        if PLACEHOLDER_RE.search(raw):
            continue
        yield raw, tilde(raw)


def locked(abspath):
    """True if LibreOffice (or similar) has the file, or anything inside the folder, open."""
    if os.path.isdir(abspath):
        for dirpath, _, filenames in os.walk(abspath):
            if any(fn.startswith(".~lock.") for fn in filenames):
                return True
        return False
    d, b = os.path.split(abspath)
    return os.path.exists(os.path.join(d, f".~lock.{b}#"))


# ---- Workstreams: ID -> hub -> Area folder ----
#
# A workstream folder lives inside its Area's folder: <root>/<PREFIX> <Area Name>/YYYY-MM-DD-<ID> <Name>/,
# with <root> the work root while the workstream is live and the archive root once it is closed or
# archived. The Area comes from the hub's area: field, never from the ID's prefix: a workstream keeps
# its ID when it moves to another Area, so the prefix can name an Area it no longer belongs to. The
# Area's prefix is its hub's id_prefix:. A workstream with area: none sits at the root. A child
# workstream (parent: on its hub) sits flat in the Area folder beside its parent's, never inside it.
#
# Every name that goes into a path comes from a page anyone can edit, and fpmove.py creates and
# moves into whatever path comes out, so place() refuses a name that could leave the root.

WORKSTREAM_DIR_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-([A-Z][A-Z0-9]*-\d+) (\S.*)$")
AREA_DIR_RE = re.compile(r"^([A-Z][A-Z0-9]*) (\S.*)$")
WORKSTREAM_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")
ID_PREFIX_RE = re.compile(r"^[A-Z][A-Z0-9]*$")
COMMENT_RE = re.compile(r"\s+#.*$")
QUOTED_RE = re.compile(r"""^(["'])(.*?)\1(?:\s+#.*)?$""")
PATH_BREAKERS = ("/", "\\", "\0")
NO_AREA = "none"
ARCHIVED_STATUSES = ("closed", "archived")
ARCHIVE_DIR = "5. Archive/"
AREAS_DIR = "2. Areas/"
HUB_SUFFIX = "_hub.md"


class Hub:
    """One workstream hub, as its frontmatter states it."""

    def __init__(self, wid, area, status, name, rel):
        self.id, self.area, self.status, self.name, self.rel = wid, area, status, name, rel

    @property
    def archived(self):
        """True once the workstream is closed or archived: its hub sits in 5. Archive/ or says so."""
        return self.rel.startswith(ARCHIVE_DIR) or self.status in ARCHIVED_STATUSES

    @property
    def has_area(self):
        return self.area != NO_AREA


class Catalog:
    """Every workstream hub and Area prefix in the vault, plus what couldn't be settled.

    `duplicates` maps an ID to the hubs that tie for it (two live, or two archived and no live one):
    such an ID has no single hub to place it by."""

    def __init__(self, fences=()):
        self.hubs, self.prefixes, self.conflicts, self.duplicates = {}, {}, [], {}
        self.fences = tuple(fences)

    def conflict_lines(self):
        return self.conflicts + [f"{wid}: two hubs, {' and '.join(rels)}"
                                 for wid, rels in sorted(self.duplicates.items())]


def field_value(raw):
    """A frontmatter value without its quotes or a trailing ` # comment`."""
    quoted = QUOTED_RE.match(raw)
    if quoted:
        return quoted.group(2)
    return COMMENT_RE.sub("", raw).strip("\"'")


def frontmatter(text):
    """The top-level `key: value` lines of a page's leading --- block, however long it runs."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}
    fields = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*?)\s*$", line)
        if m:
            fields[m.group(1)] = field_value(m.group(2))
    return fields


def hub_title(text, wid):
    """The name in a hub's `# <ID> · <Name>` heading, or None."""
    m = re.search(r"^#\s+" + re.escape(wid) + r"\s*[·:—-]\s*(\S.*?)\s*$", text, re.M)
    return m.group(1) if m else None


def workstream_name(hub_rel, wid, text):
    """The vault's own workstream folder name. A closed hub's folder is named for its ID
    (5. Archive/<Area>/<ID>/), so the hub's `# <ID> · <Name>` heading stands in."""
    folder = os.path.basename(os.path.dirname(hub_rel))
    return (hub_title(text, wid) or folder) if folder == wid else folder


def add_hub(cat, hub):
    """Keep one hub per ID. A live hub beats an archived copy; two of the same kind tie."""
    have = cat.hubs.get(hub.id)
    if have is None or (have.archived and not hub.archived):
        cat.hubs[hub.id] = hub
        cat.duplicates.pop(hub.id, None)
    elif have.archived == hub.archived:
        cat.duplicates.setdefault(hub.id, [have.rel]).append(hub.rel)


def add_prefix(cat, area, prefix, rel):
    if not ID_PREFIX_RE.match(prefix):
        cat.conflicts.append(f"Area {area!r}: id_prefix {prefix!r} is not capitals and digits ({rel}); ignored")
        return
    have = cat.prefixes.get(area)
    if have and have != prefix:
        cat.conflicts.append(f"Area {area!r}: id_prefix {have} and {prefix} ({rel})")
    cat.prefixes.setdefault(area, prefix)


def catalog(vault, fences):
    """Read every hub in the vault, fences skipped. An Area's prefix is its hub's id_prefix:, keyed by
    the Area's folder name, which is what a project hub's area: names. An undecodable byte is read as
    U+FFFD, so one bad hub can't stop the scan."""
    cat = Catalog(fences)
    for rel, path in vault_md_files(vault, fences):
        if not rel.endswith(HUB_SUFFIX):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        fields = frontmatter(text)
        if fields.get("type") == "area" and fields.get("id_prefix"):
            add_prefix(cat, os.path.basename(os.path.dirname(rel)), fields["id_prefix"], rel)
        elif fields.get("type") == "project" and WORKSTREAM_ID_RE.match(fields.get("id", "")):
            wid = fields["id"]
            add_hub(cat, Hub(wid, fields.get("area", ""), fields.get("status", ""),
                             workstream_name(rel, wid, text), rel))
    return cat


def area_folder_name(area, cat):
    """`<PREFIX> <Area Name>`, or None when the Area has no known prefix."""
    prefix = cat.prefixes.get(area)
    return f"{prefix} {area}" if prefix else None


def area_is_readable(folder, cat):
    """True if an Area folder may be listed: an unfenced hub declares its prefix, and no fence covers
    `2. Areas/<Area Name>`. The names inside a fenced Area's folder are as private as its pages."""
    prefix, area = AREA_DIR_RE.match(folder).groups()
    page = AREAS_DIR + area
    fenced = any(page == f or page.startswith(f + "/") for f in (f.rstrip("/") for f in cat.fences))
    return prefix in cat.prefixes.values() and not fenced


def is_link(path):
    return os.path.islink(expand(path))


def real_dir(path):
    """A folder that is not a symlink. The resolver never lists what is inside a symlinked folder."""
    return os.path.isdir(expand(path)) and not is_link(path)


def dir_or_link(path):
    """A folder, or a symlink (dangling included): a symlinked folder still carries its name."""
    return os.path.isdir(expand(path)) or is_link(path)


def root_folders(rts):
    """(name, ~-path) of every folder or symlink to one at the work and archive roots, the archive
    root skipped where it sits inside the work root."""
    archive = rts.get("archive")
    for label in ("work", "archive"):
        root = rts.get(label)
        if not root or not os.path.isdir(expand(root)):
            continue
        for n in sorted(os.listdir(expand(root))):
            p = f"{root}/{n}"
            if not n.startswith(".") and p != archive and dir_or_link(p):
                yield n, p


def workstream_folders(rts, cat):
    """Every workstream folder in the work and archive roots: at a root, or one level down inside a
    readable Area folder. Yields (id, ~-path). A symlinked workstream folder is listed, so place()
    can refuse its ID rather than call it missing; a symlinked Area folder is never descended into."""
    for n, p in root_folders(rts):
        m = WORKSTREAM_DIR_RE.match(n)
        if m:
            yield m.group(2), p
        elif AREA_DIR_RE.match(n) and real_dir(p) and area_is_readable(n, cat):
            for sub in sorted(os.listdir(expand(p))):
                sm = WORKSTREAM_DIR_RE.match(sub)
                if sm and dir_or_link(f"{p}/{sub}"):
                    yield sm.group(2), f"{p}/{sub}"


def unread_area_folders(rts, cat):
    """(~-path, count of folders inside) for each Area folder workstream_folders() doesn't list
    because it is fenced or its prefix is unknown. A symlinked one is never listed into."""
    for n, p in root_folders(rts):
        if AREA_DIR_RE.match(n) and real_dir(p) and not area_is_readable(n, cat):
            inside = [s for s in os.listdir(expand(p)) if not s.startswith(".")]
            yield p, sum(1 for s in inside if os.path.isdir(expand(f"{p}/{s}")))


def unsafe_component(name):
    """True if a name can't stand as one folder name: it holds a separator or NUL, or is . or .."""
    return name in ("", ".", "..") or any(c in name for c in PATH_BREAKERS)


def stays_under(path, root):
    """True if path, resolved lexically, is inside root."""
    return os.path.normpath(expand(path)).startswith(os.path.normpath(expand(root)) + os.sep)


def resolves_under(path, root):
    """True if path, every symlink on it followed, is root or inside it, root's symlinks followed too."""
    real, real_root = os.path.realpath(expand(path)), os.path.realpath(expand(root))
    return real == real_root or real.startswith(real_root + os.sep)


class Placement:
    """Where one workstream's folder is, and where its hub says it belongs. `why` says why `target`
    is None."""

    def __init__(self, wid, hub, current, target, why=""):
        self.id, self.hub, self.current, self.target, self.why = wid, hub, current, target, why

    @property
    def in_place(self):
        return len(self.current) == 1 and self.current[0] == self.target


def place(wid, cat, rts, found, today=None):
    """Resolve a workstream ID to its folder. `current` lists the folders in `found` carrying the ID;
    `target` is where the one folder belongs (its own name kept, or a new `<today>-<ID> <Name>`).
    target is None, with `why` set, when a symlinked folder carries the ID, the ID has no single
    readable hub, its Area has no prefix, two folders carry it, or the path would leave its root, by
    a name or through a symlink."""
    hub = cat.hubs.get(wid)
    current = sorted(p for i, p in found if i == wid)

    def unplaced(why):
        return Placement(wid, hub, current, None, why)

    linked = [c for c in current if is_link(c)]
    if linked:
        return unplaced(f"a symlinked folder carries this ID: `{linked[0]}` (not followed)")
    if hub is None:
        return unplaced("no readable hub for this ID in the vault")
    if wid in cat.duplicates:
        return unplaced("two hubs carry this ID: " + "; ".join(f"`{r}`" for r in cat.duplicates[wid]))
    if len(current) > 1:
        return unplaced("more than one folder carries this ID: " + "; ".join(f"`{c}`" for c in current))
    root = rts.get("archive" if hub.archived else "work")
    if not root:
        return unplaced(f"no {'archive' if hub.archived else 'work'} root in registry/endpoints.md")
    folder = area_folder_name(hub.area, cat) if hub.has_area else None
    if hub.has_area and not folder:
        return unplaced(f"Area {hub.area!r} has no hub with an id_prefix:")
    name = (os.path.basename(current[0]) if current else
            f"{(today or datetime.date.today()).isoformat()}-{wid} {hub.name}")
    parts = [folder, name] if folder else [name]
    bad = next((part for part in parts if unsafe_component(part)), None)
    if bad is not None:
        return unplaced(f"the folder name {bad!r} holds a path separator, NUL, or is . or ..")
    target = "/".join([root] + parts)
    if not stays_under(target, root):
        return unplaced(f"`{target}` falls outside `{root}`")
    # fpmove.py creates the missing folders and moves in: a symlink on the way would land it outside the root
    on_the_way = [root] + ([f"{root}/{folder}"] if folder else [])
    link = next((step for step in on_the_way if is_link(step)), None)
    if link or not resolves_under(os.path.dirname(target), root):
        return unplaced(f"`{link or os.path.dirname(target)}` is or runs through a symlink; "
                        "nothing is moved or created through one")
    return Placement(wid, hub, current, target)
