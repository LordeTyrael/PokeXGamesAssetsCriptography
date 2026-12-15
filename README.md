# PokeXGames — Asset & Cryptography Documentation

PokeXGames is a heavily customized PokeTibia (an OTClient-based Pokémon MMO). As of **15/12/2026** (build `1797330607`), the game ships **8,847 asset files** inside its `assets/` folder.

## 1. The Assets

| Extension | Count | Content |
|-----------|------:|---------|
| `.kpng` | 6,469 | Images (UI, sprites, backgrounds) — decrypt to PNG |
| `.kogg` | 950 | Audio (music, sound effects) — decrypt to Ogg/Vorbis |
| `.klua` | 356 | Game scripts — decrypt to LuaJIT bytecode |
| `.klua32` | 356 | 32-bit LuaJIT clones of the `.klua` files |
| `.klui` | 298 | UI stylesheets — decrypt to OTUI text |
| `.kfrag` | 154 | GLSL fragment shaders |
| `.klmod` | 115 | Module configs — decrypt to OTMod text |
| `.kttf` | 67 | Fonts — decrypt to TTF/OTF |
| `.spr` | 45 | Sprite pixel archives (`things0.spr` … `things44.spr`) — 294,571 sprite records |
| `.klpe` | 19 | Per-effect particle configs |
| `.klfont` | 8 | Font configs — decrypt to OTFont text |
| `.klml` | 5 | OTML markup |
| `.krev` `.kmd` `.kidx` `.kdat` `.png` | 1 each | Build number, markdown-like text, sprite index, object definitions (OTClient `.dat` equivalent), one stray PNG |
| **Total** | **8,847** | |

The plaintext YAML manifest `.lam` (game root) lists 8,805 assets with SHA1 hashes (of the encrypted bytes) and timestamps; it tracks versions/integrity, not encryption.

## 2. They Are Encrypted

Almost every asset is encrypted: the game marks them with a **`.k` in the extension** (`png` → `.kpng`, `ogg` → `.kogg`, `lua` → `.klua`, …). The loader (`pxgme.exe`) checks for the `.k` and only then runs the decryption path.

## 3. What Cryptography Does PxG Use?

**Algorithm:** Salsa20/8 (8 rounds = 4 double-rounds) — the reduced-round variant; stock libraries only ship Salsa20/20 and will not work. **Nonce:** 8 zero bytes, **counter** starts at 0. **Key:** first 32 ASCII chars of `SHA256(basename).hexdigest()`, extension included (`"init.klua"`, `"wailord.kogg"`).

Container format (current build):

```
r = len(ciphertext) % 64
ciphertext[0:r]     = plaintext[0:r]     ^ (KS[0:r] ^ KS[L-r:L])
ciphertext[r:L-r]   = plaintext[r:L-r]   ^  KS[r:L-r]
ciphertext[L-r:L]   = plaintext suffix, stored unencrypted
```

To decrypt: `plain = ciphertext ^ KS`, then XOR the first and last `r` bytes with `KS[L-r:L]`. The first 8 bytes are a `(uint32 size, uint32 Adler-32)` header; the payload starts at byte 8. Older repacks had stale headers, so strip the 8 bytes unconditionally — on the current build all headers validate again, but stripping first is still the safe order.

A minimal, tested implementation is in `salsa208.py`; `pxgdecrypt.py` uses it to decrypt a whole install. The `.spr` archives use their own per-sprite layer (next section).

## 4. The `.spr` Sprite Archives

45 files (`things0.spr` … `things44.spr`, in `assets/things/`): **294,571 sprite records** as of 15/12/2026.

**Key:** one global hardcoded 32-byte key, same for every sprite:

```
f87055e183222c97f2539b131e98a4fd4608a75095f80683c8f991ea06094599
```

**Cipher:** Salsa20/8, counter 0. **Nonce** per sprite: `(0xDEADBEEF, compressed_size ^ 0xBABACA11)`.

Each `.spr` starts with a 4-byte magic, then repeating records — an 8-byte obfuscated header followed by the encrypted payload:

```
width           = uint16_le(header[0:2]) ^ 0xFACE
height          = uint16_le(header[2:4]) ^ 0xFACE
compressed_size = uint32_le(header[4:8]) ^ 0xBABACA11
```

Decrypt with Salsa20/8, undo the same length-mod-64 keystream shift as the `.k*` assets, then zlib-inflate → raw RGBA pixels (`width × height × 4`).

**Finding a sprite:** the client keeps a flat lookup vector — `vector_index = sprite_id - 1`, each 8-byte entry is `(file_index, header_offset)`; the same vector can be rebuilt offline by walking the record headers.

Verified 15/12/2026: all 294,571 records decode to valid 1024-pixel sprites with this recipe.

## 5. `things.kdat` — Object Definitions

The OTClient `.dat` equivalent: every object (item, outfit, effect, missile) with its dimensions, patterns, animation phases and sprite references; encrypted with the standard asset scheme (§3).

Layout of the decrypted file:

```
+0x00   header (12 bytes)
+0x0C   two u16 fields; the second (+0x0E) is the property count (67)
+0x10   property-length table: (uint16 property_id, uint16 length) pairs,
        67 entries, no terminator
+0x11C  four category fields (uint32): max item id, outfit count, effect count, missile count
+0x12C  object records, grouped by category in that order, to EOF
```

Each object record:

```
property list:  uint16 property_id + payload, until pid == 0xFFFF
                - length from the table; 0xFFFF = variable-length
                  (uint16 actual length, then payload)
                - pid not in table and <= 183 -> flag-only, 0 payload bytes
dimensions:     7 bytes — width, height, layers, patternX, patternY, patternZ, animationPhases
sprites:        layers × patternX × patternY × patternZ × animationPhases entries
                (no width × height factor), 8 bytes each: uint32 sprite_id + 2 × uint16
```

