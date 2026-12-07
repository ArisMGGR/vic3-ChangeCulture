"""
Generates the "Change Nation Focus" Victoria 3 mod from the installed game's data.

Re-run this after a game patch so the culture / religion lists match the game:

    python tools/generate.py
    python tools/generate.py --game "D:/SteamLibrary/steamapps/common/Victoria 3"

Output goes to ./ChangeNationFocus (the mod folder).
"""
import argparse
import colorsys
import json
import tomllib
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD_DIR = ROOT / "ChangeNationFocus"
CONFIG = ROOT / "custom_entries.toml"
DEFAULT_GAME = Path(r"C:/Program Files (x86)/Steam/steamapps/common/Victoria 3")

NS = "change_nation_focus"
PAGE_SIZE = 8          # entries per page (keeps the event window short)
GROUP_MAX = 40         # max cultures per alphabetical group on the culture index

TEXTICON_PREFIX = "cnf_rel_"

# Goods a created culture can pick as obsessions / taboos (the ones vanilla uses for these).
TRAIT_GOODS = ["coffee", "fish", "fruit", "grain", "groceries", "liquor", "meat",
               "opium", "small_arms", "sugar", "tea", "tobacco", "wine"]
MAX_PICKS = 2

# Share of the capital's population converted when a culture / religion is created.
CAPITAL_CONVERT = 0.1

# Timed, decaying penalty applied whenever the religion or a culture is changed.
# While it is active the decision is locked.
MODIFIER = "modifier_cnf_recently_modified_national_identity"
MODIFIER_YEARS = 10
MODIFIER_NAME = "Recently Modified National Identity"
MODIFIER_EFFECTS = {
    "country_bureaucracy_mult": -0.5,       # -50% Bureaucracy
    "country_authority_mult": -0.25,        # -25% Authority
    "country_influence_mult": -0.33,        # -33% Influence
    "country_legitimacy_base_add": -20,     # -20 Legitimacy
    "state_turmoil_effects_mult": 0.5,      # +50% State Penalties from Turmoil
    "state_mortality_turmoil_mult": 0.05,   # +5% Mortality per Turmoil
}
PENALTY = (f"\t\tadd_modifier = {{\n"
           f"\t\t\tname = {MODIFIER}\n"
           f"\t\t\tyears = {MODIFIER_YEARS}\n"
           f"\t\t\tis_decaying = yes\n"
           f"\t\t}}")

BOM = "\ufeff"
TOP_KEY = re.compile(r"^([A-Za-z0-9_]+)\s*=\s*\{")
LOC_LINE = re.compile(r'^\s*([A-Za-z0-9_.\-]+):\d*\s*"(.*)"\s*$')


def top_level_keys(path: Path):
    """Return keys defined at brace depth 0 of a Paradox script file."""
    keys, depth = [], 0
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.split("#", 1)[0]
        if depth == 0:
            m = TOP_KEY.match(line.strip())
            if m:
                keys.append(m.group(1))
        depth += line.count("{") - line.count("}")
    return keys


def top_level_blocks(path: Path):
    """Return {key: block_text} for top-level blocks of a Paradox script file."""
    blocks, depth, key, buf = {}, 0, None, []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.split("#", 1)[0]
        if depth == 0:
            m = TOP_KEY.match(line.strip())
            if m:
                key, buf = m.group(1), []
        if key:
            buf.append(line)
        depth += line.count("{") - line.count("}")
        if depth == 0 and key:
            blocks[key] = "\n".join(buf)
            key = None
    return blocks


def read_religions(game: Path):
    """Return [(key, icon_path, heritage)] in game file order."""
    out = []
    for f in sorted((game / "game" / "common" / "religions").glob("*.txt")):
        for key, block in top_level_blocks(f).items():
            icon = re.search(r'\bicon\s*=\s*"?([^"\s]+)"?', block)
            heritage = re.search(r"\bheritage\s*=\s*([A-Za-z0-9_]+)", block)
            out.append((key, icon.group(1) if icon else None,
                        heritage.group(1) if heritage else "zzz_none"))
    return out


def strip_field(block: str, field: str):
    """Remove `field = { ... }` (brace-aware) from a script block."""
    m = re.search(rf"(?m)^\s*{field}\s*=\s*\{{", block)
    if not m:
        return block
    depth, i = 0, m.end() - 1
    while i < len(block):
        depth += {"{": 1, "}": -1}.get(block[i], 0)
        i += 1
        if depth == 0:
            break
    return block[:m.start()] + block[i:]


