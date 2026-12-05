# STATUS — Uncharted: Golden Abyss Unofficial Port

> Catatan jujur untuk siapa pun yang ingin melanjutkan proyek ini.
> Update terakhir: commit `c81801e`.

## Ringkasan singkat

Repositori ini adalah **launcher + shell native + kumpulan build-time patcher**
untuk port Android dari *Uncharted: Golden Abyss* (PS Vita, PCSA00029).

**Game BELUM bisa dimainkan.** Guest (kode game hasil rekompilasi) masih macet
di fase inisialisasi dan tidak pernah mencapai render. Yang sudah berfungsi
adalah scaffold-nya: launcher, pemindai aset, UI, controller, dan overlay log.

Jangan mengira build FULL langsung menghasilkan game yang jalan — tidak.

## Yang sudah pasti berfungsi

- Launcher **native** (View Android, tanpa WebView): Mulai / Pengaturan /
  Tentang / Keluar + pemilih folder aset. Desain mengikuti `uncharted.html`
  lama; file HTML aslinya diarsipkan di `tools/launcher_ui_reference/` dan
  tidak lagi dibundel ke APK.
- Tanpa highlight biru & teks tidak bisa disalin (CSS `user-select:none` +
  blokir `selectstart`/`contextmenu` + `setLongClickable(false)`)
- Navigasi controller: D-Pad/arrow = pindah pilihan (tombol kuning),
  A / DPAD_CENTER / Enter = jalankan, B = tutup panel
  (`MainActivity.dispatchKeyEvent()` → `window.gamepadKey()`)
- Pemindai aset (~28.336 file) + loader `.bstex` + overlay ImGui
- CI GitHub Actions menghasilkan APK dari `source_code.zip` yang diunggah manual

## Kondisi guest saat ini (dari log device)

```
hle_calls=0     ← guest TIDAK PERNAH memanggil fungsi GXM mana pun
```

Loop yang berulang:

```
0x81386c46 → 0x81389768 → 0x81389498 → ... → 0x813897a6 → ulang
r5 naik ~0x80000 (512 KiB) per iterasi
```

Fase terakhir yang diperbaiki: `sceKernelAllocMemBlock` dengan batas 256 MiB
dan heap cyclic (wrap + eviksi). Hasilnya belum terverifikasi menkonvergen.

## Koreksi diagnosis penting (jangan diulang)

Dulu saya mengira `0x0c20d060` adalah alamat entry thread di modul eksternal.
**Itu salah.** Dari tabel import ELF + `vitasdk/db/360/SceSysmem.yml` +
call site ABI + nama block guest (`"test"`, `"AudioStreamBuffer"`):

| Stub | NID | Fungsi |
|---|---|---|
| `0x81815ca4` | `0xB9D5EBDE` | `sceKernelAllocMemBlock(name, memType, size, opt)` |
| `0x81815c94` | `0xB8EF5818` | `sceKernelGetMemBlockBase(uid, void** base)` |
| `0x81815c84` | `0xA91E15EE` | `sceKernelFreeMemBlock(uid)` |

`0x0c20d060` / `0x0c208060` adalah konstanta
`SCE_KERNEL_MEMBLOCK_TYPE_USER_MAIN_RW` / `_NC_RW` — **bukan alamat kode**.

Guest melakukan binary-search ukuran blok: `size = r5 + 0x08000000`, lalu
`cmp r0,0; bge` menentukan cabang sukses/gagal.

## Sumber pengetahuan yang dipakai

- `https://vitasdk.org/` → API docs + repo `vitasdk/vita-headers`
- `vita-headers/db/360/*.yml` — 156 file, 9.464 NID. Dari 431 stub di project
  ini, **398 berhasil dinamai**, 33 masih anonim.
- Modul terbanyak: SceGxm (121), SceLibFios2 (42), SceLibc (39),
  SceAvcodecUser (28), SceCommonDialog (27).

Nama GXM yang sudah terpetakan (misalnya): `sceGxmInitialize` (`#77`),
`sceGxmCreateContext` (`#106`), `sceGxmBeginScene` (`#7`), `sceGxmDraw` (`#11`),
`sceGxmEndScene` (`#14`), `sceGxmDisplayQueueAddEntry` (`#109`).

