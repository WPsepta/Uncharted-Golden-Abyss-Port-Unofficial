# HANDOFF - Uncharted: Golden Abyss native Android port

Baca file ini dulu di awal sesi. Jangan bergantung pada percakapan lama.

## Ringkas proyek
- Port tidak resmi PS Vita -> Android native (aarch64). Game di-static-recompile
  dari ELF ARM/Thumb menjadi C++ (recomp.cpp + gen/recompiled_part*.cpp), lalu
  library sistem Vita diganti HLE (stub) di runtime. BUKAN emulator.
- Game: PCSA00029. ELF terdekripsi: /tmp/opencode/uncharted_decrypted.elf
  (base 0x81000000, segmen data 0x818ff000).
- Prinsip roadmap: item dianggap selesai hanya bila ada bukti (test host,
  selftest, atau log device).

## Lokasi penting
| Path | Isi |
|---|---|
| /root/uncharted-port | repo publik: launcher Java, app, tools, docs |
| /tmp/opencode/uga-priv | working tree privat: source, gen/, tools patch, docs, ROADMAP.md |
| /tmp/opencode/uga-dec/game | data game terdekripsi (bsvsh.bin, bspsh.bin, gamedata.bin) |
| /sdcard/Download/UnchartedGoldenAbyss | folder aset yang dipilih aplikasi |
| /sdcard/Download/uncharted_decrypted.elf | ELF di storage HP |
| /tmp/opencode/SHADER_INVESTIGATION.md | catatan investigasi shader/Gate A (bukti detail) |
| /tmp/opencode/uga-priv/ROADMAP.md | roadmap fase A-E + posisi sekarang |
| /root/graphify-out/graph.json | knowledge graph proyek (Graphify) |
| /root/.agents/skills | skill agent terpasang |