def auto_color(i: int):
    h = (i * 0.618033988749895) % 1.0
    r, g, b = colorsys.hsv_to_rgb(h, 0.55, 0.75)
    return [round(r * 255), round(g * 255), round(b * 255)]


def slug(text: str):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


FIELDS = {"name", "base", "color", "plural", "id"}
LOC_MARKUP = re.compile(r"[\[\]#$\\]")


def load_config(path: Path, culture_blocks: dict, religion_blocks: dict):
    """Read custom_entries.toml and return (cultures, religions) lists of dicts."""
    if not path.exists():
        return [], []
    cfg = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    unknown = sorted(set(cfg) - {"culture", "religion"})
    if unknown:
        raise SystemExit(f"{path.name}: unknown section(s) {unknown}; use [[culture]] or [[religion]]")
    used, color_i = set(), 0

    def entries(kind, prefix, blocks):
        nonlocal color_i
        out = []
        items = cfg.get(kind, [])
        if not isinstance(items, list) or not all(isinstance(e, dict) for e in items):
            raise SystemExit(f"[{kind}] entries must be written as [[{kind}]] tables")
        for e in items:
            name, base = e.get("name"), e.get("base")
            if not name or not base:
                raise SystemExit(f"[{kind}] entries need both 'name' and 'base': {e}")
            extra = sorted(set(e) - FIELDS)
            if extra:
                raise SystemExit(f"[{kind}] '{name}': unknown field(s) {extra}; "
                                 f"allowed: {', '.join(sorted(FIELDS))}")
            for field in ("name", "base", "id", "plural"):
                if field in e and not (isinstance(e[field], str) and e[field].strip()):
                    raise SystemExit(f"[{kind}] '{name}': '{field}' must be non-empty text")
            for field in ("name", "plural"):
                if field in e and LOC_MARKUP.search(e[field]):
                    raise SystemExit(f"[{kind}] '{name}': '{field}' can't contain any of "
                                     f"[ ] # $ \\ (they are formatting codes in game text)")
            if base not in blocks:
                raise SystemExit(f"[{kind}] '{name}': base '{base}' does not exist in the game")
            suffix = slug(e.get("id") or name)
            if not suffix:
                raise SystemExit(f"[{kind}] '{name}': the name has no letters a-z or digits to "
                                 f"build an internal key from; add an 'id' such as id = \"my_{kind}\"")
            key = prefix + suffix
            if key in used or key in blocks:
                raise SystemExit(f"[{kind}] '{name}': id '{key}' is already used")
            used.add(key)
            color = e["color"] if "color" in e else auto_color(color_i)
            color_i += 1
            if (not isinstance(color, list) or len(color) != 3
                    or not all(type(c) is int and 0 <= c <= 255 for c in color)):
                raise SystemExit(f"[{kind}] '{name}': color must be [R, G, B] with 0-255 values")
            out.append({"key": key, "name": name, "base": base, "color": color,
                        "plural": e.get("plural", name)})
        return out

    return (entries("culture", "cnf_cu_", culture_blocks),
            entries("religion", "cnf_rel_", religion_blocks))


def custom_definition(entry, base_block: str, drop_fields):
    block = re.sub(rf"^\s*{entry['base']}\s*=", f"{entry['key']} =", base_block, count=1)
    for f in drop_fields:
        block = strip_field(block, f)
    r, g, b = entry["color"]
    block, n = re.subn(r"(?m)^(\s*)color\s*=\s*(?:rgb|hsv|hsv360)?\s*\{[^}]*\}",
                       rf"\1color = rgb{{ {r} {g} {b} }}", block, count=1)
    if not n:  # base has no colour line: add one after the opening brace
        block = block.replace("{", f"{{\n\tcolor = rgb{{ {r} {g} {b} }}", 1)
    return block.rstrip() + "\n"


def read_loc(folder: Path):
    loc = {}
    for f in folder.rglob("*_l_english.yml"):
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            m = LOC_LINE.match(line)
            if m:
                loc.setdefault(m.group(1), m.group(2))
    return loc


def collect(game: Path, sub: str):
    keys = []
    for f in sorted((game / "game" / sub).glob("*.txt")):
        keys += top_level_keys(f)
    return keys


