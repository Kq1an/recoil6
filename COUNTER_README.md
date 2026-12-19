# R6 Counter

Counters Rainbow Six Siege recoil for the 114 weapons you measured. Pick the operator, the weapon and its attachments,
turn it on, and it moves your mouse the opposite way of the recoil, shot by shot, while you shoot.

**Use it in the Shooting Range or private matches.** Anything that moves your mouse for you can get an account
banned by BattlEye in online matches.

## Use it
1. Open `R6 Counter.exe` (one file, nothing to install).
2. First start only: the **sensitivity** window. Everything (sensitivity, ADS %, resolution) is read from Siege's own
   `GameSettings.ini`; you only type your **mouse DPI** and press SAVE. It shows your cm / 360 for hip-fire and aiming so
   you can check it matches the game.
3. Pick an operator (the icons are the same as in the game; **F** switches attackers / defenders), then the primary and
   secondary weapon (only that operator's guns are shown), then the attachments (barrel and grip).
4. Press **F8** in the game (or the red button). It only acts while Siege is the window in front and the aim button is
   held (turn that off in READY if you use toggle-aim or want hip fire).

Keys: **F8** on/off, **F10** emergency stop, **Mouse 5 / key 1** = primary, **Mouse 4 / key 2** = secondary (it follows your
weapon switching by itself).  Tuning the gun in your hand (saved per gun): **F6 / F7** = less / more pull-down,
**F3 / F4** = pull more left / more right.  The tuning keys only count while Siege is the window in front, so
pressing them in another game changes nothing.  The READY screen has the same as sliders with - / + buttons, a
RIGHT NOW card (is Siege in front, are you aiming, what the last spray did or why it did nothing) and the key list.
Click a weapon card (or press up / down) to pick the gun in hand.  The window opens where you last closed it.
**Shift+F6 / Shift+F7** = less / more pull-down for the END of the spray only (from about shot 10), for guns that
start well but climb or sink later.  HOW TO TUNE (READY screen) shows what to press for what you see on the wall.
SIGHT (LOADOUT screen): pick Magnified 2.5x / Telescopic 3.5x when you use a scope - Siege turns the camera that
many times less per mouse move when zoomed, so the counter moves the mouse that many times further (per-zoom ADS
values from Siege's Advanced ADS are used when you have them on).  SETTINGS (top right) = sensitivity + options,
including an optional in-game popup (top of the screen, Siege borderless) that shows what each key just did.

## What the numbers are
* The recoil comes from `output/Recoil_Data_Sheet.md` (every row of every weapon is read and checked against the summary
  by `build_data.py`).  Semi-auto guns end their recording with the aim snapping back; that last row is dropped.
* Weapons the sheet marks unreliable (pumps, F2, ...) are **off by default**; the LOADOUT screen has a switch to use them anyway.
* Attachments change the counter using the numbers Ubisoft published (see `data/research/attachment_effects.json`):
  vertical grip and flash hider reduce up/down recoil, compensator reduces sideways recoil, muzzle brake halves the first
  shot only. Everything is compared against the attachment the weapon had when it was measured.
* Sensitivity: hip-fire = slider x 0.00573 degrees per mouse count (at the default multiplier 0.02); aiming = your ADS
  value as a percentage of that. Ubisoft never published the aiming formula, so if the counter is a bit too strong or
  weak while aiming, adjust STRENGTH. Changed your Siege sensitivity? Open SENSITIVITY and press RELOAD FROM SIEGE.

## How the up/down counter is made (2026-12-17)
* In-game tests showed: sideways recoil is random every spray, so the sideways counter is 0% by default.
* The recordings stop climbing once the view hits Siege's look-up limit (~25-30 deg up), but with the counter on the
  gun keeps climbing for the whole magazine.
* `tools/learn.py` sprays a gun 3x with the counter on and corrects it shot by shot (data/learned/). 16 guns are
  learned this way and stay within ~1-4 deg over a full magazine.
* Every other full-auto gun: the recording up to the limit, then its early climb rate to the end of the magazine,
  x a sideways correction (`build_app_data.predict_counter`, checked with `tools/fit_model.py`: predicts the 16
  learned guns within ~1-6 deg). Semi-autos and shotguns use their recording as measured.
* Sideways: with the counter holding the view level, each gun drifts sideways by about the same amount every spray
  (14 of 19 measured guns drift right). Learned guns default to the opposite pull; others use a fit from their
  recording (leave-one-out: ~3.8 deg left at the end of a magazine vs ~5.7 deg with no pull).  F3/F4 override it.
* To learn the rest in game later: close R6 Counter, stand in the Shooting Range, `python tools/learn.py --redo-bad`
  (long-magazine guns: add `--max-shots 40 --sprays 4`).

## Rebuild
```
python build_data.py          # sheet -> data/recoil.json
python build_app_data.py      # + loadouts + attachments -> data/app_data.json
powershell -ExecutionPolicy Bypass -File build_exe.ps1     # -> dist\R6 Counter.exe
python tools/shots.py out_dir Hibana attack                # pictures of every screen, nothing shown
python tests/test_counter_model.py ; python tests/test_counter_ui.py ; python tests/test_engine_sim.py ; python tools/audit_traces.py ; python tools/fit_model.py
```
