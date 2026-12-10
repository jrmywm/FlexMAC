#!/usr/bin/env bash
# Rebuild the two-lane INT8 waveform figure from scratch:
# compile the one-image dump bench, run it, strip the non-deterministic $date line
# from the VCD, then render docs/figures/int8x2_waveform.{svg,png}.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build docs/figures/wave
sources=(rtl/flexmac_product.v rtl/flexmac_baselines.v rtl/flexmac_int8x2.v rtl/digits_model_rom.v
    rtl/digits_residual_rom.v rtl/digits_pixel_quantizer.v rtl/flexmac_adaptive.v)
iverilog -g2012 -s tb_wave_int8x2 -o build/wave_int8x2.vvp "${sources[@]}" docs/figures/wave/tb_wave_int8x2.v
vvp build/wave_int8x2.vvp | tee build/wave_int8x2.log
grep -q '^PASS one-image dump' build/wave_int8x2.log
# The VCD header carries a wall-clock $date; drop it so the file hash is reproducible.
sed -i '/^\$date$/,/^\$end$/d' docs/figures/wave/int8x2_one_image.vcd
python3 scripts/draw_waveform.py docs/figures/wave/int8x2_one_image.vcd \
    --svg docs/figures/int8x2_waveform.svg --png docs/figures/int8x2_waveform.png
sha256sum docs/figures/wave/int8x2_one_image.vcd
