# Change Nation Focus (Victoria 3 mod, game 1.15.2)

Adds a **Change Nation Focus** decision. Taking it opens a menu:

- **Religion** – lists every religion (up to 10 per page); picking one sets it as your state religion.
- **Culture** – an alphabetical index (A, B, C–D, …), then pages of cultures. Each culture shows **Add X** if it isn't a primary culture yet, or **Remove X** if it is (your last primary culture can't be removed).
- **Create** – create one of the cultures or religions you planned in `custom_entries.toml`:
  - **Create Culture** – pick a planned culture → pick up to 2 obsessions → pick up to 2 taboos → **Create**. Your country switches to it as its only primary culture.
  - **Create Religion** – pick a planned religion → **Create**. It becomes your state religion.
  - 10% of your capital's population converts to the new culture or religion (`CAPITAL_CONVERT` in `tools/generate.py`). Once created, the culture or religion appears in the normal Religion / Culture menus for every country. Other countries can also adopt it from the Create list.
- **Exit** – closes the menu.

Religions are shown with their icon and ordered by religious family (Christian, Islamic, ...). Submenus have a single **Back** button.

Any change applies **Recently Modified National Identity** for 10 years, and its penalties shrink over that time:
-50% Bureaucracy, -25% Authority, -33% Influence, -20 Legitimacy, +50% State Penalties from Turmoil, +5% Mortality per Turmoil.
The decision is locked while it is active. The values are in `MODIFIER_EFFECTS` in `tools/generate.py`.

The decision appears only for human players, and the AI never takes it.

## Install

Copy (or link) the `ChangeNationFocus` folder into
`Documents\Paradox Interactive\Victoria 3\mod\`, then enable it in a playset in the launcher.

```powershell
New-Item -ItemType Junction -Path "$env:USERPROFILE\Documents\Paradox Interactive\Victoria 3\mod\ChangeNationFocus" -Target "$PWD\ChangeNationFocus"
```

## Planning custom cultures and religions

Victoria 3 can't create cultures or religions while the game is running, so you plan them before playing. The tools need **Python 3.11 or later** (standard library only, nothing to install).

1. Run the wizard. It asks for each value, checks it against the game, and writes [`custom_entries.toml`](custom_entries.toml) for you:
   ```powershell
   python tools/wizard.py
   ```
   You can add, edit or remove entries. The base culture or religion can be typed by name ("Romanian") or key (`romanian`); a partial name gives a list to pick from, and `?` lists all of them. Colours can be `120 60 180` or `#7838B4`.
2. Let the wizard rebuild the mod when it asks. If you edited the file by hand instead, run `python tools/generate.py`.
3. Start or load a game. Your entries stay hidden until someone creates them.

Don't rename or remove entries that a save already uses.

## Regenerating after a game patch

The culture and religion lists come from the installed game files. After an update, run:

```powershell
python tools/generate.py
```

Use `--game "<path to Victoria 3>"` if the game is not in the default Steam folder.

## Running the tests

```powershell
python -m unittest discover -s tests
```
