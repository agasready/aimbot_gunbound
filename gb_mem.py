# gb_mem.py - read live game state from gunbound.exe (same build as gunbound_dump.exe).
#
# All addresses come from the decompiled client:
#   global game struct  G = *(u32*)0x008701CC
#   secure-value pool   0x008F4A00  (GetSecPool 0x004C66D0, SecRead 0x00403240)
#       value(handle) = keys[handle >> 3] ^ data[handle]      keys = *(pool+0x24), data = *(pool+0x1C)
#   a "SecInt" object = {vtable, handle}; its value is value(*(obj+4))
import struct

import gb_sim
import gb_tables

IMAGE_PROTECTED = (0x00400000, 0x00865000)   # header + code + rdata of gunbound.exe: do not touch

G_PTR = 0x008701CC
POOL = 0x008F4A00
CUR_SCENE_IDX = 0x0087053C     # i32: indeks aktif tabel mode @0x00870140: 3=LOBBY, 9=ROOM, 10=LOAD, 11=PLAY
PTR_PLAY = 0x0087016C          # GXPPlayMode* (untuk flag respawn +0x93)
DINPUT_OBJ = 0x008EABE0        # DirectInput8 keyboard object (ECX untuk FUN_0052bff0 & FUN_0052bdd0)
DINPUT_VTABLE = 0x0055FA70     # PTR_FUN_0055fa70 (verifikasi sebelum menulis sumbu DirectInput)
DINPUT_AXIS_X = 0x28           # i32: -1000=Kiri, +1000=Kanan, 0=Netral (dibaca OCharacter::vf06)
DINPUT_AXIS_Y = 0x2C           # i32: -1000=Atas, +1000=Bawah, 0=Netral (dibaca OCharacter::vf06)
SIN_TABLE = 0x0055F350
ATAN_TABLE = 0x005B59FE - 2 * (127 * 256 + 127)   # FUN_0052B7C0 indexes [y*256+x] with x,y in -127..128
HITBOX_TAB_A = 0x005CFA0C      # FUN_00465EE0
HITBOX_TAB_B = 0x005CFA28
HITBOX_TAB_Y = 0x005CF9F4      # FUN_00466040

# G offsets
G_CUR_CHAR = 0x26E04           # current turn character
G_WIND_POWER = 0x26B48         # SecInt obj (CreateBullet reads handle +0x26B4C)
G_WIND_ANGLE = 0x26B50         # SecInt obj (handle +0x26B54)
G_MAP_W = 0x768AC
G_MAP_H = 0x768B0
G_MAP_MASK = 0x768C8           # u8[w*h], non-zero = solid
G_CAM_X = 0x7689C              # camera used for drawing (OCrash::vf03 0x0046A850)
G_CAM_Y = 0x768A0              #   screen = world - cam + (400, 260)
G_CHARDATA = 0x28F88           # characterdata table: handle of field k of mobile m = G + m*0x298 + 0x28F88 + 8k
G_GAUGE_LAYOUT = 0x77948       # 0 -> gauge x0=389,y=563 ; else x0=241,y=565 (FUN_0046A540)
G_SHOOT_MODE = 0x4C1D0         # 0 = Slice (tahan Space), 2 = Drag (tahan klik kiri & geser mouse)
G_WEATHER = 0x7710C            # weather block passed to the tornado/force/lightning makers
FN_MAKE_TORNADO = 0x0043BE80    # FUN_0043be80(weather, x, width, duration)
G_OBJMGR = 0x77138             # object manager, characters = kind 0x186A1, index 0..7
G_ITEM_SLOTS = 0x1A58C         # 6 SecInt objects (8 bytes apart): player battle item slots (0xFF = 2-slot prefix)
G_DELAY_TABLE = 0x28E74        # 8 SecInt objects (8 bytes apart): cumulative used_time/delay per slot 0..7 (-1 = empty)
G_WEATHER_NOW = 0x28E58        # i32: cuaca aktif saat ini (0=Force, 1=Tornado, 2=Lightning, 3=Wind, 4=Thor)

# chat buffer offsets on G (100 baris paralel, FUN_004faf60 & XPReadyChatDlg__vf14)
G_CHAT_SCROLL = 0x1A6E0        # i32: indeks baris teratas yang tampil
G_CHAT_PREFIX = 0x1A6EC        # char[100][9]: tag/guild prefix
G_CHAT_NAME = 0x1AA70          # char[100][20]: nama pengirim
G_CHAT_TYPE = 0x1B240          # u8[100]: tipe/warna chat (0=normal, 1..17=tim/whisper/sistem)
G_CHAT_TEXT = 0x1B2A4          # char[100][128]: isi pesan chat
G_CHAT_COUNT = 100

