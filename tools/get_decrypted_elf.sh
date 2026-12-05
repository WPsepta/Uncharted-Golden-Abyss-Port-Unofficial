#!/usr/bin/env bash
# tools/get_decrypted_elf.sh — pipeline lokal: dump milik sendiri -> ELF terdekripsi.
#
# HANYA untuk dump MILIK ANDA SENDIRI. Script ini tidak mengunduh atau
# membagikan konten game; semua input berasal dari dump di perangkat Anda.
#
# Pemakaian:
#   tools/get_decrypted_elf.sh <app_dir> <work.bin> [out_dir]
#
#   <app_dir>  folder aplikasi hasil dump, mis.
#              /sdcard/Download/UnchartedGoldenAbyss/app/PCSA00029
#   <work.bin> file lisensi NPDRM (sce_sys/package/work.bin). 16 byte
#              klicensee dibaca dari offset 0x50.
#   [out_dir]  default: /tmp/opencode/uga-dec
#
# Kebutuhan (jalankan di lingkungan dengan alat-alat ini):
#   psvpfsparser  - https://github.com/motoharu-gosuto/psvpfstools (build sendiri)
#   psvdec        - https://github.com/rreha/psvdec (untuk dekripsi NPDRM SELF)
#   python3 + pycryptodome (dipakai psvdec)
#
# Langkah:
#   1. psvpfsparser  : buka lapisan filesystem PFS (butuh klicensee + F00D
#                      service publik untuk mengenkripsi kunci sekali jalan)
#   2. psvdec self2elf : buka bungkus SELF NPDRM -> ELF
#   3. verify_main_elf : pastikan itu executable utama Uncharted
#   4. recomp2        : coverage report image asli
set -euo pipefail

APP_DIR="${1:?usage: $0 <app_dir> <work.bin> [out_dir]}"
WORK_BIN="${2:?usage: $0 <app_dir> <work.bin> [out_dir]}"
OUT_DIR="${3:-/tmp/opencode/uga-dec}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
F00D_URL="${F00D_URL:-http://cma.henkaku.xyz}"

PSVPFSPARSER="${PSVPFSPARSER:-$(command -v psvpfsparser || true)}"
PSVDEC_SELF2ELF="${PSVDEC_SELF2ELF:-}"
ELF_OUT="${ELF_OUT:-/tmp/opencode/uncharted_decrypted.elf}"

if [ ! -f "$APP_DIR/sce_pfs/files.db" ]; then
    echo "error: $APP_DIR tidak terlihat seperti dump aplikasi (sce_pfs/files.db tidak ada)" >&2
    exit 1
fi
if [ ! -f "$WORK_BIN" ]; then
    echo "error: work.bin tidak ditemukan: $WORK_BIN" >&2
    exit 1
fi

# klicensee = 16 byte di offset 0x50 work.bin (format SceRIF).
KLICENSEE=$(python3 - "$WORK_BIN" <<'PY'
import sys
data = open(sys.argv[1], "rb").read()
if len(data) < 0x60:
    sys.exit("work.bin terlalu kecil")
print(data[0x50:0x60].hex())
PY
)
echo "[1/4] klicensee dari work.bin: $KLICENSEE"

# --- 1. dekripsi filesystem PFS --------------------------------------------
if [ -n "$PSVPFSPARSER" ] && [ -x "$PSVPFSPARSER" ]; then
    echo "[2/4] psvpfsparser: $APP_DIR -> $OUT_DIR"
    rm -rf "$OUT_DIR"
    "$PSVPFSPARSER" -i "$APP_DIR" -o "$OUT_DIR" -k "$KLICENSEE" -f "$F00D_URL"
else
    echo "[2/4] SKIP: psvpfsparser tidak ditemukan (set PSVPFSPARSER=/path/ke/psvpfsparser)."
    echo "      Build: https://github.com/motoharu-gosuto/psvpfstools"
    exit 3
fi

# --- 2. buka bungkus SELF NPDRM -> ELF -------------------------------------
MAIN_SELF="$OUT_DIR/uncharted.self"
[ -f "$MAIN_SELF" ] || MAIN_SELF="$OUT_DIR/eboot.bin"
if [ -n "$PSVDEC_SELF2ELF" ] && [ -f "$PSVDEC_SELF2ELF" ]; then
    echo "[3/4] psvdec self2elf: $MAIN_SELF -> $ELF_OUT"
    python3 "$PSVDEC_SELF2ELF" -i "$MAIN_SELF" -o "$ELF_OUT" -k "$WORK_BIN"
else
    echo "[3/4] Coba self2elf.py milik repo (hanya bila SELF sudah tidak terenkripsi):"
    if python3 "$ROOT/tools/recompiler_v2/self2elf.py" "$MAIN_SELF" -o "$ELF_OUT"; then
        :
    else
        echo "      SELF masih NPDRM-terenkripsi. Butuh psvdec:"
        echo "      PSVDEC_SELF2ELF=/path/psvdec/util/self2elf.py $0 ..."
        exit 4
    fi
fi

# --- 3. verifikasi executable utama ----------------------------------------
echo "[4/4] verifikasi + coverage"
python3 "$ROOT/tools/recompiler_v2/verify_main_elf.py" "$ELF_OUT" \
    --stub-map "$ROOT/tools/stub_nid_map.inc" || exit 5

ENTRY=$(python3 - "$ELF_OUT" <<'PY'
import struct, sys
data = open(sys.argv[1], "rb").read()
# module_start: NID 0x935CD196 -> cari value Thumb di sekitarnya
needle = struct.pack("<I", 0x935CD196)
i = data.find(needle)
best = 0
while i >= 0:
    for delta in (4, -4):
        p = i + delta
        if 0 <= p <= len(data) - 4:
            v = struct.unpack_from("<I", data, p)[0]
            if 0x81000000 <= v < 0x81800000:
                best = best or v
    i = data.find(needle, i + 4)
print(f"0x{best:x}" if best else "")
PY
)
echo "module_start terdeteksi: ${ENTRY:-tidak ditemukan}"
GEN_DIR="${GEN_DIR:-/tmp/opencode/uga-real-gen}"
if [ -n "$ENTRY" ]; then
    python3 "$ROOT/tools/recompiler_v2/recomp2.py" --elf "$ELF_OUT" --out "$GEN_DIR" \
        --entry "$ENTRY" --force-thumb
else
    python3 "$ROOT/tools/recompiler_v2/recomp2.py" --elf "$ELF_OUT" --out "$GEN_DIR" --force-thumb
fi
echo
echo "Selesai. ELF: $ELF_OUT  Coverage: $GEN_DIR/coverage.json"