## Yang masih hilang (pekerjaan sebenarnya)

1. **GXM HLE → OpenGL.** Ini bukan patch kecil. Perlu command buffer, shader,
   texture swizzling, render target, display queue. Tanpa ini tidak ada frame,
   termasuk menu game.
2. Scheduler / thread resmi (`sceKernelCreateThread` NID `0xC5C11EE7`,
   `sceKernelStartThread` `0xF08DE149` belum pernah terpanggil).
3. Input `sceCtrl`, font, dan sistem aset_runtime.

Rekomendasi: pelajari implementasi **Vita3K** sebagai referensi, lalu bidik
tonggak yang bisa diukur: *guest berhasil memanggil `sceGxmInitialize` /
`sceGxmCreateContext` lewat HLE*. Itu baru progres nyata berikutnya.

## Cara build

CI: jalankan `workflow_dispatch` pada `build_apk.yml` dengan input:

```
source_url = https://github.com/WPsepta/Uncharted-Golden-Abyss-Port-Unofficial/releases/download/V1/source_code.zip
```

Abaikan run `push` yang gagal — yang dipakai adalah `workflow_dispatch`
dengan `headSha` sama dengan commit terakhir.

Urutan patcher (di `tools/`), sesuai CI:

```
patch_hle_fallback.py → patch_gen_blocks.py → regen_invalid_region.py
→ patch_mrc_c13.py → patch_ldrd_strd.py → patch_spin_break.py
→ patch_bkpt.py → patch_gxm_render.py → patch_scan_async.py
```

Semua perbaikan kode game **wajib** berupa build-time patcher di `tools/`.

## Aturan clean-room (jangan dilanggar)

Jangan pernah commit ke repo publik:
- `gen/`, `recomp.cpp`, `recomp.h`
- dump / `.elf` / `.self` / `eboot.bin`
- `source_code.zip`
- aset game hasil dekripsi

Hak cipta game asli: Sony Interactive Entertainment / Bend Studio /
Naughty Dog. Proyek ini tidak berafiliasi dan tidak disetujui mereka.

## Catatan terakhir

Kalau tujuan Anda adalah **memainkan game sekarang**, Vita3K adalah jalan yang
sudah terbukti. Repo ini lebih cocok dipandang sebagai eksperimen
reverse-engineering jangka panjang.

## Pembaruan: recompiler v2 + scheduler thread guest

Ditambahkan di `tools/recompiler_v2/` (tidak mengubah pipeline lama):

- **`recomp2.py`** — front-end ARMv7/Thumb-2 baru memakai Capstone dengan
  recursive descent (entry + `STT_FUNC` + target cabang + pemindaian pointer
  fungsi), pelacakan IT-block eksplisit, dan laporan coverage jujur
  (`coverage.json`). Ini mengganti decoder lama yang menghasilkan ~70%
  instruksi `invalid`.
- **`runtime/rc_sched.{h,cpp}`** — scheduler thread guest nyata: satu thread
  host per thread guest, masing-masing punya `Cpu` sendiri di atas memori guest
  bersama; mutex, semafor, event flag, `DelayThread`, `ExitThread`.
- **Launcher** (`android_main.cpp`): jalur scheduler opt-in lewat
  `scheduler=1` di `settings.ini`; hanya aktif bila `gen/` dibuat dengan
  `recomp2.py --hle-sched`. Tanpa itu, perilaku lama (dummy tick) dipertahankan.

Status verifikasi: seluruh test di `tools/recompiler_v2/selftest/` lulus
(`run_all_tests.sh`) — perbandingan per-instruksi terhadap `qemu-arm`, VFP/NEON,
miniz (deflate+inflate), dan scheduler (mutex/semafor antar thread guest).
Integrasi launcher **belum diuji di device** (butuh build Android + ELF asli).

Game tetap belum bisa dimainkan; blocker utamanya masih ELF terdekripsi dan
HLE GXM.

## Pembaruan: ELF game berhasil didapat dari dump sendiri

Rantai yang terbukti (semua memakai dump milik sendiri, tanpa file bajakan):

