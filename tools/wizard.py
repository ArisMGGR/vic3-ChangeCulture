"""
Interactive wizard for custom_entries.toml (custom cultures / religions for the Create menu).

    python tools/wizard.py
    python tools/wizard.py --game "D:/SteamLibrary/steamapps/common/Victoria 3"

It checks every answer against the installed game, writes a correctly formatted
custom_entries.toml, and can run tools/generate.py for you at the end.
"""
import argparse
import difflib
import re
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate as gen  # noqa: E402

HEADER = """\
# Custom cultures and religions for the "Create" menu of Change Nation Focus.
#
# Easiest way to edit this file:   python tools/wizard.py
# After editing it by hand, run:   python tools/generate.py
# Each entry becomes a real culture / religion in the game. It stays hidden
# until a country creates it from Change Nation Focus > Create.
#
# Fields
#   name    (required)  Name shown in game.
#   base    (required)  An existing culture / religion key to copy from
#                       (e.g. romanian, north_german, orthodox, sunni).
#                       Cultures copy heritage, language, traditions, names and looks.
#                       Religions copy their family (Christian, Islamic, ...) and icon.
#   color   (optional)  [R, G, B] from 0 to 255. Picked automatically if left out.
#   plural  (optional)  Cultures only: plural demonym, e.g. "Danubians". Defaults to name.
#   id      (optional)  Internal key. Defaults to one made from the name.
#                       Once you use an entry in a save, don't rename it unless you set
#                       `id` to the old key, or that save will lose the culture / religion.
"""

KINDS = {"culture": "cnf_cu_", "religion": "cnf_rel_"}
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")  # not allowed in TOML strings


# --------------------------------------------------------------------------- input helpers
def ask(prompt, default=None, allow_empty=False):
    suffix = f" [{default}]" if default not in (None, "") else ""
    while True:
        try:
            value = input(f"{prompt}{suffix}: ").strip()
        except EOFError:
            print()
            sys.exit(0)
        if value:
            return value
        if default not in (None, ""):
            return default
        if allow_empty:
            return ""
        print("  Please enter a value.")


def ask_yes_no(prompt, default=True):
    d = "Y/n" if default else "y/N"
    while True:
        v = ask(f"{prompt} ({d})", allow_empty=True).lower()
        if not v:
            return default
        if v in ("y", "yes"):
            return True
        if v in ("n", "no"):
            return False
        print("  Please answer y or n.")


def ask_choice(prompt, options):
    """options: list of (key, label). Returns key."""
    print()
    for i, (_, label) in enumerate(options, 1):
        print(f"  {i}) {label}")
    while True:
        v = ask(prompt)
        if v.isdecimal() and 1 <= int(v) <= len(options):
            return options[int(v) - 1][0]
        print(f"  Enter a number from 1 to {len(options)}.")


# --------------------------------------------------------------------------- game data
class GameData:
    def __init__(self, game: Path):
        loc = gen.read_loc(game / "game" / "localization" / "english")
        self.bases = {}
        for kind, sub in (("culture", "common/cultures"), ("religion", "common/religions")):
            keys = list(dict.fromkeys(gen.collect(game, sub)))
            self.bases[kind] = {k: loc.get(k, k) for k in keys}

    def find(self, kind, text):
        """Return (exact_key or None, suggestions[(key, name)])."""
        table = self.bases[kind]
        t = text.strip().lower()
        if t in table:
            return t, []
        by_name = {v.lower(): k for k, v in table.items()}
        if t in by_name:
            return by_name[t], []
        hits = [(k, v) for k, v in table.items() if t in k or t in v.lower()]
        if not hits:
            names = difflib.get_close_matches(t, list(by_name), n=8, cutoff=0.5)
            hits = [(by_name[n], table[by_name[n]]) for n in names]
        return None, sorted(hits, key=lambda x: x[1])[:15]


def ask_base(data, kind, default=None):
    while True:
        text = ask(f"Existing {kind} to copy from (key or name, e.g. "
                   f"{'Romanian' if kind == 'culture' else 'Orthodox'}; '?' lists all)", default)
        if text == "?":
            items = sorted(data.bases[kind].items(), key=lambda x: x[1])
            for i in range(0, len(items), 3):
                print("  " + "".join(f"{v} ({k})".ljust(42) for k, v in items[i:i + 3]))
            continue
        key, hits = data.find(kind, text)
        if key:
            print(f"  -> {data.bases[kind][key]} ({key})")
            return key
        if not hits:
            print(f"  No {kind} matches '{text}'. Type '?' to see the full list.")
            continue
        if len(hits) == 1 and ask_yes_no(f"  Did you mean {hits[0][1]} ({hits[0][0]})?"):
            return hits[0][0]
        if len(hits) > 1:
            choice = ask_choice("Pick one (number)", hits + [(None, "None of these, search again")])
            if choice:
                return choice


