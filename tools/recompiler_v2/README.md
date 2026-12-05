# recompiler_v2

ARMv7 / Thumb-2 static recompiler front-end for the Uncharted: Golden Abyss
native port. Emits the `rc::` block ABI consumed by the runtime in
`recomp.h` / `recomp.cpp`.

## Why a second recompiler

The first generator (`tools/recompiler.py` + `tools/patch_*.py`) produced
~4.17M instructions of which **69.7% were `invalid`** (`RC_UNIMPL`), and 14.9%
of all direct branch targets landed exactly on those invalid instructions.
That is why the guest could never get through init: it was executing a holey
image. patching individual blocks could not fix that.

## Design

1. **Capstone** does all instruction decoding (full Thumb-2 + NEON + VFP).
2. **Recursive descent** from the ELF entry point, every `STT_FUNC` symbol and
   every direct branch target. Data is never linearly swept as code.
3. **IT-block tracking**: Capstone decodes one instruction at a time and
   reports AL for IT-block members, so the predicate is tracked explicitly
   (first instruction of an IT block is always "then").
4. **Function-pointer discovery**: words anywhere in the image that point into
   `SHF_EXECINSTR` sections are added as roots until a fixpoint is reached.
5. **One block per instruction**, exact-address dispatch: a branch to any
   decoded instruction always resolves.
6. Every instruction class that is not lowered emits `RC_UNIMPL` and is
   counted in `coverage.json` - nothing fails silently.

## Usage

```bash
python3 recomp2.py --elf <decrypted.elf> --out <dir> [--force-thumb]
```

Outputs `<dir>/gen/recompiled_partNNN.cpp`, `recompiled_parts.cpp` and
`coverage.json`. Exit code 0 means every direct branch target resolved.

## Verification

`selftest/` contains differential tests against `qemu-arm`, which acts as the
ground-truth ARM implementation:

* `difftest.sh <t>` - compares register state after *every instruction*
  (trace vs trace) for integer/control-flow programs.
* `vfptest.sh <t>` - runs VFP/NEON programs in both worlds and compares the
  result words the guest writes to memory.
* `t_miniz` - a real 6.5k-instruction program (miniz deflate + inflate)
  recompiled and executed; compressed length, decompressed data and hash all
  match qemu.
* `schedtest.sh <t>` - runs a guest program on the thread scheduler
  (`runtime/rc_sched.cpp`) and checks the expected values. Not compared to
  qemu: qemu turns `svc` into real Linux syscalls instead of our HLE.
* `run_all_tests.sh` - the whole suite.

Current status: all tests pass (integer, 64-bit, div, switch/`tbb`, IT blocks,
VFP f32/f64, NEON lane ops + f32 arithmetic, ldrd/strd, ldm/stm, exclusives,
miniz, guest threads with mutex/semaphore).

Setelah diterapkan ke `uncharted_decrypted.elf` milik sendiri (lihat
`STATUS.md`), hasil pada image game asli:

| Metrik | Hasil |
|---|---|
| Instruksi ditemukan | 2.286.207 |
| Fungsi | 18.991 |
| Target cabang langsung tak terpecahkan | 12 dari 170.166 |
| Tabel `tbb/tbh` ter-resolve | 470 |
| Situs pemanggilan tak langsung | 53.045 |
| Instruksi belum di-lower | 4.947 (0,22%) |
| Instruksi approximate | 2.789 |

## Guest thread scheduler (`runtime/rc_sched.cpp`)

One host `std::thread` per guest thread, each with its own `Cpu` register file
over the shared guest memory window - guest code still runs as natively
compiled blocks. Provides `sceKernelCreateThread` / `StartThread` /
`ExitThread` / `DelayThread`, mutexes, semaphores, event flags and the
`GetThreadId` query through the same HLE table the game imports
(`--hle-sched` wires the table). Four of the game's 15 imported SceThreadmgr
NIDs are still unidentified; they are logged when called.

## Known limitations

* ARM state is supported by the decoder but the game image is Thumb-2.
* NEON coverage is the common subset used by the game histogram; unknown
  instructions are reported in `coverage.json` rather than miscompiled.
* `mrc/mcr p15` (TPIDRURW etc.) is approximated until per-thread TLS is
  wired into the scheduler.
* The scheduler is cooperative at the HLE boundary (blocking calls block the
  host thread); there is no preemption between guest instructions yet.