## CHECKPOINT 2026-12-16 (token-limit save — baca ini + graphify notes dulu)
Detail ringkas: `/root/graphify-out/handoff-notes.md`; roadmap kanonik:
`/tmp/opencode/uga-priv/ROADMAP.md`. Working tree privat **belum commit/push**
(GitHub ditunda instruksi user) @ b091105 + edit di `tools/usse_glsl.py`,
`docs/SHADER_GLSL.md`, `ROADMAP.md`.
- **Slice 3f/3g + koreksi label NID (2026-12-16, lanjutan sesi):**
  - 3f terverifikasi device: `[POOL_PROBE] scan done hits=0` (pola indeks eksak
    0,1,2,0,2,3 / 0,1,2,2,1,0 tidak ada di seluruh window guest).
  - Tidak ada satu pun akses CPU (read/write) ke rentang pool 0x68xxxx /
    0x0368xxxx di log `mem tolerate` sepanjang run.
  - 3g (commit privat `437c526`, build 49730419575): scan digeneralisasi
    (basis indeks arbitrer: 6 nilai u16 dalam window 4 nilai, >=4 distinct)
    pada record #1 dan #17 + dump pointer resource mesh. Hasil: satu-satunya
    hit = tabel statis ELF `va=0x8187e59c` (idx 4,1,3,3,1,2); mesh+0x24 =
    header resource (bukan vertex data); #1 dan #17 identik -> tidak ada data
    ditulis di antara draw.
  - **Koreksi label NID**: `SceIofilemgr#10` (0x4373b548) = `__aeabi_idiv0`;
    NID "SceSysmodule#N" di loop pasca-46 dtk = fungsi SceGxm yang SUDAH
    terdaftar di kApis (SetUniformDataF, SetVertexProgram, Draw, ReserveUB,
    SetVertexStream, ...). Log `STUB_HLE` hanya log per-call trampoline, bukan
    bukti fungsi hilang. Loop ~1346 draw cycle itu = render loop GXM normal,
    **bukan** stall IO.
  - Root data mesh tetap: pool Gfx berbasis offset (base CPU tidak ada), data
    tidak pernah ditulis CPU. Probe berikut: `[MESH_WATCH]`
    (tools/patch_mesh_watch.py, commit privat `065ffb5`, CI publik `43b0d88`)
    memicu pada store vtable/tag/konstanta pool lalu menonton field objek mesh
    sejak konstruksi.
  - **Akar data mesh ditemukan (MESH_STORE_WATCH run):** saat init mesh
    (28,6 dtk) game MENYALIN vertex+indeks ke pool GPU lewat HLE memcpy, tapi
    dibuang: `[HLE] memcpy skipped dst=0x00680000/0x00680040/0x00680080`
    (src stack `0x8efffdf4..`, n=0x40/0x40/0xc). Vertex data memang ada.
  - Perbaikan **POOL_SHADOW** (`tools/patch_pool_shadow.py`): shadow 128 MiB
    untuk alamat pool rendah `[0, 0x8000000)` + routing `hle_memcpy/memset/
    memmove`; consumer M3 (`guest_ptr`) membaca stream/indeks dari shadow
    (`extern "C" rc_pool_low/rc_pool_shadow_base`).
  - **GATE B LULUS (build 49746418773):** device log
    `[POOL_SHADOW] memcpy dst=0x00680000/0x00680040/0x00680080` (data mesh
    tersimpan) dan `m3_consumer.log`: `attrib a_iPosition ... addr=0x680040 OK`,
    `DRAW #1..8 prim=0x0 count=6 vcount=4 indexed=1 err=0x0`, pair
    `70233ce7/74ae4055 LINK OK`. Satu draw dari data game dikirim ke GL tanpa
    error.
  - **B4 slice 5a device (build 49760318035):** render target GXM -> FBO.
    DrawRecord membawa rt_key/w/h, color surface (flags/w/h/stride/data/fmt),
    depth surface, dan viewport; consumer membuat FBO per `cs_data`
    (720x408, `status=0x8cd5` COMPLETE), bind saat draw, `glReadPixels`
    center/corner = 0,0,0,0 yang SESUAI output shader clear
    `int_render_scr_clear_gbuffer` (FP tanpa parameter hanya menulis 0),
    lalu blit debug ke layar 1525x720. 1569 scene-end ter-log, semua GL err 0.
    Sisa B4: readback FBO -> surface (untuk sampling RT), tekstur fragment,
    viewport dari nilai game, cap 8 draw.
  - **CDRAM dimodelkan (2026-12-16, build 49774737040):** log GXM menunjukkan
    game memanggil `sceGxmMapMemory base=0x00000000 size=0x80000`,
    `base=0x00000000 size=0x1100000`, dan `base=0x00080000 size=0x600000`
    (0x80000+0x600000 = 0x680000 = VA mesh). Jadi pool diakses CPU dengan
    alamat CDRAM 0-based - bukan sekadar salah translasi. `tools/patch_cdram.py`
    (menggantikan POOL_SHADOW) memodelkan CDRAM 128 MiB di `[0, 0x8000000)`
    sebagai bagian model memori: `in_range` menerima `rc_cdram_range`,
    `Cpu::host_ptr` memilih backing (main RAM / CDRAM), semua accessor +
    copy + HLE memcpy/memset/memmove melewatinya (`extern "C"`).
    Device: boot/draw normal (`err=0x0`, `vcount=4`), readback per-RT aman.
  - **Slice 8 reuse program (build 49791753701):** probe `[SYNTH] reach`
    membuktikan renderer selalu memakai objek shader yang sama; record `vp=0`
    berasal dari jalur precomputed (state di-init sebelum program ada), lalu
    program terakhir di-reuse (dilog `[M3_REUSE]`, heuristik). Device: 128
    draw (cap) semua `err=0x0`, RT masih 0 (shader clear).
  - **Slice 7 tekstur fragment (build 49782741528):** sampler GLSL membawa
    resource index (`tex8_g_tColorBuffer`), DrawRecord += `tex[16][4]`,
    consumer upload (swap B/R ARGB8888) + bind unit, dan surface yang alias
    render target memakai salinan CPU RT. Device: `tex#4 slot=0
    addr=0xa9fec0 720x408 rt=1` (alias RT berhasil); belum ada shader
    ber-sampler yang berjalan di alur boot ini.
