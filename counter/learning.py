"""Spray-by-spray gain learner.

After a spray ends we know:
  - how many shots of the recorded pattern fired (from LMB hold duration)
  - what the user's current per-gun gain was
  - ideally, what residual drift the view had at spray end (closed-loop provides this)

We nudge the gun's weapon_gain by `learn_rate` * (observed error / expected pitch), clamping so one bad spray can't
spike the setting.  The history is kept as the last few drift samples so the UI can show convergence.

Without closed-loop giving us drift, learning is a no-op (we have no signal).  Closed-loop must be the source of truth.
"""
from __future__ import annotations


MAX_STEP = 0.08                                                 # per-spray change to gain, capped
HISTORY_MAX = 20


def note_spray(settings, weapon, residual_pitch_counts, expected_pitch_counts, learn_rate_pct):
    """Nudge settings['weapon_gain'][weapon] toward zero residual.

    residual_pitch_counts = mouse counts the view was HIGH of target at spray end (positive = still rising).
    expected_pitch_counts = sum of the (already-scaled-by-current-gain) pitch counts of the shots that fired.
    Returns (old_gain, new_gain, step).
    """
    if learn_rate_pct <= 0 or not weapon:
        return (None, None, 0.0)
    if not expected_pitch_counts:
        return (None, None, 0.0)
    gain_map = settings.setdefault("weapon_gain", {})
    old = float(gain_map.get(weapon, 1.0))
    # error ratio: residual / expected.  If we were 10 counts high on an 1000-count expected pull-down the gain
    # should go up ~1%.  learn_rate scales how aggressively.
    err = residual_pitch_counts / expected_pitch_counts
    step = max(-MAX_STEP, min(MAX_STEP, err * (learn_rate_pct / 100.0)))
    new = max(0.3, min(5.0, old + step))                       # keep in the model's sane range
    if abs(new - old) < 1e-4:
        return (old, old, 0.0)
    gain_map[weapon] = round(new, 3)
    hist = settings.setdefault("learned_history", {}).setdefault(weapon, [])
    hist.append({"residual": residual_pitch_counts, "expected": expected_pitch_counts,
                 "old": old, "new": new, "step": step})
    if len(hist) > HISTORY_MAX:
        del hist[:len(hist) - HISTORY_MAX]
    return (old, new, step)