1. **PFS layer** (`sce_pfs/files.db` + `unicv.db`, terenkripsi penuh):
   `psvpfsparser` (psvpfstools) dengan **klicensee dari `sce_sys/package/work.bin`**
   (16 byte di offset 0x50) + F00D service publik -> `uncharted.self` menjadi
   SELF asli (`SCE\0`). Hash tree PFS dan keystone HMAC retail lolos.
2. **SELF layer (NPDRM, self_type=8)**: `psvdec util/self2elf.py -k work.bin`
   mendekripsi 3 segmen (AES-CTR) lalu mendekompresi (zlib) -> ELF32 ARM
   9,48 MB.
3. **Verifikasi** (`tools/recompiler_v2/verify_main_elf.py`): 431/431 stub
   import dari peta asli ada di dalam kode, 135/135 stub SceGxm, kode eksekusi
   9,4 MB di PT_LOAD 0x81000000 -> executable utama Uncharted: Golden Abyss.

Catatan: `e_entry` pada eboot NPDRM tidak valid (menunjuk data); entry yang
berarti adalah `module_start` (NID 0x935CD196). Pipeline lokal ada di
`tools/get_decrypted_elf.sh` (butuh psvpfsparser + psvdec; file game tidak
pernah masuk repo).

## CHECKPOINT (terakhir diperbarui: 2026-12-05) — untuk melanjutkan

> Bagian ini diperbarui setiap ada hasil atau kesalahan, supaya pekerjaan bisa
> dilanjutkan dari titik terakhir tanpa mengulang.

### Posisi terakhir

| Milestone | Status |
|---|---|
| Recompiler v2 (ARMv7/Thumb-2, Capstone) | SELESAI - suite selftest ALL PASS vs qemu-arm |
| `uncharted_decrypted.elf` dari dump sendiri | SELESAI - 9,48 MB, terverifikasi executable utama |
| Rekompilasi image asli | SELESAI - 2.286.207 instruksi, 18.991 fungsi, 4.947 uncovered (0,22%), 12 target cabang unresolved, 470 tabel tbb/tbh |
| Scheduler thread guest | SELESAI - `runtime/rc_sched.{h,cpp}`, test lulus |
| Launcher native (tanpa WebView) | SELESAI - layout/warna/ikon dari desain HTML lama; terbaru: tombol Salin log, chip GitHub kanan atas, versi di bawah tengah |
| Build APK sandbox | BERHASIL: run FINAL 47517716847 (gen v2 + launcher native + gate aset + 16 KB). APK tunggal: `/sdcard/Download/UnchartedPort-latest.apk`. `lib/arm64-v8a/libuncharted.so` 284,6 MB, debug-signed |
| Eksekusi guest / GXM | BELUM DIMULAI |

### Lokasi file penting di mesin ini

```
/tmp/opencode/uncharted_decrypted.elf        ELF utama (JANGAN masuk repo)
/tmp/opencode/uga-dec/                        dump PFS terdekripsi (gamedata.bin 3 GB)
/tmp/opencode/uga-keys/work.bin               lisensi NPDRM (klicensee di 0x50..0x60)
/tmp/opencode/uga-real-gen/gen/               hasil recomp2 untuk ELF asli (478 MB)
/tmp/opencode/source_code_v2.zip              gen + recomp.cpp/h untuk CI sandbox
/tmp/opencode/uga-port/                       clone repo (perubahan lokal)
/tmp/opencode/tools/                         psvpfstools, vita-toolchain, psvdec
```

### Pipeline yang sudah terbukti

1. PFS: `psvpfsparser -i <app_dir> -o <out> -k <klicensee> -f http://cma.henkaku.xyz`
2. SELF NPDRM -> ELF: `python3 <psvdec>/util/self2elf.py -i <self> -o <elf> -k <work.bin>`
3. Verifikasi: `python3 tools/recompiler_v2/verify_main_elf.py <elf>`
4. Rekompilasi: `python3 tools/recompiler_v2/recomp2.py --elf <elf> --out <dir> --entry 0x81009ffd --force-thumb`
5. Build sandbox: push `source_code.zip` + repo ke sandbox privat -> GitHub Actions.