- **Fase B translator SELESAI & tervalidasi offline**: glslangValidator
  858/858 mode `prim` + `all` (`/tmp/opencode/validate_bake.py`,
  `/tmp/opencode/validate_all.py`). FPCONSTANT F32+F16 di-bake Vita3K
  `load()` (indeks=operand num, bank per nilai swizzle). SA literal
  (container 16 else 19; game selalu 19) + default UB container-14
  dideklarasikan/disalin ke SA. LDR Vita3K `vldst`: base SA = cont19 +
  `ldst_base_offset`, nilai `(host<<28)+base_value` sbg uintBitsToFloat,
  addr = src0+src1'+src2 (+4 bila !moe_expand), host=(addr>>28)&15 ke
  `uga_buf[960]` (15 slot×64 vec4); 837 LDR semua F32/imm.
- **Predicate/control-flow SELESAI** mengikuti analyzer Vita3K
  `get_predicate`: guard eksekusi generik di `translate()`
  (`analyzer_predicate`, skipinv diabaikan seperti referensi), `p[4]` init
  false. Survei 858 entry: hanya 60 instr berpredikat (BR 9 forward !P0,
  VMOV 32, VTST 18), semua baca didahului VTST. Backward BR/loop tidak ada
  di game (tetap Unsupported bila muncul).
- **M3 slice 2 SELESAI offline (2026-12-16), belum device**: producer
  `tools/patch_draw_queue.py` diperkaya (resolve handle→GXP via
  `reg_find(s_shader_programs)`, reverse bank-hash scan HANYA bila
  `[BANK_MAP]` sudah terpatch — cek patch-time agar tetap compile tanpa
  tabel `g_bank_*`, snapshot default-UB 96 f32 VP/FP, export kata
  `rc_m3_pop_words` 225 kata). Consumer baru
  `tools/patch_m3_consumer.py` (drain di `render_loop` setelah clear,
  log 20 record pertama, compile+link per pasangan `(vp_hash,fp_hash)`
  dari `glsl_test/v_%08x.glsl`+`f_%08x.glsl`, dump uniform aktif, isi
  `uga_buf` slot0 dari UB VP + `u_*` sekuensial = hipotesis, TANPA draw).
  Generator `tools/make_all_glsl.py` menghasilkan 858 file di
  `/tmp/opencode/glsl_all`, glslangValidator 858/858 OK. `uga_global` masih 0.
- **M3 slice 3 SELESAI offline (2026-12-16), Gate B menunggu device**:
  producer diperbaiki — `impl_set_vertex_stream` lama menyimpan argumen
  FORMAT (a2) sebagai pointer data (a3); kini `streams[]`=data,
  `stream_fmt[]`=format. DrawRecord +`stream_fmt[16]`, deskriptor atribut
  VP dari tabel parameter GXP (kategori 0: hash nama FNV-1a, type,
  components, res, semantic, semantic_index; maks 8); export 290 kata.
  Consumer `try_draw` (maks 8 percobaan): VAO per program, upload stream
  tamu (hipotesis v1: ordinal atribut = indeks stream, packed F32) +
  index buffer, `glDrawArrays/Elements`, log `err=` glGetError.
  Validasi offline: apply berurutan (dengan/tanpa BANK_MAP) OK, syntax
  consumer OK (stub), brace balance OK. Hipotesis device: record pertama
  `attr>0`, `DRAW #n err=0x0`; bila visuals salah, perbaiki binding dari
  log `attrib ... fmt=` + dump uniform. Risiko: game mungkin hanya pakai
  precomputed draw (belum di-hook ke ring) — terlihat dari `draw#` log.
- **Gate B prep (2026-12-16): device siap, BLOCKED token GitHub mati**
  (401; detail + rencana wiring CI di graphify notes). 858 GLSL hash-named
  sudah di `/sdcard/.../glsl_test/`, Shizuku hidup, app terpasang. Lanjut
  begitu token baru masuk: wiring workflow publik → push → dispatch build
  → siklus device → analisis log `M3_CONSUMER`.
