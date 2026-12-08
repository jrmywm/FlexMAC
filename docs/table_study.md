# Table cost, a W8A5 baseline, and held-out fallback rates

## Questions

1. How much of each engine's area and clock period is the frozen constant
   tables (weights, biases, residual ranges, thresholds), and do the earlier
   conclusions survive when those tables are excluded?
2. The raw digits pixels take only 17 values. Is INT8 activation precision
   needed at all, or does an exact 5-bit activation with the frozen INT8
   weights (W8A5) do as well for less hardware?
3. Do the adaptive engines' fallback rates and latencies, so far reported on
   training/calibration images only, hold on the 360 held-out test images?

## Summary

- **W8A5 is the best measured engine.** It makes the same decision as INT8 on
  all 1,797 images (345/360 on test, equal to float and INT8). Its four-lane
  engine is **10.0% smaller and 3.8% faster than four-lane INT8** (32,290 vs
  35,892 um2; 2.779 vs 2.888 us mean latency) on the identical 234-cycle schedule.
- **The adaptive conclusions survive without the tables.** Excluding every table,
  the conditioned adaptive engine's remaining logic is still 2.1x the four-lane
  INT8 logic and still runs at about 18 ns. Compact refinement's logic is 1.21x.
- **Tables are 13-20% of the fixed and compact engines, 61% of adaptive.** They
  add 0.5-1.2 ns to the INT8 engines' periods, but no engine meets the 10 ns
  mapping target even without them.
- **Constant tables are the cheap implementation here.** Storing the same bits
  in writable flip-flops would cost at least 19-50x the constant-logic area. The
  adaptive residual table is 49x the size of the model's own weight storage. A
  programmable (non-frozen) model would make the adaptive scheme far more costly.
- **Held-out fallback is higher than reported.** The conditioned adaptive engine
  falls back on 18/360 test images (5.0%), versus 8/359 on calibration (2.2%)
  and 8/1,078 on training (0.7%). Its mean rises from 408.3 to 426.0 cycles.
  Compact refinement is stable: 65.6% refined, 338.2 mean cycles (calibration
  62.7%, 335.7). Both certificates stayed sound: no wrong decision on any image.

## Mapped results

Pinned SKY130 HD typical corner, ideal clock and wires, pre-layout. Periods are
directly tested setup-period brackets (0.05 ns resolution); latency is mean
no-gap cycles times that period. One mapping realization per design.

| Engine | Cell area (um2) | Period (ns) | Mean cycles, cal / test | Mean latency, cal / test (us) |
| --- | ---: | ---: | ---: | ---: |
| Two-lane INT8 | 30,613 | 11.1328 | 394 / 394 | 4.386 / 4.386 |
| Four-lane INT8 | 35,892 | 12.3438 | 234 / 234 | 2.888 / 2.888 |
| **Four-lane W8A5** | **32,290** | **11.8750** | 234 / 234 | **2.779 / 2.779** |
| Compact refinement | 46,984 | 11.4453 | 335.75 / 338.21 | 3.843 / 3.871 |
| Conditioned adaptive | 167,946 | 17.0312 | 408.26 / 426.00 | 6.953 / 7.255 |

The four existing full netlists are **bit-identical** (SHA-256) to the archived,
already gate-replayed CI netlists, so these rows reproduce the archived studies.
The W8A5 netlist passes full compiled gate replay of all 1,797 images and Icarus
four-state replay of the 359 calibration images, with exact decisions, cycles,
gaps, invalid-pixel handling, reset cancellation and output stalls.

## Table split

Each engine is mapped a second time with every constant-table module read as a
black box and converted into top-level ports (`expose -evert`). Table data then
arrives 20% of a period after the clock and addresses are due 20% before it, which
models a synchronous table with one cycle of read latency. This "external" netlist
is an area/timing model of the logic outside the tables; it is not functionally
replayed, and the RTL schedules are not changed for it.

| Engine | Full area | Without tables | Table logic | Share | Period full / without (ns) | Stored bits | Flip-flop storage lower bound (um2) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Two-lane INT8 | 30,613 | 25,053 | 5,560 | 18.2% | 11.13 / 10.59 | 5,280 | 105,701 |
| Four-lane INT8 | 35,892 | 31,180 | 4,712 | 13.1% | 12.34 / 11.17 | 5,280 | 105,701 |
| Four-lane W8A5 | 32,290 | 27,805 | 4,484 | 13.9% | 11.88 / 12.93 | 5,240 | 104,901 |
| Compact refinement | 46,984 | 37,670 | 9,314 | 19.8% | 11.45 / 11.29 | 8,730 | 174,768 |
| Conditioned adaptive | 167,946 | 65,358 | 102,588 | 61.1% | 17.03 / 17.93 | 257,610 | 5,157,146 |