### Yang sudah diperbaiki selama build (jangan diulang)

- STM dengan PC: `_v7` tidak dideklarasikan -> store PC pakai konstanta.
- Glob part `[0-9][0-9][0-9]` -> `[0-9]*` (part1000+).
- Simbol telemetri `rc_dbg_*` -> jalankan `tools/patch_hle_fallback.py` pada recomp.cpp.
- Kurung kurawal RRX tidak seimbang -> diperbaiki + guard keseimbangan per blok.
- AAPT menolak `maxWidth="90%"` -> diatur di Java.
- Job mati tanpa error -> `-O2 -g0` untuk kode game (bukan `-O0 -g`).

### Langkah berikutnya (prioritas)

1. Build ulang SANDBOX setelah perubahan terakhir (gate aset) dan ambil APK.
2. Pasang APK di HP, buka launcher native, cek tampilan.
3. Jalankan game dari launcher, baca `recomp.log` (tab Log -> Salin log):
   - blok pertama yang gagal / HLE yang belum ada akan tercatat.
4. Iterasi: tambah HLE syscall yang dibutuhkan, ulang gen hanya bila recompiler berubah.
5. Setelah guest stabil: GXM HLE -> renderer GLES.

### Log device terakhir (dianalisis)

`ERROR: aset game tidak ditemukan (btex=0, bsm=0)` -> engine lama menolak boot
karena aset belum diekstrak (masih di PFS), lalu kembali ke launcher. Juga
`game_elf_path` menunjuk file yang sudah dihapus. Tindakan:
- `uncharted_decrypted.elf` dikembalikan ke `/sdcard/Download/uncharted_decrypted.elf`.
- Gate aset di `android_main.cpp` dilewati bila `use_game_elf=1` dan ELF ada.
- Launcher native: tab pengaturan kini mengisi lebar penuh (weight 1).
- Log berikutnya: gate aset LEWAT, ELF ditemukan, render loop jalan, tetapi
  validasi header menolak `e_entry=0x00815e34` (di luar guest window). Itu normal
  untuk eboot NPDRM -> syarat e_entry dihapus; entry efektif dari module_start
  (`gen/`) atau `guest_entry` di settings.ini.
- Build run 47521294256 SUKSES dengan perbaikan itu; APK tunggal terbaru:
  `/sdcard/Download/UnchartedPort-latest.apk` (tanda tangan valid).
- Log berikutnya (BESAR): guest BERJALAN 389 blok lalu berhenti di
  `RC_UNIMPL @0x81816472 "ldc"`. Penyebab: translator belum mendukung
  instruksi coprocessor `ldc` -> dipaksa ke `RC_UNIMPL` fault.
  Perbaikan: kode `android_main.cpp` dimodifikasi agar fault handler
  mengabaikan `ldc` instruksi (seperti `patch_bkpt.py` untuk breakpoints),
  sehingga guest bisa melanjut ke blok berikutnya tanpa berhenti.
  Catatan: APK harus dibuild ulang dengan perubahan ini untuk efektif.
- Build run 47525369086 SUKSES (entry fix + English). APK di
  `/sdcard/Download/UnchartedPort-latest.apk` (tanpa ldc fix yet).
- Build selanjutnya (pending): kembalikan `android_main.cpp` perubahan
  `ldc` skip, rebuild APK lewat Gradle + Android SDK, uji guest melanjut
  lewat `ldc` ke blocker selanjutnya.

### Hasil build terakhir

- APK FINAL (16 KB page alignment, terverifikasi `PT_LOAD` align 0x4000):
  `/sdcard/Download/UnchartedPort-v1.1.0-final.apk` (291 MB, arm64-v8a)
- APK UI terbaru (salin log, github kanan atas, versi bawah tengah):
  `/sdcard/Download/UnchartedPort-v1.1.0-ui-final.apk`
- `.so` game: 284,6 MB, debug-signed valid
- APK lama (gen V1, dual-ABI): 110 MB di `/sdcard/Download/UnchartedPort-v1.1.0-2.apk`

### Catatan

- Token GitHub dan file lisensi TIDAK boleh masuk repo.
- Sandbox build privat dipakai agar kode game tidak pernah publik.