- **Gate B run 1+2 (2026-12-16): producer hidup, 3 bug diperbaiki (slice 3b)**
  Token baru masuk; secret publik `PRIVATE_REPO_TOKEN` diperbarui; wiring CI
  publik+privat selesai; build publik sukses. Run 1 (logcat): producer push
  18 draw/46 dtk guest (`[DRAW_QUEUE] head=18 tail=15`), consumer pop >=15,
  tapi semua baris M3_CONSUMER hilang tertimpa banjir RC_LOG logcat
  (~28 MB/mnt) -> `clog()` kini append `<asset>/m3_consumer.log`. Run 2
  (file log): 20 record pertama = pola 1-dari-4 lengkap (vp/fp handle,
  gxp valid, attr=1, ub 256 B, count=6, prim=0) + 3 tanpa program;
  SEMUA hash=0 dan stream0=0. Akar: (a) BANK_SCAN salah rumus — yang benar
  `dat + (offs-doff) + 0x18`; (b) game submit utama via precomputed object
  (`impl_draw_precomputed` belum push; stream di `PD_STREAM_DATA`);
  (c) mapping primitif consumer salah urutan vs VitaSDK.
  Slice 3b offline SELESAI + tervalidasi host-compile (dengan/tanpa
  BANK_MAP): scan diperbaiki, `impl_draw_precomputed` push record,
  Context catat state precomp terpasang + fallback program/UB di helper
  bersama `rc_m3_enrich`, prim consumer = enum VitaSDK. Catatan device:
  install via stream stdin ke `/data/local/tmp` lalu `pm install -r`
  (system_server tak bisa baca path FUSE /sdcard). Setelah ~46 dtk guest
  game macet di loop stub IO (SceIofilemgr) — Fase A, bukan M3; 18 draw
  awal cukup untuk Gate B. Siklus: build run 49698034034 -> run device
  -> cek `m3_consumer.log` untuk `LINK OK` + `DRAW #n err=0x0`.
- **Gate B run 3+4 + slice 3d (2026-12-16): hash benar, LINK OK; stream/index
  adalah GPU pool VA — probe translasi menyusul (build 49709269972)**
  Run 3: hash nonzero, pair `70233ce7/74ae4055` LINK OK di device, tapi
  semua draw skip "index buf invalid". Run 4 (instrumentasi nilai): record
  terbentuk `idata=0x680080`, `fmt0=0x680040`, stream0=0 — slice-3 "fix"
  ternyata SALAH: VitaSDK membuktikan `sceGxmSetVertexStream` hanya 3-arg
  (context,index,streamData), jadi a2 memang pointer data; nilai r3 (0/1)
  yang disimpan slice 3 ke `streams[]` dan divalidasi -> selalu 0/ditolak.
  Log register device: stream=`0x00680040`, index=`0x680080` = mesh-pool
  GPU VA (base `0x00680000`; rantai Fase A di HANDOFF baris mesh-pool:
  mesh obj f04=0x00680000, DRAW_STATE f04/f10=0x00680080). Probe
  `[MESH_STATE]` yang sudah ada: gfx=0x8a4b74f0, gf0c=0 (memblock base
  tak ter-set), gf3a0=0x80000, gf3a4=0x600000, gf3a8=0x400000. `impl_draw`
  versi patch_gxm_hle sudah menerima pool-offset index (`<0x10000000`),
  tapi `impl_set_vertex_stream` masih menolak -> stream tak pernah simpan.
  Slice 3d (commit privat 09f018d, validasi offline 2 urutan patch + host
  g++ OK): simpan streamData mentah tanpa tolak in_range, stream_fmt=0;
  probe terbatas `[POOL_PROBE]` di `rc_m3_enrich` — dump kandidat CPU =
  mapping.base + (gpu-guess) untuk guess {0x680000, 0} atas semua
  s_mappings + daftar s_hle_blocks + log registrasi `mapreg` di
  map_common. Hipotesis: tepat satu kandidat berisi float quad di +0x40
  dan indeks u16 (0,1,2,0,2,3) di +0x80 -> dari situ turunkan rumus
  gpu_base->cpu_base, implementasikan translasi di producer (slice 3e),
  lalu consumer bisa upload + DRAW #n err=0x0. Siklus device: baseline
  recomp.log -> Start -> tunggu ~2 mnt -> tarik region POOL_PROBE via
  run-as tail -> Home.
- Jangan ulang: GitHub sync/build ditunda sampai user bilang lanjut.