# room / ready state offsets on G (verified from gunbound_dump/game/ready.py & gunbound_decomp.c)
G_ROOM_ME = 0x1A638            # i32: local player slot 0..7
G_ROOM_MASTER = 0x1A640        # SecInt: room master slot 0..7
G_ROOM_MAP = 0x240DC           # u8: map index (0=Random, 1=MiramoTown, 2=Nirvana, ...)
G_ROOM_CAP = 0x240EC           # u8: capacity (2=1v1, 4=2v2, 6=3v3, 8=4v4)
G_ROOM_SLOT_MODE = 0x240EE     # u8: slot mode (1=Basic/Attack, 2=Attack Bomb)
G_ROOM_SD_TYPE = 0x240EF       # u8: sudden death mode (0=None, 1=Double Death, 2=Big Bomb, 3=SS Death)
G_ROOM_SD_TURN = 0x240F8       # i32: sudden death turn (40 / 56 / 72)
G_ROOM_MODE = 0x24100          # SecInt: game mode (0=Solo, 1=Score, 2=Tag, 3=Jewel)
G_ROOM_SIDE = 0x24110          # u8/i32: map side (0=A Side, 1=B Side)
G_TEAM_SCORE_A = 0x4EE40       # SecInt: skor/nyawa tersisa Tim A (Score/Jewel mode)
G_TEAM_SCORE_B = 0x4EE48       # SecInt: skor/nyawa tersisa Tim B (Score/Jewel mode)
G_ROOM_ITEM_BITS = 0x24115     # u8[2]: bitmask item diizinkan di room (bit 0x80 >> (k & 7) di byte k >> 3)
G_ROOM_STATUS = 0x24342        # u8[8]: 0=empty, 1=waiting, 3=ready
G_MATCH_OVER = 0x26D68         # SecByte: 1 = pertandingan selesai (laporan GP & Gold tampil)
G_RESULT_WIN = 0x26D78         # u8: winning team (0=A, 1=B)

# lobby room list offsets on G (9 cards per page, FUN_004fc1a0)
G_LOBBY_EXISTS = 0x239DC       # u32[9]: != 0 berarti kartu room ada
G_LOBBY_ROOM_NO = 0x23A00      # i32[9]: nomor room (+1 saat tampil)
G_LOBBY_MAP = 0x23EA4          # u8[9]: map index per kartu room (8 = DummySlope / ZigZagDummy)
G_LOBBY_CUR = 0x23EE6          # u8[9]: jumlah pemain saat ini
G_LOBBY_MAX = 0x23EEF          # u8[9]: kapasitas maksimal room
G_LOBBY_PLAYING = 0x23EF8      # u8[9]: 0 = waiting, != 0 = playing
G_LOBBY_LOCKED = 0x23F01       # u8[9]: != 0 = terkunci password

# character object offsets (SecInt / SecByte objects, verified from gunbound_decomp.c)
C_X, C_Y = 0xA0, 0xA8
C_ALIVE = 0x98                 # byte
C_W, C_H, C_HOFF = 0xB0, 0xB8, 0xC8
C_FACING = 0xF0                # 1 = facing right
C_AIM = 0x198                  # relative aim angle
C_FIRE_ANGLE = 0x1A8           # world fire angle (aim + slope), sent in the shot packet
C_SLOPE = 0x1B8                # S: slope seen from the barrel side
C_TILT = 0x1F8
C_DEFENSE = 0x20C              # SecInt: defense (cd[21])
C_HP_MAX = 0x214               # SecInt: max HP (cd[22])
C_HP = 0x21C                   # SecInt: current HP
C_SHIELD_MAX = 0x22C           # SecInt: max shield (cd[23])
C_SHIELD = 0x234               # SecInt: current shield
C_PS = 0x24C                   # max power = PS * 50
C_POWER = 0x254
C_FUEL_MAX = 0x284             # SecInt: max fuel (cd[26])
C_MY_TURN = 0x29C              # SecByte: 1 = active turn
C_CAN_ACT = 0x2B4              # SecByte: 1 = allowed to walk/aim/fire (0 after firing)
C_USED_ITEM = 0x2BC            # SecByte: 1 = item already used this turn
C_SHOT2 = 0x2C4                # byte: 1 = Shot2 selected (Tab, 0x004D3E31)
C_SS = 0x2CC                   # byte: 1 = SS selected
C_TIMER = 0x2E4                # SecInt: remaining turn timer (0..400 ticks)
C_HBFLAG = 0x33C               # byte used by the hit-box helpers
C_GHOST = 0x4D4                # byte: 1 = not hittable
C_SS_COUNT = 0x564             # SecInt: SS ready when >= 5
C_MUZZLE = [(0x344, 0x34C), (0x354, 0x35C), (0x374, 0x37C)]