def pages(items, size=PAGE_SIZE):
    return [items[i:i + size] for i in range(0, len(items), size)] or [[]]


def letter_groups(items):
    """Group (key, name) items by first letter, merging consecutive letters up to GROUP_MAX."""
    by_letter = {}
    for key, name in items:
        by_letter.setdefault(name[:1].upper(), []).append((key, name))
    groups, cur, letters = [], [], []
    for letter in sorted(by_letter):
        bucket = by_letter[letter]
        if cur and len(cur) + len(bucket) > GROUP_MAX:
            groups.append((letters, cur))
            cur, letters = [], []
        cur += bucket
        letters.append(letter)
    if cur:
        groups.append((letters, cur))
    return groups


class Builder:
    def __init__(self):
        self.next_id = 1
        self.events = []
        self.loc = {}

    def new_id(self):
        i = self.next_id
        self.next_id += 1
        return f"{NS}.{i}"

    def event(self, eid, title, desc, options, image="unspecific_politicians_arguing"):
        tkey, dkey = f"{eid}.t", f"{eid}.d"
        self.loc[tkey], self.loc[dkey] = title, desc
        body = "\n".join(options)
        self.events.append(f"""{eid} = {{
\ttype = country_event
\tplacement = root
\ttitle = {tkey}
\tdesc = {dkey}
\tevent_image = {{
\t\tvideo = "{image}"
\t}}
\ton_created_soundeffect = "event:/SFX/UI/Alerts/event_appear"
\ticon = "gfx/interface/icons/event_icons/event_portrait.dds"
\tduration = 3

{body}
}}
""")

    def option(self, key, text, effect="", trigger="", default=False):
        self.loc[key] = text
        parts = [f"\t\tname = {key}"]
        if default:
            parts.append("\t\tdefault_option = yes")
        if trigger:
            parts.append(f"\t\ttrigger = {{\n{trigger}\n\t\t}}")
        if effect:
            parts.append(effect)
        return "\toption = {\n" + "\n".join(parts) + "\n\t}"


def goto(eid):
    return f"\t\ttrigger_event = {{ id = {eid} popup = yes }}"


def created(key):
    return f"cnf_created_{key}"


def has_created(key):
    return f"has_global_variable = {created(key)}"


def mark_created(key):
    return f"\t\tset_global_variable = {{ name = {created(key)} value = yes }}"


def switch_culture(key):
    return (f"\t\tadd_primary_culture = cu:{key}\n"
            f"\t\tevery_primary_culture = {{\n"
            f"\t\t\tlimit = {{ NOT = {{ this = cu:{key} }} }}\n"
            f"\t\t\tprev = {{ remove_primary_culture = prev }}\n"
            f"\t\t}}")


def convert_capital_culture(key):
    return (f"\t\tcapital = {{\n"
            f"\t\t\tevery_scope_pop = {{\n"
            f"\t\t\t\tchange_pop_culture = {{ target = cu:{key} value = {CAPITAL_CONVERT} }}\n"
            f"\t\t\t}}\n"
            f"\t\t}}")


def convert_capital_religion(key):
    return (f"\t\tcapital = {{\n"
            f"\t\t\tconvert_population = {{ target = rel:{key} value = {CAPITAL_CONVERT} }}\n"
            f"\t\t}}")


def switch_religion(key):
    return (f"\t\tset_state_religion = rel:{key}\n"
            f"\t\tstate_religion_switch_effect = yes")


