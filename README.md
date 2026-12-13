# aimbot_gunbound

A lightweight, **manual-only 1:1 trajectory overlay** for **GunBound WC V440 / GitzWC** (32-bit classic client).

Designed for players who want pure conventional aim assistance: lock an enemy (or map point) with `Alt`, read the exact trajectory curve and green power-bar marker, and shoot manually yourself. No auto-fire, no bot automation, and no terrain-clipping shortcuts.

---

## Features

- **Real-Time Trajectory Overlay** — Transparent click-through overlay synced directly to the game window and camera scroll, supporting both **Windowed** and **Fullscreen** modes.
- **Instant Target Lock (`Alt`)** — Tap `Alt` near any enemy tank to lock onto them dynamically (tracks movement automatically), or press `Alt + X` to lock a fixed point on the map.
- **Exact Green Power-Bar Marker** — Solves the required power for your current aiming angle and highlights the exact charge point on the in-game power bar.
- **All-Shot Preview (`Alt + A`)** — Toggle simultaneous trajectory previews for **Shot 1**, **Shot 2**, and **SS** so you can compare arcs at a glance.
- **Last-Power Marker (`Alt + P`)** — Quickly set your planned power indicator to match your previous shot's power.
- **Live Terrain & Weather Awareness** — Reads the live destructible terrain bitmap (with manual refresh via `Alt + T`), current wind speed/angle, and active weather effects (such as tornadoes and mirrors).
- **Persistent Process Manager** — Clean Tkinter process picker (`gb_procpick.py`) that stays open for quick **Attach / Re-Attach** whenever you restart the game client.
- **Pure Manual Mode** — Strictly visual aim assistance only. All bot, auto-fire, auto-room, and wall-clip features are stripped out.

---

## 1:1 Engine Accuracy

Unlike generic pixel-estimation or parabolic approximation calculators, the physics solver in this project is a **1:1 port of the GunBound WC projectile engine**:

- **24.8 Fixed-Point Tick Simulation** — Integrates projectile motion in exact 24.8 fixed-point coordinates at the client's 50 ms logic tick rate.
- **Client-Identical Lookup Tables** — Uses the exact `float32[360]` sine table and `int16[256][256]` arctangent table (`gb_tables.py`), matching the client's trigonometric rounding down to the last bit.
- **x86 / x87 Math Semantics** — Reproduces x86 integer division (`idiv`, truncate toward zero) and x87 FPU `_ftol` rounding to prevent cumulative drift over high-angle or full-screen shots.
- **Exact Muzzle & Multi-Projectile Physics** — Models per-mobile muzzle offsets, bullet spawn delays, angle/power deltas, gravity, and wind factors across all mobiles—including specialized behaviors such as:
  - **Boomer** wind lift, hook, and backshot turns
  - **Turtle** SS split timing (Time Bomb / Sky Bomb)
  - **Nak** Shot 2 underground trajectory
  - **Grub** bouncing/rolling plasma and SS behavior
  - **Trico, Bigfoot, Lightning, Aduka, Kalsiddon, J.D, Mage, Armor, Ice, Raon, A.Sate, Knight, Dragon**
- **Pixel-Accurate Terrain Collision** — Simulates against the live in-memory terrain map using the same 8-pixel raster step and collision refinement pass used by the game, so craters and thin terrain edges are accounted for accurately.

---

## Requirements

- Windows (32-bit / 64-bit)
- Python 3.10+
- GunBound WC / GitzWC running in **Windowed** or **Fullscreen** mode

---

## Installation & Usage

1. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Launch GunBound WC / GitzWC (**Windowed** or **Fullscreen** mode).
3. Run `run_overlay.bat` (**Run as Administrator** so memory reading works reliably).
4. In the **Process Manager** window, select the game process (`gitzgame.gme` / `gunbound.exe`) and click **Attach / Re-Attach**.
5. In-game, hover your mouse over an enemy and tap **`Alt`** to lock onto them, aim your angle, and release spacebar at the green power-bar marker.

---

## Hotkeys

