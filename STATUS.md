# STATUS — Uncharted: Golden Abyss Unofficial Port

> Honest checkpoint. Historical context, not new instructions.
> Last updated against commit `dd1bbc6`.
> Goal: native Android port (no emulator) of Uncharted: Golden Abyss (PS Vita, PCSA00029) via static recompilation + HLE syscalls.

## Current truth (short)

- **Game is NOT yet playable.** Guest scaffold + launcher + recompiler + HLE foundation work; **no verified render-to-gameplay**.
- **Native Android port, no emulator** is the goal. Any mention of Vita3K is historical/alternative, not part of this project.
- **No claim** current APK passes on device. Must test artifact after rebuild + read `recomp.log`.
- **No token/license/game-content commits.** Clean-room rules below are hard.

## Last device log (known)

From real device run (prior build):

- Assets scan OK: `total=207 btex=0 png=187 errors=0`; `btex=0 bsm=0` but `use_game_elf=1` -> boot continues. **Assets not fully extracted from PFS**; no `.bstex`/`.bsm` in APK. Not claiming assets are ready.
- ELF found: `9482362 byte`, magic `7f454c46`. `e_entry=0x00815e34` invalid for NPDRM -> **entry from `gen/`** (`rc_entry_pc=0x81009ffc`, `rc_entry_thumb=1`). Earlier `kDefaultGuestEntry=0x8100a004 + thumb=0` was wrong; fixed `kDefaultGuestEntry=0`.
- `rc::rc_boot OK: guest memory 256 MiB`.
- Guest executes **390 blocks** then stops: `RC_UNIMPL @0x81816472 "ldc"`, `faulted=1`.
- **`rc_hle_dispatch` not called before stop; `HLE belum pernah dipanggil`.** No GXM calls. Not HLE / not NULL pointer — **translator gap**.
- Previously crash point was `RC_UNIMPL "ldc"`; note `STATUS` corrected: earlier contradictory notes are obsolete.

### `ldc` fix status (commit `dd1bbc6`)

Local + pushed:

1. `tools/recompiler_v2/recomp2.py`: remove **`ldc`** from `_SUSPICIOUS_ARM_PREFIX` so discovery/translation can include it.
2. `app/src/main/cpp/android_main.cpp`: fault handler **skips `ldc`** (`strncmp(what,"ldc",3)`), logs `NOTE: ldc ... skipped ... continuing`, **does not print fatal `KESIMPULAN` for `ldc`**; guest should continue. *Not verified on device.*
3. **App text**: `strings.xml` + `activity_main.xml` converted obvious strings to English (Start/Settings/About/Exit, ABOUT/SETTINGS, legal). My added `ldc` comments/logs are English. **BUT** pre-existing Indonesian in `android_main.cpp` logs + `STATUS.md` remain; **not claiming whole app is Indonesian-free**. If required, sweep all app strings/logs + resource files. *(Chat/meta to user may remain Bahasa Indonesia; requirement here is app text.)*

## Recompiler v2 (verified separately, not game-ready)

- `tools/recompiler_v2/recomp2.py`: ARMv7/Thumb-2, Capstone recursive descent, IT tracking, pointer scan. `--entry`, `--force-thumb`, `--hle-sched`.
- **Selftests `tools/recompiler_v2/selftest/run_all_tests.sh`: ALL PASS vs `qemu-arm`** (integer, VFP, NEON, miniz, torture). Not proof game boots.
- Real ELF recompile earlier: ~2.286.207 insns, ~18.991 funcs, ~4.947 uncovered (~0.22%), 12 unresolved branches, 470 tbb/tbh. Not guarantee `ldc` now fully lowered.
- `tools/recompiler_v2/verify_main_elf.py`: **431/431** import stubs, **135/135** GXM stubs; exec 9.4MB in PT_LOAD `0x81000000`.
- `runtime/rc_sched.{h,cpp}` + `scheduler=1` + `--hle-sched`; scheduler selftests pass. **Not verified in Android launcher/device.**

## ELF source (own dump only; never committed)

`/tmp/opencode/uga-port/tools/get_decrypted_elf.sh` proven pipeline:

1. PFS `psvpfsparser` + klicensee from `sce_sys/package/work.bin` (16B @0x50) + public F00D `http://cma.henkaku.xyz`.
2. NPDRM SELF -> ELF `psvdec util/self2elf.py -k work.bin`.
3. ELF32-LE ARM 9.48MB; module_start NID `0x935CD196`, entry `0x81009ffd`/`0x81009ffc`; `e_entry=0x00815e34` invalid NPDRM data.
4. `uncharted_decrypted.elf`, `.self`, `.sfo`, `work.bin`, dumps, `gen/`, `recomp.cpp/h`, `source_code.zip`: **not committed**.

## Build / APK status (accurate)

**Build:** GitHub Actions `.github/workflows/build_apk.yml`, Gradle `8.10.2`, JDK17, SDK34, NDK `26.3.11579264`, `-O2 -g0`, `-O2 -g0`, 16KB align `PT_LOAD align 0x4000`, debug signing. `source_code.zip` supplied separately; CI applies `patch_hle_fallback.py -> patch_gen_blocks.py -> regen_invalid_region.py -> patch_mrc_c13.py -> patch_ldrd_strd.py -> patch_spin_break.py -> patch_bkpt.py -> patch_gxm_render.py -> patch_scan_async.py`. `settings.gradle` + `source_code.zip` needed; earlier local Gradle4.4.1 failed; CI failures occurred but latest dispatch results must be checked.