def parse_color(text):
    text = text.strip()
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", text)
    if m:
        h = m.group(1)
        return [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    parts = re.split(r"[\s,]+", text.strip("[]() "))
    if len(parts) == 3 and all(p.isdecimal() and 0 <= int(p) <= 255 for p in parts):
        return [int(p) for p in parts]
    return None


def ask_color(default=None):
    d = " ".join(map(str, default)) if default else ""
    hint = "blank = keep, 'auto' = automatic" if default else "blank = automatic"
    while True:
        v = ask(f"Colour as R G B (0-255) or hex like #7838B4, {hint}", d, allow_empty=True)
        if not v or v.lower() == "auto":
            return None
        c = parse_color(v)
        if c:
            return c
        print("  Not a valid colour. Examples: 120 60 180   or   #7838B4")


# --------------------------------------------------------------------------- file I/O
def load(path: Path):
    if not path.exists():
        return {"culture": [], "religion": []}
    cfg = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    # Refuse files the wizard can't round-trip, so saving never silently drops anything.
    unknown = sorted(set(cfg) - set(KINDS))
    if unknown:
        sys.exit(f"{path.name}: unknown section(s) {unknown}; fix them by hand "
                 f"(use [[culture]] or [[religion]]) before running the wizard.")
    out = {"culture": list(cfg.get("culture", [])), "religion": list(cfg.get("religion", []))}
    for kind, entries in out.items():
        for e in entries:
            if not (isinstance(e, dict) and isinstance(e.get("name"), str) and e["name"].strip()
                    and isinstance(e.get("base"), str) and e["base"].strip()):
                sys.exit(f"{path.name}: every [[{kind}]] entry needs text 'name' and 'base': {e}")
            extra = sorted(set(e) - gen.FIELDS)
            if extra:
                sys.exit(f"{path.name}: [[{kind}]] '{e['name']}' has unknown field(s) {extra}; "
                         f"allowed: {', '.join(sorted(gen.FIELDS))}. Fix them by hand first.")
            for field in ("id", "plural"):
                if field in e and not (isinstance(e[field], str) and e[field].strip()):
                    sys.exit(f"{path.name}: [[{kind}]] '{e['name']}': '{field}' must be non-empty text.")
            for field in ("name", "plural"):
                if field in e and gen.LOC_MARKUP.search(e[field]):
                    sys.exit(f"{path.name}: [[{kind}]] '{e['name']}': '{field}' can't contain any of "
                             f"[ ] # $ \\ (they are formatting codes in game text). Fix it by hand first.")
            if kind == "religion" and "plural" in e:
                sys.exit(f"{path.name}: [[religion]] '{e['name']}': 'plural' is for cultures only; "
                         f"remove it by hand first.")
            c = e.get("color")
            if c is not None and not (isinstance(c, list) and len(c) == 3
                                      and all(type(v) is int and 0 <= v <= 255 for v in c)):
                sys.exit(f"{path.name}: [[{kind}]] '{e['name']}': color must be [R, G, B] with 0-255 values.")
    return out


def has_own_comments(path: Path):
    """True if the file has # comment lines that are not part of the standard HEADER."""
    if not path.exists():
        return False
    header = {line.strip() for line in HEADER.splitlines()}
    return any(line.strip().startswith("#") and line.strip() not in header
               for line in path.read_text(encoding="utf-8-sig").splitlines())


def toml_str(s):
    s = s.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + CONTROL_CHARS.sub(lambda m: f"\\u{ord(m.group()):04x}", s) + '"'


def save(path: Path, cfg):
    out = [HEADER]
    for kind in ("culture", "religion"):
        for e in cfg[kind]:
            out.append(f"\n[[{kind}]]")
            if e.get("id"):
                out.append(f"id = {toml_str(e['id'])}")
            out.append(f"name = {toml_str(e['name'])}")
            out.append(f"base = {toml_str(e['base'])}")
            if kind == "culture" and e.get("plural") and e["plural"] != e["name"]:
                out.append(f"plural = {toml_str(e['plural'])}")
            if e.get("color"):
                out.append(f"color = [{', '.join(map(str, e['color']))}]")
    text = "\n".join(out) + "\n"
    tomllib.loads(text)  # sanity check: never write a file that doesn't parse
    path.write_text(text, encoding="utf-8", newline="\n")


def key_of(kind, e):
    return KINDS[kind] + gen.slug(e.get("id") or e["name"])


def describe(kind, e, data):
    base = data.bases[kind].get(e["base"], e["base"])
    extra = []
    if kind == "culture" and e.get("plural") and e["plural"] != e["name"]:
        extra.append(f"plural: {e['plural']}")
    extra.append("colour: " + (" ".join(map(str, e["color"])) if e.get("color") else "auto"))
    return f"{e['name']}  (from {base}; {', '.join(extra)})"


# --------------------------------------------------------------------------- actions
def edit_entry(kind, cfg, data, entry=None):
    """Add a new entry (entry=None) or edit an existing one. Returns the entry or None."""
    old = dict(entry or {})
    taken = {key_of(k, e) for k in KINDS for e in cfg[k] if e is not entry}
    print(f"\n--- {'Edit' if entry else 'New'} {kind} ---")
    while True:
        name = ask("Name shown in game", old.get("name"))
        if not any(c.isalnum() for c in name):
            print("  The name needs at least one letter or number.")
            continue
        if gen.LOC_MARKUP.search(name):
            print("  The name can't contain any of [ ] # $ \\ (they are formatting codes in game text).")
            continue
        if CONTROL_CHARS.search(name):
            print("  The name can't contain control characters.")
            continue
        e = {"name": name}
        if old.get("id"):
            e["id"] = old["id"]
        elif entry and gen.slug(old["name"]) and gen.slug(name) != gen.slug(old["name"]):
            # Keep the internal key stable so existing saves don't lose this entry.
            print(f"  Note: keeping the old internal id '{gen.slug(old['name'])}' so saves that use it keep working.")
            e["id"] = gen.slug(old["name"])
        kept_id = e.get("id")
        while not gen.slug(e.get("id") or name):
            # Names in other scripts (e.g. Cyrillic, Greek) give no a-z / 0-9 key: ask for one.
            print("  The game needs an internal id made of letters a-z and digits for this name.")
            e["id"] = gen.slug(ask("Internal id (e.g. siberian)"))
        k = key_of(kind, e)
        if k in taken and kept_id:
            # The kept id can't change with the name, so no new name can fix the clash.
            print(f"  This entry's internal id '{kept_id}' is also used by another entry. "
                  f"Remove one of them first; this edit is cancelled.")
            return None
        if k in taken:
            print(f"  '{name}' clashes with another custom entry. Pick a different name.")
            continue
        break
    e["base"] = ask_base(data, kind, old.get("base"))
    if kind == "culture":
        while True:
            e["plural"] = ask("Plural (e.g. Danubians)", old.get("plural") or name)
            if CONTROL_CHARS.search(e["plural"]):
                print("  The plural can't contain control characters.")
                continue
            if not gen.LOC_MARKUP.search(e["plural"]):
                break
            print("  The plural can't contain any of [ ] # $ \\ (they are formatting codes in game text).")
    e["color"] = ask_color(old.get("color"))
    print(f"\n  {describe(kind, e, data)}")
    return e if ask_yes_no("Save this entry?") else None


def pick_entry(kind, cfg, data, verb):
    if not cfg[kind]:
        print(f"\n  There are no {kind} entries yet.")
        return None
    opts = [(i, describe(kind, e, data)) for i, e in enumerate(cfg[kind])] + [(None, "Cancel")]
    return ask_choice(f"Which {kind} to {verb}? (number)", opts)


def show(cfg, data):
    for kind in ("culture", "religion"):
        print(f"\n{kind.title()}s:")
        if not cfg[kind]:
            print("  (none)")
        for e in cfg[kind]:
            print(f"  - {describe(kind, e, data)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", type=Path, default=gen.DEFAULT_GAME)
    args = ap.parse_args()
    if not (args.game / "game").exists():
        sys.exit(f"Victoria 3 not found at {args.game}. Use --game \"<path to Victoria 3>\".")

    print("Change Nation Focus - custom culture / religion wizard")
    print("Loading game data...")
    data = GameData(args.game)
    cfg = load(gen.CONFIG)
    if has_own_comments(gen.CONFIG):
        print(f"Note: saving rewrites {gen.CONFIG.name} with the standard header; "
              f"your own # comments in it will not be kept.")
    changed = False

    while True:
        show(cfg, data)
        action = ask_choice("What do you want to do? (number)", [
            ("add_culture", "Add a culture"),
            ("add_religion", "Add a religion"),
            ("edit", "Edit an entry"),
            ("remove", "Remove an entry"),
            ("done", "Save and finish"),
            ("quit", "Quit without saving"),
        ])
        if action in ("add_culture", "add_religion"):
            kind = action.split("_")[1]
            e = edit_entry(kind, cfg, data)
            if e:
                cfg[kind].append(e)
                changed = True
        elif action in ("edit", "remove"):
            kind = ask_choice("Culture or religion? (number)", [("culture", "Culture"), ("religion", "Religion")])
            i = pick_entry(kind, cfg, data, action)
            if i is None:
                continue
            if action == "edit":
                e = edit_entry(kind, cfg, data, cfg[kind][i])
                if e:
                    cfg[kind][i] = e
                    changed = True
            else:
                print("  Warning: saves that already use this entry will lose it.")
                if ask_yes_no(f"Remove {cfg[kind][i]['name']}?", default=False):
                    del cfg[kind][i]
                    changed = True
        elif action == "quit":
            if not changed or ask_yes_no("Discard your changes?", default=False):
                print("Nothing saved.")
                return
        else:
            break

    save(gen.CONFIG, cfg)
    print(f"\nSaved {gen.CONFIG}")
    if ask_yes_no("Rebuild the mod now (runs tools/generate.py)?"):
        cmd = [sys.executable, str(Path(__file__).with_name("generate.py")), "--game", str(args.game)]
        sys.exit(subprocess.call(cmd))
    print("Run  python tools/generate.py  before playing so the game picks up your changes.")


if __name__ == "__main__":
    main()
