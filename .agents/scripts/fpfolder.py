#!/usr/bin/env python3
"""Resolve a workstream ID to its file-plane folder, from its hub's area: (never the ID's prefix).

    fpfolder.py VAULT ID              # the folder's path: where it is, or where it is to be created
    fpfolder.py VAULT --plan          # every workstream folder not where its hub says, as a table
    fpfolder.py VAULT --plan --tsv    # the same moves as an fpmove.py --batch plan

A workstream folder lives inside its Area's folder, `<root>/<PREFIX> <Area Name>/YYYY-MM-DD-<ID> <Name>/`,
with <root> the work root while the workstream is live and the archive root once it is closed or
archived (both from the vault's registry/endpoints.md). The prefix is the Area hub's id_prefix:.
`area: none` puts it at the root. A child workstream sits flat in its Area folder. Hubs are read
from VAULT, every path in the Fences table of its AGENTS.md skipped (plus any --fence).

ID mode prints one ~-path on stdout and says on stderr whether the folder exists yet; a new folder
is dated today and named for the vault's workstream folder. It exits 2 when the ID has no readable
hub or two hubs carry it, its Area has no prefix, two folders carry it, a symlinked folder carries
it, or the path would leave its root: a name in it holds a separator or is . or .., or the root or
Area folder is a symlink. Plan mode only reads; nothing on disk changes, and --tsv names on stderr
what it leaves out. An Area folder whose Area is fenced, or whose prefix no unfenced hub declares,
is counted, never listed.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fplib  # noqa: E402

UNPLACED = 2


def show_one(wid, cat, rts):
    p = fplib.place(wid, cat, rts, list(fplib.workstream_folders(rts, cat)))
    if p.target is None:
        print(f"{wid}: {p.why}", file=sys.stderr)
        return UNPLACED
    print(p.target)
    if not p.current:
        state = "not created yet"
    elif p.in_place:
        state = "exists"
    else:
        state = f"exists at `{p.current[0]}`, which is not where it belongs (fpfolder.py VAULT --plan)"
    print(f"{wid}: {state}", file=sys.stderr)
    return 0


def plan(cat, rts):
    """(moves, unplaced): moves as (placement, from); unplaced as (id, path, why)."""
    found = list(fplib.workstream_folders(rts, cat))
    moves, unplaced = [], []
    for wid in sorted({i for i, _ in found}):
        p = fplib.place(wid, cat, rts, found)
        if p.target is None:
            unplaced += [(wid, c, p.why) for c in p.current]
        elif not p.in_place:
            moves.append((p, p.current[0]))
    return moves, unplaced


def warnings(cat, rts, unplaced):
    """What the plan leaves alone and why, one line each."""
    lines = [f"- {wid} `{path}`: {why}" for wid, path, why in unplaced]
    lines += [f"- `{path}`: {n} folders inside not listed (Area fenced, or no unfenced hub declares its prefix)"
              for path, n in fplib.unread_area_folders(rts, cat)]
    return lines + [f"- conflict: {c}" for c in cat.conflict_lines()]


def show_plan(cat, rts, tsv):
    moves, unplaced = plan(cat, rts)
    if tsv:  # stdout feeds fpmove.py --batch; what it leaves out goes to stderr, so it is still seen
        for p, src in moves:
            print(f"{src}\t{p.target}\t{p.id} into its Area folder (hub area: {p.hub.area}, status: {p.hub.status})")
        for line in warnings(cat, rts, unplaced):
            print(line, file=sys.stderr)
        return 0
    print("| ID | From | To | Hub status | Hub area: | Hub |")
    print("|---|---|---|---|---|---|")
    for p, src in moves:
        h = p.hub
        print(f"| {p.id} | `{src}` | `{p.target}` | {h.status or '—'} | {h.area or '—'} | `{h.rel}` |")
    print(f"\n{len(moves)} to move · {len(unplaced)} left in place")
    for line in warnings(cat, rts, unplaced):
        print(line)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("vault")
    ap.add_argument("id", nargs="?")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--tsv", action="store_true", help="with --plan: print an fpmove.py --batch plan")
    ap.add_argument("--fence", action="append", default=[],
                    help="another path to fence, beyond the Fences table in VAULT/AGENTS.md")
    a = ap.parse_args()
    if bool(a.id) == a.plan:
        ap.error("give an ID, or --plan")
    if a.tsv and not a.plan:
        ap.error("--tsv goes with --plan")
    fplib.use_vault(a.vault)
    fplib.require_registry()
    cat = fplib.catalog(a.vault, fplib.vault_fences(a.vault, a.fence))
    rts = fplib.roots()
    sys.exit(show_plan(cat, rts, a.tsv) if a.plan else show_one(a.id, cat, rts))


if __name__ == "__main__":
    main()
