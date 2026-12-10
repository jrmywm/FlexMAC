# Formal equivalence of the shared partial-product unit

## What was proved

`rtl/flexmac_product.v` (8-bit operands, `mode4` selects the mode) was checked
against a behavioral reference, `formal/equiv/ref_product.v`, with `mode_half`
as a free input. The check is an exhaustive proof over all 2^17 input
combinations (both modes), not simulation. Both methods agree:

- Yosys SAT on a miter (`miter -equiv -flatten -make_outputs`, `sat -verify -prove trigger 0`): PASS.
- ABC combinational equivalence (`cec`) on the two BLIF netlists: PASS.

The parameterized model `formal/equiv/shared_product.v` (W = 8) was also proved
equal to the real RTL, so the scaling experiment below starts from a model that
matches the unit.

A negative control, `shared_product` with the hl term shifted by H-1 instead of
H, is rejected by both methods (FAIL, with a counterexample). This shows the
miter is not vacuous.

## Scaling table

From `build/equivalence/results.csv` (`scripts/check_equivalence.sh`, run on the
2-core machine, limit 300 s per method and width):

| check | width | method | result | seconds |
| --- | ---: | --- | --- | ---: |
| shared_vs_ref | 8 | sat | PASS | 80.53 |
| shared_vs_ref | 8 | abc | PASS | 24.69 |
| shared_vs_ref | 12 | sat | TIMEOUT | 300.01 |
| shared_vs_ref | 12 | abc | TIMEOUT | 300.01 |
| shared_vs_ref | 16 | sat | NOT_RUN | |
| shared_vs_ref | 16 | abc | NOT_RUN | |
| shared_vs_ref | 20 | sat | NOT_RUN | |
| shared_vs_ref | 20 | abc | NOT_RUN | |
| shared_vs_ref | 24 | sat | NOT_RUN | |
| shared_vs_ref | 24 | abc | NOT_RUN | |
| shared_vs_ref | 32 | sat | NOT_RUN | |
| shared_vs_ref | 32 | abc | NOT_RUN | |

Real-unit and control rows (also in the CSV):

| check | width | method | result | seconds |
| --- | ---: | --- | --- | ---: |
| rtl_vs_ref | 8 | sat | PASS | 72.68 |
| rtl_vs_ref | 8 | abc | PASS | 24.80 |
| shared_vs_rtl | 8 | sat | PASS | 29.22 |
| shared_vs_rtl | 8 | abc | PASS | 0.04 |
| negative_bug_vs_ref | 8 | sat | FAIL | 0.43 |
| negative_bug_vs_ref | 8 | abc | FAIL | 0.05 |

NOT_RUN means the method was not started at that width because it had already
hit TIMEOUT at a smaller width. Seconds cover the solver process, including
Yosys startup and reading the BLIF; netlist elaboration (under 0.3 s per side)
is logged separately in `build/equivalence/netlist_times.txt`.

The SAT miter grows with width: 167,136 clauses at W = 8 and 340,961 at W = 12.

## Interpretation

The 8-bit unit is proved equivalent to its reference for every input and both
modes, by both SAT and ABC, in under 90 s per method. Equivalence of this
shift-and-add structure at W = 12 did not finish within 300 s by either method
on this machine. Multiplier equivalence is a known hard case for SAT-based
checking because the partial-product array is XOR-heavy, and the two sides
compute the same sum in different groupings. The scaling result therefore
stops at W = 12 and says nothing about W = 16 or above, which were not attempted
after the first timeout.

Both checks here use plain SAT on the bit-level miter. Methods aimed at this problem, such as
ABC's `dch` and `&cec` with internal-equivalence sweeping, or algebraic rewriting of the
arithmetic, were not tried; they are the natural next step for wider operands.

## Tool versions

- Yosys: `Yosys 0.70+277 (git sha1 77dddbd66)`, from `yosys -V`.
- ABC: `UC Berkeley, ABC 1.01 (compiled Oct 29 2026)`, from `yosys-abc`.
- Icarus Verilog: 14.0 (devel), from the OSS CAD Suite.
- OSS CAD Suite: 2026-10-29 (as pinned for this study).

Reproduce with `PATH=<oss-cad-suite>/bin:$PATH bash scripts/check_equivalence.sh`.