## Status per 2026-12-13 (historis, di bawah checkpoint di atas)
### Fase A - Gate A BELUM lolos
- A1 kontrol-alur next_pc/LR: selesai. Boot stabil di device.
- GXM init tercapai (~26 s). Bank shader HG2 terparse sukses di device
  (r1=0 di 0x8107fcd2 -> 0x8107fcda). Registry tipe shader lookup + insert
  berjalan ([obj+0x18] = record).
- TAPI: ShaderPatcherRegisterProgram / CreateVertexProgram / CreateFragmentProgram = 0.
  Game menggambar 183x dengan program NULL.
- Rantai loader: dispatcher [record+8] = 0x8136095c tidak punya pemanggil;
  slot [record+8] 0 read (statis + runtime). Kedua callsite RegisterProgram
  hanya di bawah loader 0x8135ac1f/0x8135acad (terverifikasi).
- Thread: mesin thread bekerja. StreamManager SUDAH DISELESAIKAN sebagai lead:
  setter [mgr+0x14] 0x8136b800 tidak dapat dipanggil (0 caller BL/BLX,
  0 pointer literal di seluruh ELF, 0 adr, dan gen tidak punya blok di gap
  0x8136b754..0x8136b85c). Getter/init kedua/singleton juga 0 pemanggil.
  Pada run 10 menit dengan gate DIPAKSA (build 49108878511), producer
  0x8136bfc4 dan kick 0x8136bc94 berjalan tetapi cond 0x8ad04470 tidak pernah
  di-signal dan RegisterProgram tetap 0. StreamManager = dead code, bukan
  penyebab Gate A.
- Misteri [mgr+0x6c]=1 terjawab: SHADER_FORCE menulis r14=1 di 0x8136b678 lalu
  0x8136b6cc menyimpan lr ke +0x6c. Artefak eksperimen, bukan state game.
- Invoker 0x8135fc76 hanya menerima objek font 0x88b49ee8 (tag 0x819005e0
  "font", f18=0); objek bertag vshd/pshd tidak pernah sampai ke invoker.

### Fase B - berjalan
- Translator USSE->GLSL (tools/usse_glsl.py): 429/429 bsvsh + 429/429 bspsh
  compile bersih di glslangValidator DAN di driver GLES asli HP
  (total=858 OK=858 FAIL=0). SMP2D/SMP3D -> texture() terverifikasi.
- App merender preview .bstex dengan program shader game asli
  (render.vert/frag.glsl dari <asset_dir>/glsl_test; entry 101 gradient UV,
  entry 4 hijau). Semantik constant bank/global/LDR masih placeholder.

### Fase C/D/E
Belum mulai.

## Aturan operasional wajib (dipakai sejak 3 sesi lalu)
1. **Build APK hanya lewat GitHub Actions**, jangan build di HP.
   - Repo publik: WPsepta/Uncharted-Golden-Abyss-Port-Unofficial
     (workflow: "Build UGA v2 APK (runner publik, sumber privat)").
   - Sumber privat: WPsepta/uga-private-build. JANGAN jadikan publik
     (berisi source_code.zip game).
2. **Siklus uji HP**: install APK -> izinkan akses semua file
   (appops MANAGE_EXTERNAL_STORAGE allow) -> buka aplikasi -> klik Start ->
   tunggu (10 menit, atau sesuai kebutuhan; jangan kaku) -> tarik log ->
   tekan Home -> hapus artifact/APK di /tmp/opencode.
3. Akses HP lewat **Shizuku + rish** (PATH /data/data/com.termux/files/usr/bin).
   Kalau "Server is not running", minta HP menyalakan Shizuku lagi.
4. `files/recomp.log` bersifat APPEND: catat ukuran sebelum run
   (`run-as ... stat -c %s`), tarik hanya bagian baru (`tail -c +offset+1`),
   kompres di device sebelum copy.
5. Tutup aplikasi dengan **Home**. Hindari `am force-stop` (bisa mematikan Termux).
6. Jangan pernah mempublikasikan: source_code.zip, gen/, recomp.cpp inti game,
   ELF terdekripsi, aset game, APK full.
7. Token/secret jangan ditulis ke file di workspace.
8. Log mentah besar boleh dihapus setelah dianalisis; temuan disimpan di
   SHADER_INVESTIGATION.md / ROADMAP.md.

## Cara pakai Graphify di sesi baru
- Graph ada di /root/graphify-out/graph.json (dibuat dari source proyek dan
  working tree, tanpa kode game generated).