| Hotkey | Action |
| :--- | :--- |
| **`Alt` (tap)** | Lock onto the enemy nearest to the mouse cursor (follows tank movement) |
| **`Alt + X`** | Lock onto a fixed map coordinate under the mouse cursor |
| **`Alt + V`** | Clear current target lock |
| **`Alt + H`** | Show / hide the overlay |
| **`Alt + A`** | Toggle multi-shot preview (Shot 1 + Shot 2 + SS) |
| **`Alt + T`** | Force-refresh the terrain map |
| **`Alt + P`** | Set planned power marker to your last fired shot power |
| **`Alt + Q`** | Quit the overlay |

---

## Project Structure

- `gb_overlay.py` — Main transparent overlay UI, hotkey listener, and power-bar renderer
- `gb_procpick.py` — Persistent Process Manager GUI for attaching/re-attaching to the game
- `gb_mem.py` — Live game state reader (players, angles, wind, terrain bitmap, weather, camera)
- `gb_sim.py` — 1:1 fixed-point projectile physics simulator
- `gb_solver.py` — Power & trajectory solver for locked targets
- `gb_tables.py` — Client-exact trigonometric and mobile physics tables
- `run_overlay.bat` — Windows launcher script

---

## Private Full Edition (AI-Assisted Suite) — Teaser

> **Note:** This public repository only contains the lightweight **manual-only** trajectory overlay. The **Full AI-Assisted Edition** described below is a **private build** and its source code is not published here.

For those curious about what the full private suite can do beyond manual aiming, it extends the same 1:1 physics engine into a complete autonomous system:

### 1. Autonomous "CPU Hard" Tactical Engine
- **1:1 Damage & Hitbox Evaluation** — Simulates exact explosion radii, critical hitboxes, multi-hit spread, and terrain destruction to pick the highest-value shot (**Shot 1 / Shot 2 / SS / Dual / Dual+ / Items**).
- **Zero-Waste Pre-Turn Pre-Aiming** — Pre-selects the optimal shot type and aiming angle *before* your turn starts to save turn delay.
- **Terrain-Aware Virtual Walk & Uphill Clearing** — Scans every safe walkable stop within the real fuel budget, avoids steep nose-down traps, and climbs uphill slopes to clear blocking craters or unlock high-angle SS shots.
- **Pro Mobile-Specific Strategies**:
  - **Turtle**: Dedicated **Sky Bomb** (6/6 vertical apex drop) and **Time Bomb** (precision split-distance) solvers, critical-center micro-refinement, Turn-1 Rush-SS, and **Post-SS Chess Follow-Up** (automatically choosing between an immediate S2+Dual kill or conserving Dual with a fast Shot 1).
  - **Grub**: Simulates all 4 plasma orbs simultaneously to lock tight 60° convergence arcs, plus automatic terrain dip-detection before allowing a rolling SS.
  - **Aduka**: Thor-damage-aware Shot 2 & SS optimization with automatic Shot 1 suppression.
  - **Boomer / Nak / Trico / Lightning / Kalsiddon / etc.**: Full weather-aware (tornado, mirror, wind shift) tactical execution.
- **Game Mode & Score Intelligence** — Reads live Team Scores and Game Modes (Solo, Score, Tag) to focus low-HP targets in Solo Mode, hunt the weakest enemy at Match Point, and trigger Last-Man-Standing Dual finishers.

### 2. True Background Mode (Zero Input Hijacking)
- Operates completely in the background without moving your physical mouse cursor or stealing keyboard focus, allowing normal PC multitasking while matches run.

### 3. Automated Lobby & Room Manager
- **Room Master (RM) Mode**: Automatically creates rooms, selects the target map/settings, monitors player readiness, and starts matches.
- **Auto-Join Mode**: Scans lobby room cards, joins open matches automatically, readies up, and automatically exits to find a new room if everyone leaves and promotes you to Room Master.

### 4. Live LLM AI Chat Bot & Real-Time Translator
- Integrates with **Gemini** and **OpenRouter** APIs with a **customizable Persona**.
- Reads live in-game chat, translates foreign-language messages (Indonesian, English, Brazilian Portuguese, Spanish, etc.), replies naturally in context, and posts occasional human-like reactions to big enemy hits or misses.

### 5. Unattended Watchdog & Auto-Reconnect
- Monitors client health continuously: if a disconnect or crash occurs, it automatically relaunches the client, logs in, enters the target server, re-attaches the engine, and resumes Background Mode, CPU Hard, and Auto-Room seamlessly.

