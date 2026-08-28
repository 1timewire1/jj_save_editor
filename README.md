# Jetpack Joyride Save Editor

A small Tkinter GUI for reading and writing `game_save.bin` / `google_play_snapshot.bin` —
the encrypted save files used both by the stock Android app and this homebrew Switch port.

## Background

Both save files are AES-128-CBC (no padding, zero-padded to a 16-byte boundary),
encrypted with a static, hardcoded key and IV. The scheme was reverse engineered from
the Android app's `com.halfbrick.mortar.HBSupport.Encrypt`/`Decrypt` (by hooking the
real app with Frida and reading the key/IV straight out of memory), and the same
key/IV were confirmed to work identically against the Switch port's save files.
Decrypted, the save is a single plain JSON document.

This means the save format is **not** modified by this port — it's the same one the
real game uses — so anything this tool does works the same way a legitimate save from
another device would.

## Requirements

- Python 3 with Tkinter (bundled with most Python installs)
- The `cryptography` package:

  ```bash
  pip install cryptography
  ```

## Running

```bash
python jj_save_editor.py
```

The path bar defaults to this repo's `sdmc/` mirror:

- `game_save.bin` → `sdmc/switch/jetpackjoyride_nx/switch/jetpackjoyride_nx/save/game_save.bin`
- `google_play_snapshot.bin` → `sdmc/switch/jetpackjoyride_nx/save/google_play_snapshot.bin`
- `assets.zip` (item/catalog data) → `sdmc/switch/jetpackjoyride_nx/assets/assets.zip`

Use the **Browse...** buttons to point at different files — e.g. the files copied off
a real SD card — if you're not running against the `sdmc` mirror.

Click **Load** to decrypt and parse whichever of the two save paths exists (if both
exist, the first one found is used as the source of truth). Click **Save** to
re-encrypt and write the result to **both** paths at once, so they stay in sync. Every
save creates a timestamped `.bak` copy of whatever was previously at that path, so
nothing is destroyed outright — but back up your real save file somewhere safe before
experimenting regardless, especially before an "unlock everything"-style bulk edit.

## Tabs

### Items / Unlocks

Everything tracked in the save's `inventory` map — vehicles, vehicle skins, heads,
bodies, gadgets, bundles. Each entry is either owned (a number, usually `1`) or locked
(`null`).

- Search box filters by substring.
- Double-click a row to toggle owned/locked.
- **Grant Selected** / **Revoke Selected** act on the current multi-selection.
- **Unlock ALL Items** / **Revoke ALL Items** act on everything currently listed.
- **Add Missing Items From Catalog** reads `Configs/purchasables/list_1.json` (and each
  item's own config) out of `assets.zip` and adds any item ID the save hasn't seen yet
  as a new locked entry — this is how you reach items that never synced into the save
  in the first place (a real gap seen with some real-money/crossover items). Newly
  added items also get a **Category** hint (cosmetic/vehicle item, currency pack,
  discount variant, one-time offer bundle, consumable, etc.) so you're not granting
  internal test IDs or price-reference dummies by accident — nothing is filtered out
  automatically, the tag is just there to inform you.

### Pickups

The six in-run pickup types (Boost, Coin Special, Shield, Slow-Mo, Revive, Final
Blast), each with a `currentLevel` and `isDiscovered` flag. Double-click a row to edit
both as raw JSON. **Add Missing From Catalog** reads the pickup manager's own list
(`Configs/pickups/manager_1.json`) and adds any pickup type not yet present in the
save.

### Stats (advanced)

A full tree view of everything under `user_data` — coins, best distance, rank,
mission progress, achievements, timed unlocks, profile info, all of it. Double-click
any leaf value to edit it (enter valid JSON: `5660`, `"some text"`, `true`, etc.).

At the top, **"Add fields the save doesn't have yet"** works the same way as the
Items tab's catalog merge, for the handful of sections that have their own master ID
list in `assets.zip`:

| Section | Catalog source |
|---|---|
| Achievements | `Configs/achievements_lists/all_1.json` |
| Currencies (bank) | `Configs/currencies_lists/all_1.json` |
| Daily statistics | `Configs/statistics/default_1.json` |

Pick a section, **Refresh Missing List** to see what's absent, then **Add Selected**
(select one or several) or **Add ALL Missing (this section)**.

## What isn't covered, and why

A few `user_data` sections don't have a "missing fields" picker, on purpose:

- **`missions` / `dynamic_missions_data`** — there is a master mission ID list
  (`Configs/missions_lists/all_1.json`, 435 entries), but the save keys active/completed
  missions by a *hash computed from the mission's parameters*, not the reference ID
  itself, and each entry carries a full progress/description sub-structure. Safely
  adding a "missing" mission would mean replicating the game's hashing and guessing a
  plausible progress shape — not something to do blindly.
- **`timed_unlocks`** — entries here are time-bound, tied to whatever limited-time
  offers were live server-side when the save last synced (`{"shutdown": <timestamp>}`).
  There's no fixed master list to diff against; it's inherently a moving target.
- **`reward_tier_progress`, `equips`, `events`, `sam_reward_data`, `user_info`,
  `onboarding`, `user_progress`, `support`** — these are live state/settings, not
  catalogs of possible values, so "missing" doesn't really apply. They're still fully
  browsable and editable in the Stats tree.

All of the above remain editable by hand in the Stats tab — they just don't get an
automated "what's missing" helper.