**APK artifacts (not equivalent):**

| Path | State |
|---|---|
| `/sdcard/Download/UnchartedPort-latest.apk` | **115.208.138 byte (~110M)** after run `47577069480` artifact `15957440757`. Contains `arm64-v8a/libuncharted.so` **69.601.832** + `armeabi-v7a/libuncharted.so` **38.789.268** + `classes.dex`, 47 files. **Built before `dd1bbc6`; `ldc` string NOT found; NOT latest.** |
| `/sdcard/Download/UnchartedPort-v1.1.0-final.apk` | ~291MB, arm64-v8a, `libuncharted.so` ~284.6MB, debug-signed; historical. |
| `/sdcard/Download/UnchartedPort-v1.1.0-2.apk` | 110MB dual-ABI historical (gen V1); NOT verified latest. |
| `/sdcard/Download/UnchartedPort-v1.1.0-ui-final.apk` | UI artifact historical. |

- `/sdcard/Download/UnchartedPort-latest.apk` = **currently old 110M**, not verified `dd1bbc6`. **Rebuild dispatched after push `dd1bbc6`; no re-download + `strings` + device test yet.** Smaller size can mean dual-ABI/compression/old source, not success.
- `app/src/main/gen/` local output untracked; **not** committed (clean-room).

## What works

- Launcher **native Android**, no WebView; Android `View`, XML; `MainActivity`.
- Start/Settings/About/Exit; Settings categories Performance/Control/System/Info/Cheat/Log; **Log** + **Copy log**; `recomp.log`.
- Controller key handling; asset folder picker; asset scanner (~28.336 files scanner historically; current app total 207 in log); `.bstex` loader + ImGui overlay (but `btex=0`, skip draw).
- `use_game_elf=1`, `game_elf_path=/storage/emulated/0/Download/uncharted_decrypted.elf`, `guest_entry=0`; `e_entry` no longer boot blocker; `stub_missing_blocks=1`.
- `uncharted_decrypted.elf` restored `/sdcard/Download/uncharted_decrypted.elf`.
- Gate: assets optional if ELF active. **Not claiming game assets rendered.**

## What is missing (real work)

1. **Rebuild `dd1bbc6` + re-download APK + `strings` verify `ldc` + device test** proves `ldc` passes and reveals next blocker.
2. **Translator `ldc`/coprocessor lowering** may still need explicit emulation; current fix *skips* `ldc`, not correctness proof. Next blocker unknown.
3. **GXM HLE -> GLES**: `sceGxmInitialize`, `sceGxmCreateContext`, `sceGxmBeginScene`, `sceGxmDraw`, `sceGxmEndScene`, `sceGxmDisplayQueueAddEntry`, command buffers, shaders, textures/swizzling, render targets, display queue. Currently **no verified `sceGxm*`, `hle_calls=0`, `CmdLists=0`, `Texture ID=0`, `Skip draw`**.
4. **Scheduler/thread HLE** real game path verification; `sceKernelCreateThread` / `sceKernelStartThread` not proven called.
5. **Assets**: PFS-extracted assets not in app; `btex=0`, `bsm=0`, `bstex=0`, `xvag/bsm/...` not proven. Fios2/io not complete.
6. **Input/font/runtime/audio**: `sceCtrl`, font, remaining 431-NID/33 anonymous HLE, `SceAvcodecUser`, `SceCommonDialog`, `SceLibFios2`, etc. `SceSysmem` mem blocks implemented, not whole system.
7. **`RomFS/gamedata.bin`/NPDRM data** separate; no APK game content.

## Clean-room / do not commit

Never commit: `gen/`, `app/src/main/gen/`, `recomp.cpp`, `recomp.h`, `uncharted_decrypted.elf`, `.elf`, `.self`, `eboot.bin`, `source_code.zip`, dump/PFS, `work.bin`, `klicensee`, `.sfo`, `gamedata.bin`, `.bstex`, `.bsm`, tokens (GitHub/NPDRM), private keys, licenses, game assets. `gen` kept outside repo / release `source_code.zip`. CI `forbidden-files` guard. `.gitignore`. Bahasa/checkpoint files not secret; secrets never.

## Next (no invented results)

1. Check dispatched CI; if fail, read job error (not empty `{}`); fix `settings.gradle`/Gradle/source_code.
2. `source_code.zip` valid; `source_url`; `forbidden-files` green; `Assemble debug APK` green; **artifact exists**.
3. Re-download artifact; `unzip -l`; `strings libuncharted.so | grep 'NOTE: ldc'`; `apksigner verify`; then `cp` `/sdcard/Download/UnchartedPort-latest.apk`.
4. Install on Android; launch; `recomp.log` tab **Log → Copy log**; find next `RC_UNIMPL/NO_BLOCK/HLE_MISSING/HLE_MISSING/GUEST_FAULT`; iterate HLE/recompiler; **app text English sweep if strict**; test GXM. **No claim game runs until observed.**