# vtable -> mobile id (vf07 = fire handler)
VTABLE_MOBILE = {
    0x574F7C: 0, 0x575CA8: 1, 0x575D88: 2, 0x5763B0: 3, 0x575CE4: 4, 0x575128: 5,
    0x5760EC: 6, 0x575BD0: 7, 0x5754DC: 8, 0x575AAC: 9, 0x5757F4: 10, 0x576344: 11,
    0x575730: 12, 0x5755F8: 13, 0x5758EC: 14, 0x575500: 15, 0x57508C: 16, 0x5756DC: 17,
}
MOBILE_NAMES = ['Armor', 'Mage', 'Nak', 'Trico', 'Bigfoot', 'Boomer', 'Raon', 'Lightning', 'J.D',
                'A.Sate', 'Ice', 'Turtle', 'Grub', 'Dragon', 'Knight', 'Aduka', 'Kalsiddon', 'J.Frog']
# ids 16/17 confirmed in game (OBigFootMarkII = Kalsiddon carrier, OFrogCharacter = J.Frog crawler);
# 13-15 are by bullet class (fireball / knight ion / thor)


def s32(v):
    return v - (1 << 32) if v & 0x80000000 else v


def spawn_tornado_in(pm, rel, x, width=200, duration=10000):
    """FUN_00422b10 (weather packet) -> FUN_0043be80(G + 0x7710C, x, width, duration), stdcall ret 0x10.
    Runs inside the given client process only (the server / other clients do not know about it)."""
    import struct as _st
    g = int.from_bytes(pm.read_bytes(G_PTR + rel, 4), 'little')
    if not g:
        raise RuntimeError('belum di dalam game (G = 0)')
    code = (b'\x68' + _st.pack('<I', duration & 0xFFFFFFFF) +
            b'\x68' + _st.pack('<I', max(1, min(255, int(width)))) +      # width is a byte in the packet
            b'\x68' + _st.pack('<I', int(x) & 0xFFFFFFFF) +
            b'\x68' + _st.pack('<I', (g + G_WEATHER) & 0xFFFFFFFF) +
            b'\xB8' + _st.pack('<I', FN_MAKE_TORNADO + rel) + b'\xFF\xD0' +   # mov eax, fn ; call eax
            b'\x31\xC0\xC2\x04\x00')                                       # xor eax,eax ; ret 4
    mem = pm.allocate(len(code) + 16)
    try:
        pm.write_bytes(mem, code, len(code))
        pm.start_thread(mem)                          # waits until the call returned
    finally:
        try:
            pm.free(mem)
        except Exception:
            pass


MOBILE_VTABLE = {m: v for v, m in VTABLE_MOBILE.items()}
FN_SPRITE_FIND = 0x00403050     # (name) stdcall, EBX = G + 0x4EE6C sprite table
FN_LOAD_STATS = 0x00420A40      # (G, char, mobile) stdcall: characterdata -> char fields
STR_TNORMAL = 0x00573328        # "tnormal" (vf01 state used by the character factory 0x0042E6C0)
C_NAME = 0x389                  # player name (char[13])


def char_name(pm, c):
    raw = pm.read_bytes(c + C_NAME, 13)
    return raw.split(b'\0', 1)[0].decode('latin-1', 'replace')


def morph_mobile_in(pm, rel, c, mob):
    """Turn character c into mobile `mob` in place, doing what the factory 0x0042E6C0 does:
    all character classes are 0x61C bytes and differ only by vtable, the mobile id (sec +0xE4),
    ids +0x18 / +0x94, the 'tank%d' sprite (+0x1C), field +0x4C8 (Dragon 2) and the stats copied by
    FUN_00420a40.  Local to this client only. Returns True when the mobile's sprite was found."""
    import struct as _st
    rd = lambda a: int.from_bytes(pm.read_bytes(a, 4), 'little')
    g = rd(G_PTR + rel)
    if not g or not c:
        raise RuntimeError('belum di dalam game')
    pm.write_bytes(c, _st.pack('<I', MOBILE_VTABLE[mob] + rel), 4)
    h = rd(c + 0xE4)                                  # sec int: mobile id
    keys, data = rd(POOL + rel + 0x24), rd(POOL + rel + 0x1C)
    k = rd(keys + (h >> 3) * 4)
    pm.write_bytes(data + h * 4, _st.pack('<I', (k ^ mob) & 0xFFFFFFFF), 4)
    pm.write_bytes(c + 0x18, _st.pack('<I', mob + 5000), 4)
    pm.write_bytes(c + 0x94, _st.pack('<I', mob + 5100), 4)
    pm.write_bytes(c + 0x4C8, _st.pack('<I', 2 if mob == 13 else 1), 4)
    mem = pm.allocate(256)
    try:
        name = b'tank%d\0' % (mob + 1)
        sname, res = mem + 0x80, mem + 0xC0
        pm.write_bytes(sname, name, len(name))
        pm.write_bytes(res, b'\0' * 4, 4)
        I = lambda v: _st.pack('<I', v & 0xFFFFFFFF)
        code = (b'\x53' +                                            # push ebx
                b'\x68' + I(sname) + b'\xBB' + I(g + 0x4EE6C) +       # push name ; mov ebx, table
                b'\xB8' + I(FN_SPRITE_FIND + rel) + b'\xFF\xD0' +     # call find
                b'\xA3' + I(res) +                                    # mov [res], eax
                b'\x85\xC0\x74\x08' + b'\xB9' + I(c) + b'\x89\x41\x1C' +  # if eax: char+0x1C = eax
                b'\x68' + I(mob) + b'\x68' + I(c) + b'\x68' + I(g) +  # load stats(G, char, mob)
                b'\xB8' + I(FN_LOAD_STATS + rel) + b'\xFF\xD0' +
                b'\xB9' + I(c) + b'\x8B\x01' + b'\x68' + I(STR_TNORMAL + rel) + b'\xFF\x50\x04' +  # vf01("tnormal")
                b'\x5B\x31\xC0\xC2\x04\x00')                        # pop ebx ; ret 4
        pm.write_bytes(mem, code, len(code))
        pm.start_thread(mem)
        return rd(res) != 0
    finally:
        try:
            pm.free(mem)
        except Exception:
            pass