How to read it:

- "Table logic" is full minus without-tables area. It includes optimization
  across the table boundary, so it is an attribution, not an isolated block.
- "Stored bits" counts used entries times the widest signed value in each table:
  INT8 weights 640x8, INT4 weights 640x4, thresholds 90x9, residual ranges
  9,600x26, biases 10 entries each. The flip-flop bound is bits x
  `sky130_fd_sc_hd__dfxtp_1` (20.02 um2), excluding read and write logic. It is
  what a writable (programmable) copy would cost at minimum. It is not an SRAM
  macro estimate.
- Periods without tables depend on the assumed 20% access budget. W8A5 and
  adaptive get *slower*: their critical path becomes table-data-in to register
  (slack 0.009 and 0.020 ns), meaning the constant ROM delivered data faster
  than the assumed table does. Treat the area split as the robust result and
  the period changes as sensitivity to the table interface.

## W8A5 definition

Activation `a = p - 8` in [-8, 8] is exact: the digits pixels are integers
0..16 and the model's normalization is `p/8 - 1 = (p-8)/8`. INT8 activations
round `127(p-8)/8` instead, so they carry no extra information. The frozen INT8
weights are reused unchanged. Only the bias is requantized for the 1/8 input
scale (`rint(b / ((1/8) * w8_scale))`). Nothing is trained, searched or
selected, and the test set is not consulted. Scores need 15 signed bits; the
engine keeps the 32-bit accumulator of the INT8 control so that only the
activation path and multipliers (5x8 instead of 8x8, no pixel quantizer)
differ. A narrower accumulator would save more, but that is not measured here.

| Test set (n=360) | Correct | Drop vs float (pp) |
| --- | ---: | ---: |
| Float | 345 | 0 |
| INT8 | 345 | 0 |
| W8A5 | 345 | 0 |
| INT4 | 341 | 1.11 |

W8A5 and INT8 agree on 1,078/1,078 training, 359/359 calibration and 360/360
test decisions. This is specific to a dataset whose inputs already have 17
levels. Inputs with more than five bits of real information would not get it
for free.

## Held-out certification

The certificates were derived from the frozen model alone. K=366 comes from the
quantization scales, and the only data-dependent choice (INT8 clipping fraction)
used calibration. The test images were previously used only to report
fixed-model accuracy, never to design or tune certification. Both frozen RTL
engines replay all 360 test images and reproduce the offline prediction exactly.
The frozen testbenches run unchanged from staged fixture folders
(`build/heldout/`).

| Split | Images | Conditioned adaptive fallbacks | Mean cycles | Compact refined | Mean exact classes | Mean cycles |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Training | 1,078 | 8 (0.7%) | 398.75 | 622 (57.7%) | 2.04 | 326.03 |
| Calibration | 359 | 8 (2.2%) | 408.26 | 225 (62.7%) | 2.32 | 335.75 |
| **Test** | **360** | **18 (5.0%)** | **426.00** | **236 (65.6%)** | **2.38** | **338.21** |

The rise in adaptive fallbacks from training to calibration to test is the
pattern expected when the conditioned bounds are tightest on familiar inputs. On
these counts it is suggestive, not conclusive (18/360 vs 8/359; two-sided Fisher
exact p = 0.070, scipy 1.13.1). It does not change any ranking: four-lane fixed
engines are faster on every image.

## Reproduce

```text
docker build -t flexmac-eda -f eda/Dockerfile .
docker run --rm -v "$PWD:/work" -v flexmac-tools:/work/.tools flexmac-eda bash scripts/build_timing_tools.sh
docker run --rm -v "$PWD:/work" flexmac-eda python scripts/check_w8a5_heldout.py
docker run --rm -v "$PWD:/work" -v flexmac-tools:/work/.tools -e STA=/work/.tools/OpenSTA/build/sta \
    flexmac-eda python scripts/map_table_study.py
```

The image uses the same Ubuntu 24.04 apt tools as CI (Yosys 0.33, Icarus 12.0,
Verilator 5.020) and the pinned OpenSTA/CUDD commits. `.github/workflows/table-study.yml`
runs the same flow on GitHub and fails if the committed study outputs are not
reproduced exactly. Evidence: `docs/data/table_study/` (results, Yosys scripts,
cell counts, pass-period STA reports, gzipped netlists, W8A5 gate-replay CSVs)
and `docs/data/w8a5_heldout/` (model study and RTL held-out replay summary).

## Limits

Pre-layout, one typical corner, ideal clock and wires, one mapping realization
per design, no power. The table-external variants are models, not verified
designs. W8A5's result is tied to this dataset's 17-level inputs. Held-out
counts are small: one image is 0.28 percentage points.