The four category fields are **maximum ids, not counts**: items start at id 100, so the item block holds `declared[0] − 99` records. As of 15/12/2026: **89,033 objects** (70,301 items, 11,420 outfits, 6,524 effects, 788 missiles), parsed cleanly to end-of-file. Category enum (`const.klua`): `Item=0, Creature=1, Effect=2, Missile=3`.

## 6. ObjectBuilder Conversion

The decrypted assets rebuild into the **Tibia 10.56 / ObjectBuilder extended format**: `.dat` (metadata) + `.spr` (sprites) + `.otfi` (auto-detection). `buildob.py` does it: `python buildob.py [assets_dir] [out_dir]`.

- Categories map as: things → **items** (IDs from 100), creatures → **outfits**, effects → **effects**, missiles → **missiles** (IDs from 1).
- The canvas is exactly `width*32 × height*32`; every sprite reference is `u32 sprite_id + u16 x + u16 y` (image + draw offset), clipped at the edge. Cells sit in Tibia's native order: **bottom-right first, moving left and up**.
- `.spr` pixels are RLE-compressed; colored pixels are `[R, G, B, A]` (a `[G, B, A, R]` bug once caused a blue/pink tint on every outfit).
- Item IDs are `uint16`: the item space caps at **65,436 items** (IDs 100–65,535). PxG has 70,301 — the 4,865 past the cap go to a separate overflow archive, renumbered from 100 (IDs 100–4,964); `buildob.py` writes it automatically to `oboverflow/` next to the output folder.
- Per-object limit: `width × height × layers × patterns × frames ≤ 4096` sprite references; oversized objects get their frame count capped.
- Outfit frames are kept as-is; the old SSIM + histogram frame filter was hiding a sprite-order bug, not a format feature.
- Property flags and real animation timings are **not** preserved (no known mapping to Tibia flags) — `.dat` objects are bare, every frame runs at 100 ms.
- **5,097 ids carry no artwork at all** — 4,620 items, 371 outfits, 91 effects, 15 missiles. Every reference in them is sprite id `0` (ids are 1-based; archive and kdat max are both 294,571), the format's "nothing here" marker: the client draws nothing, OB shows them present but empty, and the build gives each a fully transparent 1,024-pixel sprite so nothing errors.

Latest build (15/12/2026, `1797330607`): **84,168 objects / 3,211,392 sprites** in the main archive (`Tibia.dat` 15,337,687 B, `Tibia.spr` 3,677,454,700 B / 3.42 GiB), **4,865 objects / 55,905 sprites** in the overflow archive.

Output format spec:

```
.dat:
  u32 signature 0x542143B0
  u16 max item id, u16 max outfit id, u16 max effect id, u16 max missile id
  objects (items, then outfits, effects, missiles):
    0xFF                        -- LAST_FLAG, no properties written
    u8 width, u8 height
    u8 exact_size               -- only if width > 1 or height > 1
    u8 layers, patternX, patternY, patternZ, frames
    if frames > 1: u8 animation_mode, i32 loop_count, i8 start_frame,
                   u32 min_duration, u32 max_duration  (per frame)
    u32 sprite_index × (width × height × layers × patternX × patternY × patternZ × frames)

.spr:
  u32 signature 0x542143DE
  u32 sprite count
  u32 addresses[count]          -- absolute offset of each sprite
  per sprite: 3-byte marker 0xFF 0x00 0xFF, u16 data length, RLE pixels
    RLE: alternating u16 transparent_run, u16 colored_run,
         then colored_run × 4 bytes [R, G, B, A]
    runs must total exactly 1024 pixels -- OB stops on the pixel count,
    so there is no terminator and nothing to pad (a blank tile is (1024, 0))

.otfi:
  DatSpr
    extended: true
    transparency: true
    frame-durations: true
    frame-groups: false
    metadata-controller: default
    attribute-server: tfs1.4
    metadata-file: Tibia.dat
    sprites-file: Tibia.spr
    sprite-size: 32
    sprite-data-size: 4096
```

Frame groups are a **10.57** feature; 10.56 outfits carry no group byte and read like items. Setting `frame-groups: true` makes OB expect a group byte and die in `FrameDuration`.

The item header field is a max id, not a count: `ThingTypeStorage.loadThingTypeList()` loops from `MIN_ITEM_ID = 100` to the declared value, so 65,436 item records are declared as `65535`. Declaring `65436` stops 99 records short and fails with "An unknown error occurred while reading the file" (that message means leftover bytes).

## 7. Format Quirks

- **`.kogg`** — after decryption the payload starts at `OggS`. Older builds had a variable-size Vorbis identification header in front (the game statically links libVorbis), so you had to find the first real `OggS` page (or rebuild the BOS page from the prefix) or audio players rejected the file.
- **`.klua`** — decrypts to LuaJIT **bytecode** (`.luac`), not readable Lua source. Readable code needs a LuaJIT decompiler: [luajit-decompiler-v2](https://github.com/marsinator358/luajit-decompiler-v2). Only one of the 356 is plain text: `init-repair.klua`.
- **`.klua32`** — 32-bit LuaJIT clones of the `.klua` scripts; same key scheme and content. Safe to ignore on 64-bit.
- **`.kidx`** — standard scheme, then every `u32` XORed with `0xBABACA11`. It opens with `[3491116820, 1079626261, 294571, 11512]` (first word changes every build; then magic, total sprite count, records in the first archive), followed by a monotonic offset array whose drops mark the 45 `.spr` boundaries (runs `11512, 13786, 10312, 9933, 12492, …`). It settles the numeric ordering: the runs only line up if `things10.spr` is read after `things9.spr`.
