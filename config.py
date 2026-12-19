"""All screen coordinates and timings. Coordinates are for 1920x1080 and are scaled
automatically if the game runs at another resolution."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
CHECKLIST_XLSX = Path(r"C:\Users\user\Downloads\R6 Siege weapon testing checklist.xlsx")

REF_W, REF_H = 1920, 1080
GAME_EXE = "RainbowSix.exe"          # process name of the game window
ABORT_KEY_VK = 0x79                  # F10 = emergency stop, checked constantly
FOV_VERTICAL_DEG = 85.0              # in-game vertical FOV setting (used only for the degrees columns)

# ---- operator select screen -------------------------------------------------
GRID_X0, GRID_DX, GRID_COLS = 90, 106, 7
GRID_Y0, GRID_DY, GRID_ROWS = 348, 96, 7      # 7th row is always empty, skipped by pixel check
TAB_ATTACK = (160, 252)
TAB_DEFEND = (420, 252)
TAB_OPERATORS = (124, 163)
TAB_LOADOUT = (311, 163)
OP_NAME_BOX = (985, 235, 1500, 300)           # big operator name on the right

# ---- loadout screen ---------------------------------------------------------
BTN_RESPAWN = (275, 280)
PRIM_LEFT, PRIM_RIGHT = (74, 430), (477, 430)
SEC_LEFT, SEC_RIGHT = (83, 604), (468, 604)
PRIM_NAME_BOX = (60, 462, 490, 492)           # weapon name under the primary picture
SEC_NAME_BOX = (50, 620, 500, 648)            # weapon name under the secondary picture
HUD_AMMO_PRIMARY = [(1700, 942, 1790, 990), (1705, 945, 1775, 988), (1690, 935, 1800, 998), (1700, 930, 1780, 1000)]
HUD_AMMO_SECONDARY = [(1700, 994, 1790, 1032), (1705, 997, 1775, 1030), (1690, 990, 1800, 1050), (1700, 998, 1780, 1048)]
DEFAULT_MAG = 31                              # used only if the ammo counter cannot be read

# ---- pixel probes used to tell which screen we are on (x, y, (r,g,b)) -------
RED = (255, 64, 46)
PROBE_OPERATORS = (150, 191)                  # red underline under OPERATORS
PROBE_LOADOUT = (350, 191)                    # red underline under LOADOUT
PROBE_RESPAWN = (400, 280)                    # red RESPAWN button

# ---- in-world ---------------------------------------------------------------
# A binding is ("key", "<name>") or ("mouse", <button number>). Mouse button 4 = side "back", 5 = side "forward".
SLOT_BINDING = {"primary": ("mouse", 5), "secondary": ("mouse", 4)}    # confirmed by user
KEY_OPEN_MENU = "7"                           # opens operator select from the range (confirmed by user)
PRE_BURST_STEPS = []                          # e.g. [("key", "w", 0.4), ("mouse_rel", 0, 120)] to face a wall after respawn

# ---- recoil capture ---------------------------------------------------------
ADS = True                                    # hold the aim button for the whole burst
T_ADS_SETTLE = 0.8                            # let the zoom-in animation finish before the still baseline starts
MIN_BASELINE_FRAMES = 15                      # never pull the trigger until at least this many frames are being recorded
T_OPERATOR_SWAP_WAIT = 10.0                   # pause after every operator swap, before any shot
T_BETWEEN_WEAPONS = 3.0                       # settle time when only the gun changes
MAX_ATTEMPTS = 3                              # a burst that records nothing is repeated (new respawn = full magazine)
BAND_Y0, BAND_Y1 = 96, 288                    # screen rows scanned for texture (above the gun model, below the top HUD)
TILE_W = 256
N_TILES = 3
BASELINE_S = 0.40                             # still footage before the first shot
TAIL_S = 0.90                                 # footage kept after releasing the trigger
MAX_BURST_S = 14.0
MIN_UNIQUE_FPS = 90                           # warn if the capture is slower than this

# ---- timings (seconds) ------------------------------------------------------
T_CLICK_SETTLE = 0.12
T_MENU = 0.45
T_RESPAWN_WAIT = 9.0
T_AFTER_SPAWN = 1.3
T_EQUIP = 1.3