def build(game: Path, custom_cu, custom_rel):
    loc_en = read_loc(game / "game" / "localization" / "english")
    culture_keys = collect(game, "common/cultures")
    name = lambda k: loc_en.get(k, k.replace("_", " ").title())

    cultures = sorted(((k, name(k)) for k in dict.fromkeys(culture_keys)), key=lambda x: x[1].lower())

    # Religions: keep members of the same religious heritage (Christian, Islamic, ...) together,
    # groups in the order they first appear in the game files, members in game file order.
    # Custom religions come last and only show once created.
    rel_data = list({k: (k, icon, h) for k, icon, h in read_religions(game)}.values())  # last definition wins
    group_order = list(dict.fromkeys(h for _, _, h in rel_data))
    rel_data.sort(key=lambda r: group_order.index(r[2]))
    icons = {k: icon for k, icon, _ in rel_data if icon}
    religions = [(k, False) for k, _, _ in rel_data]
    for e in custom_rel:
        religions.append((e["key"], True))
        if e["base"] in icons:
            icons[e["key"]] = icons[e["base"]]

    # Culture index groups: (label, [(key, name)], is_custom)
    cul_groups = []
    if custom_cu:
        cul_groups.append(("Custom", [(e["key"], e["name"]) for e in custom_cu], True))
    for letters, items in letter_groups(cultures):
        label = letters[0] if len(letters) == 1 else f"{letters[0]} - {letters[-1]}"
        cul_groups.append((label, items, False))

    b = Builder()
    main = b.new_id()
    rel_pages = pages(religions, size=-(-len(religions) // -(-len(religions) // 10)))  # even split, <=10/page
    rel_ids = [b.new_id() for _ in rel_pages]
    cul_index = b.new_id()
    cul_ids = [[b.new_id() for _ in pages(items)] for _, items, _ in cul_groups]

    has_create = bool(custom_cu or custom_rel)
    create_menu = b.new_id() if has_create else None
    cc_pages = pages(custom_cu)
    cc_ids = [b.new_id() for _ in cc_pages] if custom_cu else []
    cr_pages = pages(custom_rel)
    cr_ids = [b.new_id() for _ in cr_pages] if custom_rel else []
    obs_pages = pages(TRAIT_GOODS, size=7)
    # per custom culture: obsession pages, taboo pages, confirm event
    cc_events = {e["key"]: {"obs": [b.new_id() for _ in obs_pages],
                            "tab": [b.new_id() for _ in obs_pages],
                            "confirm": b.new_id()} for e in custom_cu}
    cr_confirm = {e["key"]: b.new_id() for e in custom_rel}

    exit_opt = lambda eid: b.option(f"{eid}.exit", "Exit", default=True)

    # --- main menu ---------------------------------------------------------
    main_opts = [b.option(f"{main}.religion", "Religion", goto(rel_ids[0])),
                 b.option(f"{main}.culture", "Culture", goto(cul_index))]
    if has_create:
        main_opts.append(b.option(f"{main}.create", "Create", goto(create_menu)))
    main_opts.append(exit_opt(main))
    b.event(main, "Change Nation Focus",
            "Our nation stands at a crossroads. What aspect of our national identity shall we reshape?",
            main_opts, image="unspecific_ruler_speaking_to_people")

    def prev_opt(eid, ids, i):
        return [b.option(f"{eid}.prev", "<< Previous page", goto(ids[i - 1]))] if i > 0 else []

    def nav(eid, ids, i, back_to, include_prev=True):
        opts = []
        if i + 1 < len(ids):
            opts.append(b.option(f"{eid}.next", "Next page >>", goto(ids[i + 1])))
        if include_prev:
            opts += prev_opt(eid, ids, i)
        opts.append(b.option(f"{eid}.back", "Back", goto(back_to), default=True))
        return opts

    rel_label = lambda key: (f"@{TEXTICON_PREFIX}{key}! " if key in icons else "") + f"${key}$"

    # --- religion pages ----------------------------------------------------
    for i, (eid, chunk) in enumerate(zip(rel_ids, rel_pages)):
        opts = []
        for key, custom in chunk:
            trig = f"\t\t\tNOT = {{ country_has_state_religion = rel:{key} }}"
            if custom:
                trig += f"\n\t\t\t{has_created(key)}"
            opts.append(b.option(f"{NS}_rel_{key}", rel_label(key),
                                 f"{switch_religion(key)}\n{PENALTY}", trig))
        opts += nav(eid, rel_ids, i, main)
        b.event(eid, f"Choose a State Religion ({i + 1}/{len(rel_ids)})",
                "Select the faith that will become the official religion of our nation.",
                opts, image="unspecific_signed_contract")

    # --- culture index -----------------------------------------------------
    idx_opts = []
    for (label, items, custom), ids in zip(cul_groups, cul_ids):
        trig = ""
        if custom:  # only show the Custom range once at least one custom culture exists
            trig = "\t\t\tOR = {\n" + "".join(f"\t\t\t\t{has_created(k)}\n" for k, _ in items) + "\t\t\t}"
        text = "Custom cultures" if custom else f"Cultures {label} ({len(items)})"
        idx_opts.append(b.option(f"{cul_index}.g_{slug(label)}", text, goto(ids[0]), trig))
    idx_opts.append(b.option(f"{cul_index}.back", "Back", goto(main), default=True))
    b.event(cul_index, "Choose a Primary Culture",
            "Cultures are listed alphabetically. Pick a range to browse.\n\n"
            "Choosing a culture ADDS it to our primary cultures, or REMOVES it if it already is one. "
            "Our last remaining primary culture cannot be removed.",
            idx_opts, image="unspecific_signed_contract")

    # --- culture pages -----------------------------------------------------
    for (label, items, custom), ids in zip(cul_groups, cul_ids):
        title = "Custom Cultures" if custom else f"Cultures {label}"
        extra = f"\n\t\t\t{has_created('{k}')}" if custom else ""
        for i, (eid, chunk) in enumerate(zip(ids, pages(items))):
            opts = prev_opt(eid, ids, i)  # Previous page sits at the top of culture pages
            for key, _ in chunk:
                gate = extra.replace("{k}", key)
                # Not a primary culture yet -> offer to add it
                opts.append(b.option(
                    f"{NS}_cu_add_{key}", f"Add ${key}$",
                    f"\t\tadd_primary_culture = cu:{key}\n{PENALTY}",
                    f"\t\t\tNOT = {{ country_has_primary_culture = cu:{key} }}{gate}"))
                # Already primary -> offer to remove it (never the last one)
                opts.append(b.option(
                    f"{NS}_cu_remove_{key}", f"Remove ${key}$",
                    f"\t\tremove_primary_culture = cu:{key}\n{PENALTY}",
                    f"\t\t\tcountry_has_primary_culture = cu:{key}\n"
                    f"\t\t\tany_primary_culture = {{ NOT = {{ this = cu:{key} }} }}"))
            opts += nav(eid, ids, i, cul_index, include_prev=False)
            b.event(eid, f"{title} ({i + 1}/{len(ids)})",
                    "Add a culture to our primary cultures, or remove one that already is.",
                    opts, image="unspecific_signed_contract")

    if not has_create:
        return b, main, len(cultures), len(religions), icons

    # --- create menu -------------------------------------------------------
    c_opts = []
    if custom_cu:
        c_opts.append(b.option(f"{create_menu}.culture", "Create Culture", goto(cc_ids[0])))
    if custom_rel:
        c_opts.append(b.option(f"{create_menu}.religion", "Create Religion", goto(cr_ids[0])))
    c_opts.append(b.option(f"{create_menu}.back", "Back", goto(main), default=True))
    b.event(create_menu, "Create",
            "Forge a new identity for our nation. Our nation will switch to whatever we create.",
            c_opts, image="unspecific_ruler_speaking_to_people")

    # Picks are stored as country variables until the creation is confirmed.
    reset_picks = "\n".join(
        [f"\t\tif = {{ limit = {{ has_variable = cnf_{kind}_{g} }} remove_variable = cnf_{kind}_{g} }}"
         for kind in ("obs", "tab") for g in TRAIT_GOODS]
        + ["\t\tset_variable = { name = cnf_obs_count value = 0 }",
           "\t\tset_variable = { name = cnf_tab_count value = 0 }"])

    # --- create culture: list ----------------------------------------------
    for i, (eid, chunk) in enumerate(zip(cc_ids, cc_pages)):
        opts = prev_opt(eid, cc_ids, i)
        for e in chunk:
            k, ev = e["key"], cc_events[e["key"]]
            opts.append(b.option(f"{eid}.new_{k}", f"${k}$ (from ${e['base']}$)",
                                 f"{reset_picks}\n{goto(ev['obs'][0])}",
                                 f"\t\t\tNOT = {{ {has_created(k)} }}"))
            opts.append(b.option(f"{eid}.old_{k}", f"${k}$ (already created)",
                                 goto(ev["confirm"]),
                                 f"\t\t\t{has_created(k)}\n"
                                 f"\t\t\tNOT = {{ country_has_primary_culture = cu:{k} }}"))
        opts += nav(eid, cc_ids, i, create_menu, include_prev=False)
        b.event(eid, f"Create Culture ({i + 1}/{len(cc_ids)})",
                "Choose which of our planned cultures to create. "
                "Cultures that already exist can be adopted directly.",
                opts, image="unspecific_signed_contract")

    # --- create culture: obsessions, taboos, confirm ------------------------
    def pick_pages(e, kind, ids, back_to, next_to, next_text):
        other = "tab" if kind == "obs" else "obs"
        noun = "obsession" if kind == "obs" else "taboo"
        for i, (eid, chunk) in enumerate(zip(ids, obs_pages)):
            opts = prev_opt(eid, ids, i)
            for g in chunk:
                opts.append(b.option(
                    f"{eid}.add_{g}", f"Add {noun}: @{g}! ${g}$",
                    f"\t\tset_variable = cnf_{kind}_{g}\n"
                    f"\t\tchange_variable = {{ name = cnf_{kind}_count add = 1 }}\n{goto(eid)}",
                    f"\t\t\tNOT = {{ has_variable = cnf_{kind}_{g} }}\n"
                    f"\t\t\tNOT = {{ has_variable = cnf_{other}_{g} }}\n"
                    f"\t\t\tvar:cnf_{kind}_count < {MAX_PICKS}"))
                opts.append(b.option(
                    f"{eid}.remove_{g}", f"Remove {noun}: @{g}! ${g}$",
                    f"\t\tremove_variable = cnf_{kind}_{g}\n"
                    f"\t\tchange_variable = {{ name = cnf_{kind}_count add = -1 }}\n{goto(eid)}",
                    f"\t\t\thas_variable = cnf_{kind}_{g}"))
            if i + 1 < len(ids):
                opts.append(b.option(f"{eid}.next", "Next page >>", goto(ids[i + 1])))
            opts.append(b.option(f"{eid}.continue", next_text, goto(next_to)))
            opts.append(b.option(f"{eid}.back", "Back", goto(back_to), default=True))
            b.event(eid, f"${e['key']}$: {noun.title()}s ({i + 1}/{len(ids)})",
                    f"Choose up to {MAX_PICKS} goods our new culture will treat as {noun}s. "
                    f"A good can't be both an obsession and a taboo. Choosing none is fine.",
                    opts, image="unspecific_signed_contract")

    for e in custom_cu:
        k, ev = e["key"], cc_events[e["key"]]
        pick_pages(e, "obs", ev["obs"], cc_ids[0], ev["tab"][0], "Continue to taboos >>")
        pick_pages(e, "tab", ev["tab"], ev["obs"][0], ev["confirm"], "Continue >>")
        apply_traits = "\n".join(
            f"\t\t\tif = {{ limit = {{ ROOT = {{ has_variable = cnf_{kind}_{g} }} }} "
            f"add_cultural_{'obsession' if kind == 'obs' else 'taboo'} = {g} }}"
            for kind in ("obs", "tab") for g in TRAIT_GOODS)
        cid = ev["confirm"]
        b.event(cid, f"Create ${k}$",
                f"Our nation will adopt the ${k}$ culture as its only primary culture. "
                f"It shares its heritage and language with the ${e['base']}$ culture.\n\n"
                f"10% of the population of our capital will adopt the new culture.",
                [b.option(f"{cid}.create", f"Create ${k}$",
                          f"{mark_created(k)}\n\t\tcu:{k} = {{\n{apply_traits}\n\t\t}}\n"
                          f"{switch_culture(k)}\n{convert_capital_culture(k)}\n{reset_picks}\n{PENALTY}",
                          f"\t\t\tNOT = {{ {has_created(k)} }}"),
                 b.option(f"{cid}.adopt", f"Adopt ${k}$",
                          f"{switch_culture(k)}\n{convert_capital_culture(k)}\n{PENALTY}",
                          f"\t\t\t{has_created(k)}"),
                 b.option(f"{cid}.back_new", "Back", goto(ev["tab"][0]),
                          f"\t\t\tNOT = {{ {has_created(k)} }}", default=True),
                 b.option(f"{cid}.back_old", "Back", goto(cc_ids[0]),
                          f"\t\t\t{has_created(k)}", default=True)],
                image="unspecific_ruler_speaking_to_people")

    # --- create religion: list + confirm -----------------------------------
    for i, (eid, chunk) in enumerate(zip(cr_ids, cr_pages)):
        opts = prev_opt(eid, cr_ids, i)
        for e in chunk:
            k = e["key"]
            opts.append(b.option(f"{eid}.new_{k}", f"{rel_label(k)} (from ${e['base']}$)",
                                 goto(cr_confirm[k]), f"\t\t\tNOT = {{ {has_created(k)} }}"))
            opts.append(b.option(f"{eid}.old_{k}", f"{rel_label(k)} (already created)",
                                 goto(cr_confirm[k]),
                                 f"\t\t\t{has_created(k)}\n"
                                 f"\t\t\tNOT = {{ country_has_state_religion = rel:{k} }}"))
        opts += nav(eid, cr_ids, i, create_menu, include_prev=False)
        b.event(eid, f"Create Religion ({i + 1}/{len(cr_ids)})",
                "Choose which of our planned faiths to create. "
                "Faiths that already exist can be adopted directly.",
                opts, image="unspecific_signed_contract")

    for e in custom_rel:
        k, cid = e["key"], cr_confirm[e["key"]]
        b.event(cid, f"Create ${k}$",
                f"The {rel_label(k)} faith will become the state religion of our nation. "
                f"It belongs to the same family as ${e['base']}$.\n\n"
                f"10% of the population of our capital will convert to the new faith.",
                [b.option(f"{cid}.create", f"Create {rel_label(k)}",
                          f"{mark_created(k)}\n{switch_religion(k)}\n{convert_capital_religion(k)}\n{PENALTY}",
                          f"\t\t\tNOT = {{ {has_created(k)} }}"),
                 b.option(f"{cid}.adopt", f"Adopt {rel_label(k)}",
                          f"{switch_religion(k)}\n{convert_capital_religion(k)}\n{PENALTY}",
                          f"\t\t\t{has_created(k)}"),
                 b.option(f"{cid}.back", "Back", goto(cr_ids[0]), default=True)],
                image="unspecific_ruler_speaking_to_people")

    return b, main, len(cultures), len(religions), icons


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(BOM + text, encoding="utf-8", newline="\n")


def loc_escape(s: str):
    return s.replace('"', '\\"').replace("\n", "\\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", type=Path, default=DEFAULT_GAME)
    args = ap.parse_args()
    if not (args.game / "game").exists():
        raise SystemExit(f"Victoria 3 not found at {args.game}. Use --game \"<path to Victoria 3>\".")

    settings_path = args.game / "launcher" / "launcher-settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    version = settings.get("rawVersion", "1.15.2")
    major_minor = ".".join(version.split(".")[:2])

    culture_blocks, religion_blocks = {}, {}
    for f in sorted((args.game / "game" / "common" / "cultures").glob("*.txt")):
        culture_blocks.update(top_level_blocks(f))
    for f in sorted((args.game / "game" / "common" / "religions").glob("*.txt")):
        religion_blocks.update(top_level_blocks(f))
    custom_cu, custom_rel = load_config(CONFIG, culture_blocks, religion_blocks)

    b, main_event, n_cul, n_rel, icons = build(args.game, custom_cu, custom_rel)

    for sub in ("common", "events", "localization", "gui"):
        shutil.rmtree(MOD_DIR / sub, ignore_errors=True)

    # Static modifier (the decaying penalty)
    effects = "".join(f"\t{k} = {v}\n" for k, v in MODIFIER_EFFECTS.items())
    write(MOD_DIR / "common" / "static_modifiers" / "change_nation_focus_modifiers.txt",
          f"{MODIFIER} = {{\n"
          f"\ticon = gfx/interface/icons/timed_modifier_icons/modifier_flag_negative.dds\n"
          f"{effects}}}\n")

    # Text icons so religion names can show their symbol: @cnf_rel_catholic!
    texticons = "".join(f"""texticon = {{
\ticon = {TEXTICON_PREFIX}{k}
\ticonsize = {{
\t\tsize = {{ 25 25 }}
\t\toffset = {{ 0 7 }}
\t\tfontsize = 18
\t\ttexture = "{path}"
\t}}
}}

""" for k, path in icons.items())
    write(MOD_DIR / "gui" / "change_nation_focus_texticons.gui", texticons)

    # Custom cultures / religions from custom_entries.toml (copies of their base, new name + colour,
    # obsessions and taboos removed so the player picks them in game).
    if custom_cu:
        write(MOD_DIR / "common" / "cultures" / "change_nation_focus_custom_cultures.txt",
              "\n".join(custom_definition(e, culture_blocks[e["base"]], ("obsessions", "taboos"))
                        for e in custom_cu))
    if custom_rel:
        write(MOD_DIR / "common" / "religions" / "change_nation_focus_custom_religions.txt",
              "\n".join(custom_definition(e, religion_blocks[e["base"]], ("taboos",))
                        for e in custom_rel))

    # The engine expects every culture / religion to have these modifier types and static
    # modifiers (vanilla defines them per culture in common/modifier_type_definitions and
    # common/static_modifiers). Without them error.log reports "Missing ... static modifier".
    mod_types, static_mods = [], []

    def define(modifier_type, base_name):
        mod_types.append(f"{modifier_type}={{\n\tdecimals=1\n\tcolor=good\n\tgame_data={{\n\t\tai_value=0\n\t}}\n}}\n")
        for sign in ("positive", "negative"):
            static_mods.append(
                f"{base_name}_{sign} = {{\n"
                f"\ticon = \"gfx/interface/icons/timed_modifier_icons/modifier_flag_{sign}.dds\"\n"
                f"\t{modifier_type} = 1\n}}\n")

    for e in custom_cu:
        k = e["key"]
        define(f"state_{k}_standard_of_living_add", f"{k}_standard_of_living_modifier")
        define(f"country_{k}_cultural_acceptance_add", f"{k}_cultural_acceptance_modifier")
        define(f"country_fervor_target_{k}_add", f"{k}_fervor_target_modifier")
    for e in custom_rel:
        k = e["key"]
        define(f"state_{k}_standard_of_living_add", f"{k}_standard_of_living_modifier")
    if mod_types:
        write(MOD_DIR / "common" / "modifier_type_definitions" / "change_nation_focus_custom_modifier_types.txt",
              "\n".join(mod_types))
        write(MOD_DIR / "common" / "static_modifiers" / "change_nation_focus_custom_static_modifiers.txt",
              "\n".join(static_mods))

    decision = f"""change_nation_focus_decision = {{
\tis_shown = {{
\t\tis_player = yes
\t}}

\tpossible = {{
\t\tNOT = {{ has_modifier = {MODIFIER} }}
\t}}

\twhen_taken = {{
\t\ttrigger_event = {{ id = {main_event} popup = yes }}
\t}}

\tai_chance = {{
\t\tvalue = 0
\t}}
}}
"""
    write(MOD_DIR / "common" / "decisions" / "change_nation_focus_decisions.txt", decision)
    write(MOD_DIR / "events" / "change_nation_focus_events.txt",
          f"namespace = {NS}\n\n" + "\n".join(b.events))

    loc = {
        "change_nation_focus_decision": "Change Nation Focus",
        "change_nation_focus_decision_desc": "Reshape the identity of our nation by changing its state religion or primary culture.",
        "change_nation_focus_decision_tooltip": "Opens a menu to change our state religion or primary culture. "
                                                f"Any change applies #N {MODIFIER_NAME}#! for {MODIFIER_YEARS} years, "
                                                "during which this decision is locked.",
        MODIFIER: MODIFIER_NAME,
        f"{MODIFIER}_desc": "Our nation has recently changed its religion or culture, "
                            "unsettling the state. These penalties fade over time.",
        **b.loc,
    }
    for e in custom_cu:
        k = e["key"]
        loc[k] = e["name"]
        loc[f"SINGULAR_DEMONYM_{k}"] = loc[f"SINGULAR_DEMONYM_FEMALE_{k}"] = e["name"]
        loc[f"PLURAL_DEMONYM_{k}"] = loc[f"PLURAL_DEMONYM_FEMALE_{k}"] = e["plural"]
    for e in custom_rel:
        loc[e["key"]] = e["name"]
    langs = [p.name for p in (args.game / "game" / "localization").iterdir()
             if p.is_dir() and p.name not in ("jomini", "modifiers")]
    for lang in langs:
        body = f"l_{lang}:\n" + "".join(f' {k}:0 "{loc_escape(v)}"\n' for k, v in loc.items())
        write(MOD_DIR / "localization" / lang / f"change_nation_focus_l_{lang}.yml", body)

    meta = {
        "name": "Change Nation Focus",
        "id": "change_nation_focus",
        "version": "1.0.0",
        "supported_game_version": f"{major_minor}.*",
        "short_description": "Adds a decision to change or create your country's state religion and primary culture.",
        "tags": ["Gameplay", "Utilities"],
        "relationships": [],
        "game_custom_data": {"multiplayer_synchronized": True},
    }
    meta_path = MOD_DIR / ".metadata" / "metadata.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    print(f"Game {version}: {n_cul} cultures, {n_rel} religions, "
          f"{len(custom_cu)} custom cultures, {len(custom_rel)} custom religions, "
          f"{len(b.events)} events -> {MOD_DIR}")


if __name__ == "__main__":
    main()