- Contoh: `graphify query "shader loader dispatch" --graph /root/graphify-out/graph.json`
  atau `graphify def impl_patcher_create --graph /root/graphify-out/graph.json`.
- `graphify outline <file>`, `graphify callers <fn>`, `graphify god-nodes`.
- Skill /graphify juga terpasang untuk opencode.

## Langkah berikutnya (satu arah)
- Descriptor USSE ada di [obj+0x1c] (lihat SHADER_INVESTIGATION). Integrasi HLE
  yang disarankan: saat descriptor tersedia (finalize 0x81360c5e atau bank HG2),
  buat program GXM di HLE (translator USSE->GLSL + GL), isi [obj+0x28], sehingga
  renderer 0x812276ec menerima program nyata.
- Fase B translator sudah selesai (lihat CHECKPOINT 2026-12-16 di atas);
  sisa = M3 GL consumer (isi runtime `u_*`/`uga_buf`, drain DrawRecord),
  lalu Gate B satu draw nyata.
- Jalur game ke RegisterProgram tetap dead code; jangan kejar lagi tanpa
  bukti baru (dispatcher 0x8136095c tanpa cabang/literal).
- Sisa: widget NULL 0x813f2ae4 (HUD, ada risiko NULL-deref; bukan blocker
  shader), A2-A5 (blok hilang, variable import, PFS/Fios guest, relokasi).

## Metode kerja (wajib di sesi baru)
1. **Cari referensi dulu** sebelum probe: dokumentasi resmi, repo emulator/port
   lain (Vita3K, vita2hos, abyssport, psvgxp, icemesh/StringId), atau sumber
   game-engine yang relevan. Contoh yang berhasil: hash objek shader =
   StringId (CRC32 varian Naughty Dog) ditemukan dari repo icemesh/StringId.
2. Kalau tidak ada referensi, **turunkan dari prinsip** (mis. linearitas CRC32
   dipakai untuk memetakan h_obj -> entri bank tanpa tabel nama).
3. Setiap probe device harus punya hipotesis + hasil yang diharapkan. Tanpa
   itu, jangan dispatch build.
4. Prefer hasil yang bisa divalidasi offline (host test / hitungan statis)
   sebelum siklus build+run yang mahal.
5. **Kerjakan siklus otomatis**: build CI -> install -> buka app -> Start ->
   tunggu secukupnya -> tarik log -> Home -> analisis -> perbaikan -> ulangi,
   tanpa menunggu aba-aba pengguna. Berhenti hanya bila Shizuku mati, butuh
   kredensial baru, atau ada keputusan produk/arah.

## Jangan ulang tanpa bukti baru
- Memaksa gate StreamManager / mengejar 0x8136b800: sudah dibuktikan dead code
  dan tidak membuka Gate A (run 10 menit build 49108878511).
- HLE strtok + _Stoul realistis (memicu parse 420 s di 0x8106fxxx).
- Menambah durasi run tanpa perubahan probe (10/30/60 menit hasilnya sama).
- Menebak layout patcher lebih jauh (0xB8 sudah diuji, tidak mengubah Gate A).
- Memakai alamat ganjil untuk probe PC (next_pc selalu genap).

## PROBE BERIKUT (siap dieksekusi)
Rantai index buffer sudah lengkap:
  mesh pool -> 0x00680080 -> draw-state obj 0x8a597990 (+4, memcpy dari r6
  di 0x81230b0c) -> sceGxmDraw r3 di 0x8122776a -> HLE tolak.
Data terakhir: mesh obj=0x8a5974d0 (global 0x818fff04), f04=f10=0x00680000,
f30=0x6800; sumber memcpy = stack 0x8efffdf4 berisi 0x00680080
(= base + 0x80). Jadi yang kurang adalah BASE GUEST dari pool itu.
Probe berikut (kecil): di 0x81230b02 log juga [0x819052fc] +0xc (memblock
base) dan +0x3a0/+0x3a4 (pool base/size) untuk mencocokkan 0x00680000;
lalu translasikan alamat pool ke guest window seperti arena HG2
(0x81231280/0x812312b2) atau patch impl_draw agar menerima offset pool.