MUZZLE_FIELDS = [(36, 37), (38, 39), (42, 43)]   # characterdata fields copied to C_MUZZLE (FUN_00420a40)
PS_FIELD = 25                   # characterdata field copied to C_PS


class GunboundMemory:
    def __init__(self, pm, module_base=0x400000, log=None):
        self.pm = pm
        self.rel = module_base - 0x400000        # static addresses move with the module (normally 0)
        self.log = log or (lambda m: None)
        self._mask_key = None
        self._mask = None
        # tables are embedded: never read the packed image's code/rdata pages (0x401000-0x865000)
        self.tables = gb_sim.Tables(gb_tables.SIN, gb_tables.ATAN)
        self.hb_a, self.hb_b, self.hb_y = gb_tables.HB_A, gb_tables.HB_B, gb_tables.HB_Y

    # --- raw ------------------------------------------------------------------
    def _check(self, a, n=4):
        lo, hi = IMAGE_PROTECTED[0] + self.rel, IMAGE_PROTECTED[1] + self.rel
        if a < hi and a + n > lo:
            raise RuntimeError('refusing to read protected image page %08X' % a)

    def u32(self, a):
        self._check(a)
        return self.pm.read_uint(a)

    def i32(self, a):
        self._check(a)
        return self.pm.read_int(a)

    def G(self):
        return self.u32(G_PTR + self.rel)

    def sec_handle(self, handle):
        keys = self.u32(POOL + self.rel + 0x24)
        data = self.u32(POOL + self.rel + 0x1C)
        return s32(self.u32(keys + (handle >> 3) * 4) ^ self.u32(data + handle * 4))

    def sec(self, obj):                          # SecInt_Get 0x0042BFD0
        return self.sec_handle(self.u32(obj + 4))

    def set_sec(self, obj, value):
        """Inverse of sec(): data[handle] = key ^ value (same write as morph_mobile_in)."""
        import struct
        h = self.u32(obj + 4)
        keys, data = self.u32(POOL + self.rel + 0x24), self.u32(POOL + self.rel + 0x1C)
        k = self.u32(keys + (h >> 3) * 4)
        self.pm.write_bytes(data + h * 4, struct.pack('<I', (k ^ value) & 0xFFFFFFFF), 4)

    def sec_byte(self, obj):                     # SecByte_Get 0x00522620
        return self.sec(obj) & 0xFF

    # --- game -----------------------------------------------------------------
    def chardata(self, mobile, field):
        g = self.G()
        return self.sec_handle(self.u32(g + mobile * 0x298 + G_CHARDATA + 8 * field))

    def wind(self):
        g = self.G()
        return self.sec(g + G_WIND_POWER), self.sec(g + G_WIND_ANGLE)

    def gauge_origin(self):
        """Power gauge on screen (FUN_0046A540): pixel = x0 + (power << 3) / PS, full = 400 px."""
        if self.i32(self.G() + G_GAUGE_LAYOUT) == 0:
            return 389, 563
        return 241, 565

    def shoot_mode(self):
        """0 = Slice (Space), 2 = Drag (Mouse Left Drag). G + 0x4C1D0."""
        try:
            return self.i32(self.G() + G_SHOOT_MODE)
        except Exception:
            return 0

    def set_shoot_mode(self, mode: int) -> bool:
        """Ubah mode tembak secara live: 0 = Slice (Space), 2 = Drag (Mouse). G + 0x4C1D0."""
        try:
            addr = self.G() + G_SHOOT_MODE
            self._check(addr, 4)
            self.pm.write_int(addr, int(mode))
            return True
        except Exception:
            return False

    def set_dinput_axis(self, axis_x=None, axis_y=None) -> bool:
        """Tulis sumbu DirectInput8 keyboard (0x008EABE0 + 0x28/+0x2C) yang dibaca oleh
        OCharacter::vf06. Tidak menyentuh pointer device (0x008EABE4) agar bebas race-condition."""
        try:
            obj = DINPUT_OBJ + self.rel
            if self.u32(obj) != ((DINPUT_VTABLE + self.rel) & 0xFFFFFFFF):
                return False
            if axis_x is not None:
                a = obj + DINPUT_AXIS_X
                self._check(a, 4)
                self.pm.write_int(a, int(axis_x))
            if axis_y is not None:
                a = obj + DINPUT_AXIS_Y
                self._check(a, 4)
                self.pm.write_int(a, int(axis_y))
            return True
        except Exception:
            return False

    def camera(self):
        g = self.G()
        return self.i32(g + G_CAM_X), self.i32(g + G_CAM_Y)

    def mobile_of(self, c):
        return VTABLE_MOBILE.get(self.u32(c) - self.rel)

    def current_char(self):
        c = self.u32(self.G() + G_CUR_CHAR)
        return c or None

    def characters(self):
        """Walk the object manager (FUN_00526AD0) for kind 0x186A1 (characters)."""
        out = []
        try:
            mgr = self.G() + G_OBJMGR
            node = self.u32(self.u32(mgr + 4) + 0x1C)
            for _ in range(64):
                kind = self.u32(node + 4)
                if kind == 0x186A1:
                    break
                if kind > 0x186A1:
                    return out
                node = self.u32(node + 0x1C)
            else:
                return out
            obj = self.u32(node + 0x10)
            seen = set()
            for _ in range(16):
                key = self.u32(obj + 8)
                if key > 7 or obj in seen:
                    break
                seen.add(obj)
                out.append(obj)
                obj = self.u32(obj + 0x10)
        except Exception:
            pass
        return out

    def objects_of_kind(self, kind, limit=64):
        """FUN_00526940 on the object manager + walk the list until the sentinel (byte +0x15)."""
        out = []
        try:
            mgr = self.G() + G_OBJMGR
            node = self.u32(self.u32(mgr + 4) + 0x1C)
            for _ in range(256):
                k = self.u32(node + 4)
                if k == kind:
                    break
                if k > kind:
                    return out
                node = self.u32(node + 0x1C)
            else:
                return out
            obj = self.u32(node + 0x10)
            for _ in range(limit):
                if self.pm.read_bytes(obj + 0x15, 1)[0] != 0:
                    break
                out.append(obj)
                obj = self.u32(obj + 0x10)
        except Exception:
            pass
        return out

    def spawn_tornado(self, x, width=200, duration=10000):
        """Make the client itself create an OTornado, exactly like the weather packet does."""
        spawn_tornado_in(self.pm, self.rel, x, width, duration)

    def tornados(self):
        """OTornado objects (kind 500): (centre x, width). Bullets react inside (X-W/4, X+W/4)."""
        return [(self.sec(o + 0x38), self.sec(o + 0x40)) for o in self.objects_of_kind(500)]

    def weather_state(self):
        """Baca cuaca & objek bonus damage aktif dari memori game (battle.py:265, 505, thor.py:34):
        - forces:     OForce (kind 501) -> [(x, w), ...] (peluru lewat sini +20%..+100% damage!)
        - lightnings: OLightning (kind 502) -> [(x, w), ...] (peluru lewat sini +petir!)
        - thor_active: G+0x28E58 == 4 (cuaca Thor)
        - thor_dmg:   THOR_DMG[level] (100..200) dari OThorIon (kind 0x186AA, level +0x50)."""
        THOR_DMG = (0, 100, 120, 140, 160, 180, 200)
        wid = -1
        thor_lvl = 1
        forces = []
        lightnings = []
        try:
            g = self.G()
            if g:
                wid = self.i32(g + G_WEATHER_NOW)
        except Exception:
            pass
        try:
            forces = [(self.sec(o + 0x38), self.sec(o + 0x40)) for o in self.objects_of_kind(501)]
        except Exception:
            pass
        try:
            lightnings = [(self.sec(o + 0x38), self.sec(o + 0x40)) for o in self.objects_of_kind(502)]
        except Exception:
            pass
        if wid == 4:
            try:
                thors = self.objects_of_kind(0x186AA)
                if thors:
                    lv = self.i32(thors[0] + 0x50)
                    if 1 <= lv <= 6:
                        thor_lvl = lv
            except Exception:
                pass
        thor_active = (wid == 4)
        return dict(
            weather_id=wid,
            thor_active=thor_active,
            thor_level=thor_lvl,
            thor_dmg=THOR_DMG[thor_lvl] if thor_active else 0,
            forces=forces,
            lightnings=lightnings,
        )

    def read_chat(self, limit: int = 12) -> list:
        """Baca baris chat pemain terbaru dari memori game (FUN_004faf60, G+0x1A6EC..0x1B2A4).
        Return list[dict(idx, prefix, name, ctype, text)] dari terlama ke terbaru."""
        out = []
        try:
            g = self.G()
            if not g:
                return out
            prefixes = self.pm.read_bytes(g + G_CHAT_PREFIX, G_CHAT_COUNT * 9)
            names = self.pm.read_bytes(g + G_CHAT_NAME, G_CHAT_COUNT * 20)
            types = self.pm.read_bytes(g + G_CHAT_TYPE, G_CHAT_COUNT)
            texts = self.pm.read_bytes(g + G_CHAT_TEXT, G_CHAT_COUNT * 128)
            for i in range(G_CHAT_COUNT):
                raw_t = texts[i * 128:(i + 1) * 128].split(b'\x00', 1)[0]
                if not raw_t:
                    continue
                raw_n = names[i * 20:(i + 1) * 20].split(b'\x00', 1)[0]
                raw_p = prefixes[i * 9:(i + 1) * 9].split(b'\x00', 1)[0]
                text = raw_t.decode('latin1', 'replace').strip()
                name = raw_n.decode('latin1', 'replace').strip()
                prefix = raw_p.decode('latin1', 'replace').strip()
                if not text:
                    continue
                out.append(dict(
                    idx=i,
                    prefix=prefix,
                    name=name,
                    ctype=int(types[i]),
                    text=text,
                ))
        except Exception:
            pass
        return out[-limit:] if limit > 0 else out

    def team(self, c):
        """char +0x3A0 (plain int): compared with the bullet's team byte by the proximity fuses."""
        try:
            return self.i32(c + 0x3A0) == 1
        except Exception:
            return False

    def position(self, c):
        return self.sec(c + C_X), self.sec(c + C_Y)

    def hp_shield(self, c):
        """Return (hp, hp_max, shield, shield_max, defense) for character c."""
        try:
            return (
                self.sec(c + C_HP),
                self.sec(c + C_HP_MAX),
                self.sec(c + C_SHIELD),
                self.sec(c + C_SHIELD_MAX),
                self.sec(c + C_DEFENSE),
            )
        except Exception:
            return (1000, 1000, 0, 0, 100)

    def turn_flags(self, c):
        """Return (my_turn, can_act, used_item, timer, ss_count) for character c."""
        try:
            return (
                bool(self.sec_byte(c + C_MY_TURN)),
                bool(self.sec_byte(c + C_CAN_ACT)),
                bool(self.sec_byte(c + C_USED_ITEM)),
                self.sec(c + C_TIMER),
                self.sec(c + C_SS_COUNT),
            )
        except Exception:
            return (True, True, False, 400, 0)

    def item_slots(self):
        """Return 6 battle item slot values from G + 0x1A58C (0xFF = 2-slot prefix)."""
        try:
            g = self.G()
            return [self.sec(g + G_ITEM_SLOTS + 8 * i) & 0xFF for i in range(6)]
        except Exception:
            return [0] * 6

    def shot_stats(self, mobile, shot):
        """Return (dmg, radius, xscale) from characterdata[44 + 13*shot + 0/3/6]."""
        base = 44 + 13 * shot
        try:
            return (
                self.chardata(mobile, base),
                self.chardata(mobile, base + 3),
                self.chardata(mobile, base + 6),
            )
        except Exception:
            return (200, 48, 100)

    def char_slot(self, c):
        """Character slot index 0..7 stored at obj + 8."""
        try:
            s = self.u32(c + 8)
            return s if s < 8 else None
        except Exception:
            return None

    def delay_table(self):
        """Return dict {slot: used_time} from G + 0x28E74 (8 SecInt, -1 = empty/dead)."""
        out = {}
        try:
            g = self.G()
            for slot in range(8):
                v = self.sec(g + G_DELAY_TABLE + slot * 8)
                if v >= 0:
                    out[slot] = v
        except Exception:
            pass
        return out

    def delay_stats(self, mobile):
        """Return (base, per_sec, d_s1, d_s2, d_ss, d_item) from characterdata[28..33]."""
        try:
            return tuple(self.chardata(mobile, f) for f in range(28, 34))
        except Exception:
            return (49, 1, 25, 40, 80, 25)

    def aim_ranges(self, mobile, shot):
        """FUN_00465670: return (aim_min, aim_max, b1_min, b1_max, b2_min, b2_max) from cd[3+6*shot..8+6*shot].
        Sudut terang = [b1_min..b1_max] atau [b2_min..b2_max] (damage 100%, di luar itu 80%)."""
        b = 3 + 6 * shot
        try:
            amax = self.chardata(mobile, b)
            amin = self.chardata(mobile, b + 1)
            b1_max = self.chardata(mobile, b + 2)
            b1_min = self.chardata(mobile, b + 3)
            b2_max = self.chardata(mobile, b + 4)
            b2_min = self.chardata(mobile, b + 5)
            return (amin, amax, b1_min, b1_max, b2_min, b2_max)
        except Exception:
            return (0, 90, 0, 90, 0, -1)

    def scene(self):
        """Deteksi layar game aktif 100% akurat lewat indeks mode aktif DAT_0087053C:
        (&DAT_00870140)[idx]: 3=LOBBY, 9=ROOM, 10=LOAD, 11=PLAY (RESULT jika G+0x26D68 != 0)."""
        try:
            idx = self.i32(CUR_SCENE_IDX + self.rel)
        except Exception:
            return 'UNKNOWN'
        if idx == 2:
            return 'SERVER'
        if idx == 3:
            return 'LOBBY'
        if idx == 9:
            return 'ROOM'
        if idx == 10:
            return 'LOAD'
        if idx == 11:
            try:
                g = self.G()
                if g and self.sec_byte(g + G_MATCH_OVER) != 0:
                    return 'RESULT'
            except Exception:
                pass
            return 'PLAY'
        return 'UNKNOWN'

    def winning_team(self):
        """Baca tim pemenang dari popup Result (FUN_005192a0, G+0x26D78):
        0 = Tim A WIN (Tim B LOSE), 1 = Tim B WIN (Tim A LOSE), atau None jika gagal."""
        try:
            g = self.G()
            if not g:
                return None
            return int(self.pm.read_bytes(g + G_RESULT_WIN, 1)[0])
        except Exception:
            return None

    def team_scores(self):
        """Baca skor/nyawa tersisa Tim A & Tim B (G+0x4EE40 / G+0x4EE48) serta mode game (G+0x24100: 1=Score).
        Return (score_a, score_b, game_mode) atau (None, None, None)."""
        try:
            g = self.G()
            if not g:
                return None, None, None
            sa = self.sec(g + G_TEAM_SCORE_A)
            sb = self.sec(g + G_TEAM_SCORE_B)
            gm = self.sec(g + G_ROOM_MODE)
            return int(sa), int(sb), int(gm)
        except Exception:
            return None, None, None

    def room_info(self):
        """Baca setting room, map, & status ready semua slot saat di layar ROOM."""
        try:
            g = self.G()
            if not g:
                return None
            mode = self.sec(g + G_ROOM_MODE)
            map_id = self.pm.read_bytes(g + G_ROOM_MAP, 1)[0]
            cap = self.pm.read_bytes(g + G_ROOM_CAP, 1)[0]
            side = self.pm.read_bytes(g + G_ROOM_SIDE, 1)[0]
            item_mode = self.pm.read_bytes(g + G_ROOM_SLOT_MODE, 1)[0]
            sd_type = self.pm.read_bytes(g + G_ROOM_SD_TYPE, 1)[0]
            sd_turn = self.i32(g + G_ROOM_SD_TURN)
            me = self.i32(g + G_ROOM_ME)
            master = self.sec(g + G_ROOM_MASTER)
            statuses = list(self.pm.read_bytes(g + G_ROOM_STATUS, 8))
            active_slots = [i for i, st in enumerate(statuses) if st != 0]
            others = [i for i in active_slots if i != master]
            all_ready = bool(others) and all(statuses[i] == 3 for i in others)
            return dict(
                mode=mode, map=map_id, cap=cap, side=side, item_mode=item_mode,
                sd_type=sd_type, sd_turn=sd_turn, me=me, master=master,
                is_master=(me == master), statuses=statuses,
                player_count=len(active_slots), all_ready=all_ready,
                my_ready=(0 <= me < 8 and statuses[me] == 3),
            )
        except Exception:
            return None

    def needs_respawn_pick(self):
        """Mode Score/Jewel: True jika pemain sedang diminta klik titik jatuh respawn (GXPPlayMode+0x93 == 1)."""
        try:
            pm = self.u32(PTR_PLAY + self.rel)
            if not pm:
                return False
            return self.pm.read_bytes(pm + 0x93, 1)[0] != 0
        except Exception:
            return False

    def lobby_rooms(self):
        """Baca 9 kartu room di layar Lobby (FUN_004fc1a0).
        Return list[dict(idx, cur, max, waiting, locked, joinable)]."""
        out = []
        try:
            g = self.G()
            if not g:
                return out
            map_b = self.pm.read_bytes(g + G_LOBBY_MAP, 9)
            cur_b = self.pm.read_bytes(g + G_LOBBY_CUR, 9)
            max_b = self.pm.read_bytes(g + G_LOBBY_MAX, 9)
            play_b = self.pm.read_bytes(g + G_LOBBY_PLAYING, 9)
            lock_b = self.pm.read_bytes(g + G_LOBBY_LOCKED, 9)
            for i in range(9):
                if self.u32(g + G_LOBBY_EXISTS + i * 4) == 0:
                    continue
                room_no = self.i32(g + G_LOBBY_ROOM_NO + i * 4) + 1
                cur, mx = cur_b[i], max_b[i]
                waiting = (play_b[i] == 0)
                locked = (lock_b[i] != 0)
                joinable = waiting and (not locked) and (0 < cur < mx)
                out.append(dict(idx=i, room_no=room_no, map=map_b[i], cur=cur, max=mx,
                                waiting=waiting, locked=locked, joinable=joinable))
        except Exception:
            pass
        return out

    def room_item_bits(self):
        """Baca 11 bit item yang diizinkan di room (G + 0x24115, items.py:17).
        Return list[bool] panjang 11 (idx 0 = Dual, idx 1 = Blood, ..., idx 8 = Power Up, ...)."""
        try:
            g = self.G()
            if not g:
                return [True] * 11
            raw = self.pm.read_bytes(g + G_ROOM_ITEM_BITS, 2)
            return [bool(raw[i >> 3] & (0x80 >> (i & 7))) for i in range(11)]
        except Exception:
            return [True] * 11

    def hitbox(self, c):
        """FUN_004647A0: (x0, x1, y0, y1) or None if the character cannot be hit."""
        if self.sec_byte(c + C_ALIVE) == 0 or self.sec_byte(c + C_GHOST) == 1:
            return None
        try:
            hp_max = self.sec(c + C_HP_MAX)
            if hp_max > 0 and self.sec(c + C_HP) <= 0:
                return None
        except Exception:
            pass
        tilt = self.sec(c + C_TILT)
        flag = self.sec_byte(c + C_HBFLAG)
        t = (-4 - tilt) if tilt < 1 else (tilt + 4)
        i = gb_sim.trunc_div(t, 10)
        if i > 5:
            i = 6
        xo = (self.hb_a if flag else self.hb_b)[i % 7]       # FUN_00465EE0
        xo = xo if tilt > 0 else -xo
        yo = 0                                              # FUN_00466040
        if flag:
            j = gb_sim.trunc_div(t, 10)
            if j > 4:
                j = 5
            yo = self.hb_y[j % 6]
        X, Y = self.sec(c + C_X), self.sec(c + C_Y)
        w, h, ho = self.sec(c + C_W), self.sec(c + C_H), self.sec(c + C_HOFF)
        return (xo + X - gb_sim.trunc_div(w, 2), gb_sim.trunc_div(w, 2) + xo + X,
                Y - h - ho + yo, Y - ho + yo)

    def terrain(self, force=False):
        g = self.G()
        w, h, p = self.i32(g + G_MAP_W), self.i32(g + G_MAP_H), self.u32(g + G_MAP_MASK)
        if w <= 0 or h <= 0 or not p:
            return None
        key = (w, h, p)
        if force or key != self._mask_key or self._mask is None:
            self._check(p, w * h)
            self._mask = self.pm.read_bytes(p, w * h)
            self._mask_key = key
        return gb_sim.World(w, h, self._mask)

    def muzzle(self, st, shot):
        """(M, R) of the barrel for a shot; a virtual mobile (overlay test) uses its own table row."""
        if st.get('virtual'):
            return tuple(self.chardata(st['mobile'], f) for f in MUZZLE_FIELDS[shot])
        return tuple(self.sec(st['char'] + o) for o in C_MUZZLE[shot])

    def shooter_state(self, c=None, mobile=None):
        """Everything CreateBulletForMobile needs for the character's next shot.
        mobile=m: calculate as if the tank were mobile m (overlay only, the game is not touched)."""
        c = c or self.current_char()
        if not c:
            return None
        real = self.mobile_of(c)
        if real is None:
            return None
        virtual = mobile is not None and mobile != real
        mob = mobile if virtual else real
        shot = 2 if self.sec_byte(c + C_SS) else (1 if self.sec_byte(c + C_SHOT2) else 0)
        if virtual:
            M, R = (self.chardata(mob, f) for f in MUZZLE_FIELDS[shot])
            ps = self.chardata(mob, PS_FIELD)
        else:
            M, R = (self.sec(c + o) for o in C_MUZZLE[shot])
            ps = self.sec(c + C_PS)
        wp, wa = self.wind()
        return dict(
            char=c, mobile=mob, virtual=virtual, real_mobile=real,
            name=MOBILE_NAMES[mob] if mob < len(MOBILE_NAMES) else str(mob), shot=shot,
            X=self.sec(c + C_X), Y=self.sec(c + C_Y), facing_right=self.sec(c + C_FACING) == 1,
            S=self.sec(c + C_SLOPE), A=self.sec(c + C_FIRE_ANGLE), power=self.sec(c + C_POWER),
            ps=ps, max_power=ps * 50, M=M, R=R,
            gravity=self.chardata(mob, 40),                      # field 40 (CreateBullet @0x00430B48)
            lift=self.chardata(mob, 53 + 13 * shot),            # Boomer lift (fields 53/66/79)
            ss_radius=self.chardata(mob, 73),                   # SS radius -> bullet +0x104 (FUN_00421ED0)
            ss_f81=self.chardata(mob, 81), ss_f82=self.chardata(mob, 82),
            f69=self.chardata(mob, 69),
            aim=self.sec(c + 0x198),                            # aim; fire angle = aim + S (mirrored if left)
            aim_max=self.chardata(mob, 3 + 6 * shot), aim_min=self.chardata(mob, 4 + 6 * shot),                         # Shot2 +0x164 (Grub S2 bounce speed)   # bullet +0x15C / +0x164
            wind_power=wp, wind_angle=wa)
