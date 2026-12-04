# aimbot_gunbound (GitzWC / GunBound WC Simple Manual Overlay)

Overlay lintasan 1:1 sederhana untuk **GunBound WC / GitzWC** (mode manual — lock target dengan `Alt`, lalu tembak sendiri sesuai penanda power bar hijau).

## Instalasi
1. Install Python 3 (Windows).
2. Install dependensi:
   ```bash
   pip install -r requirements.txt
   ```
3. Jalankan `run_overlay.bat` (**Run as Administrator**) saat game GunBound / GitzWC berjalan dalam mode **Windowed**.
4. Pilih proses game (`gitzgame.gme` / `gunbound.exe`) di jendela Process Manager lalu klik **Attach / Re-Attach**.

## Hotkey
| Tombol | Fungsi |
| :--- | :--- |
| **`Alt` (tap)** | Lock musuh di bawah kursor mouse (mengikuti posisi tank) |
| **`Alt + X`** | Lock titik tetap di peta di bawah kursor |
| **`Alt + V`** | Lepas lock |
| **`Alt + H`** | Sembunyikan / tampilkan overlay |
| **`Alt + A`** | Tampilkan garis Shot1 + Shot2 + SS sekaligus |
| **`Alt + T`** | Refresh terrain sekarang |
| **`Alt + P`** | Set planned power = power tembakan terakhir |
| **`Alt + Q`** | Keluar |
