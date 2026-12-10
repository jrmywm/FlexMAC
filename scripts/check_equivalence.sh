#!/usr/bin/env bash
# Formal equivalence checks for the FlexMAC shared partial-product unit.
# Run from anywhere; requires yosys and yosys-abc on PATH (OSS CAD Suite).
#
#   (a) rtl/flexmac_product.v vs ref_product W=8 (both modes), and
#       shared_product W=8 vs rtl/flexmac_product.v.
#   (b) shared_product vs ref_product for W = 8..32 (even W only).
#   (d) negative control: shared_product with the hl term shifted by H-1.
#
# For each check, gold and gate netlists are elaborated once to BLIF (netlist
# time is logged but not in the CSV). Each method then runs on those same
# netlists with a 300 s limit:
#   sat : Yosys miter (-equiv -flatten -make_outputs) + sat -verify -prove trigger 0
#   abc : yosys-abc "cec" on the two BLIFs
# Results go to build/equivalence/results.csv (check,width,method,result,seconds);
# the seconds column is the solver step only.
# Exit status is nonzero if any (a) check is not PASS, or if the negative
# control is not FAIL under both methods.
set -euo pipefail

cd "$(dirname "$0")/.."
EQ=formal/equiv
OUT=build/equivalence
LIMIT=300
CSV=$OUT/results.csv
NETLOG=$OUT/netlist_times.txt

for tool in yosys yosys-abc timeout; do
    command -v "$tool" >/dev/null || { echo "BLOCKED: $tool not on PATH" >&2; exit 2; }
done

rm -rf "$OUT"
mkdir -p "$OUT"
echo "check,width,method,result,seconds" > "$CSV"
: > "$NETLOG"

# Negative control: same module name, one deliberate bug (hl term shifted by H-1).
sed 's/(hl <<< H)/(hl <<< (H-1))/' "$EQ/shared_product.v" > "$OUT/shared_product_bug.v"
grep -q '(hl <<< (H-1))' "$OUT/shared_product_bug.v" \
    || { echo "BLOCKED: bug injection did not change shared_product" >&2; exit 2; }

now() { date +%s.%N; }
elapsed() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.2f", b - a }'; }

# netlist NAME WIDTH SIDE FILES CMDS -> writes $OUT/NAME_wWIDTH.SIDE.blif; returns nonzero on failure
netlist() {
    local name=$1 width=$2 side=$3 files=$4 cmds=$5
    local blif="$OUT/${name}_w${width}.${side}.blif" t0 t1 rc=0
    t0=$(now)
    timeout "$LIMIT" yosys -q -l "$blif.yslog" -p "read_verilog -sv $files; $cmds; \
hierarchy -top $side; proc; flatten; opt; techmap; opt; aigmap; opt_clean; write_blif $blif" \
        >/dev/null 2>&1 || rc=$?
    t1=$(now)
    echo "$name W=$width $side netlist rc=$rc $(elapsed "$t0" "$t1") s" >> "$NETLOG"
    return "$rc"
}

# run_sat NAME WIDTH : Yosys SAT miter on the two BLIF netlists
run_sat() {
    local name=$1 width=$2
    local base="$OUT/${name}_w${width}" log="$OUT/${name}_w${width}_sat.log"
    local t0 t1 rc=0 result
    t0=$(now)
    timeout "$LIMIT" yosys -q -l "$log" -p "read_blif -wideports $base.gold.blif; \
read_blif -wideports $base.gate.blif; \
miter -equiv -flatten -make_outputs gold gate miter; hierarchy -top miter; \
sat -verify -prove trigger 0 miter" >/dev/null 2>&1 || rc=$?
    t1=$(now)
    if [ "$rc" -eq 124 ]; then
        result=TIMEOUT
    elif grep -q 'no model found: SUCCESS' "$log"; then
        result=PASS
    elif grep -q 'model found' "$log"; then
        result=FAIL
    else
        result=ERROR
    fi
    echo "$name,$width,sat,$result,$(elapsed "$t0" "$t1")" >> "$CSV"
    echo "  sat  $name W=$width: $result ($(elapsed "$t0" "$t1") s) $(grep -o 'Solving problem with.*' "$log" | head -1)"
    LAST_RESULT=$result
}

# run_abc NAME WIDTH : ABC combinational equivalence on the two BLIF netlists
run_abc() {
    local name=$1 width=$2
    local base="$OUT/${name}_w${width}" log="$OUT/${name}_w${width}_abc.log"
    local t0 t1 rc=0 result
    t0=$(now)
    timeout "$LIMIT" yosys-abc -c "cec -T $LIMIT $base.gold.blif $base.gate.blif" \
        > "$log" 2>&1 || rc=$?
    t1=$(now)
    if [ "$rc" -eq 124 ]; then
        result=TIMEOUT
    elif grep -q 'Networks are equivalent' "$log"; then
        result=PASS
    elif grep -q 'NOT EQUIVALENT' "$log"; then
        result=FAIL
    elif grep -q 'UNDECIDED' "$log"; then
        result=TIMEOUT
    else
        result=ERROR
    fi
    echo "$name,$width,abc,$result,$(elapsed "$t0" "$t1")" >> "$CSV"
    echo "  abc  $name W=$width: $result ($(elapsed "$t0" "$t1") s)"
    LAST_RESULT=$result
}

# check NAME WIDTH FILES GOLD_CMDS GATE_CMDS
check() {
    local name=$1 width=$2 files=$3 gold_cmds=$4 gate_cmds=$5
    if netlist "$name" "$width" gold "$files" "$gold_cmds" && \
       netlist "$name" "$width" gate "$files" "$gate_cmds"; then
        run_sat "$name" "$width"
        run_abc "$name" "$width"
    else
        echo "$name,$width,sat,ERROR,0" >> "$CSV"
        echo "$name,$width,abc,ERROR,0" >> "$CSV"
        echo "  $name W=$width: netlist generation failed" >&2
    fi
}

RTL="rtl/flexmac_product.v"
REF="$EQ/ref_product.v"
SHARED="$EQ/shared_product.v"
WRAP="$EQ/wrappers.v"
BUG="$OUT/shared_product_bug.v"

echo "(a) real unit, 8-bit, both modes (mode is a free input)"
check rtl_vs_ref 8 "$RTL $REF $WRAP" \
    "rename w_rtl gold" \
    "chparam -set W 8 w_ref; rename w_ref gate"
check shared_vs_rtl 8 "$RTL $SHARED $WRAP" \
    "rename w_rtl gold" \
    "chparam -set W 8 w_shared; rename w_shared gate"

echo "(b) scaling shared_product vs ref_product (each method stops at its first TIMEOUT)"
SAT_STOPPED=0
ABC_STOPPED=0
for W in 8 12 16 20 24 32; do
    files="$REF $SHARED $WRAP"
    if [ "$SAT_STOPPED" -eq 1 ] && [ "$ABC_STOPPED" -eq 1 ]; then
        echo "shared_vs_ref,$W,sat,NOT_RUN," >> "$CSV"
        echo "shared_vs_ref,$W,abc,NOT_RUN," >> "$CSV"
        echo "  shared_vs_ref W=$W: sat and abc not run (earlier TIMEOUT)"
        continue
    fi
    if ! netlist shared_vs_ref "$W" gold "$files" "chparam -set W $W w_ref; rename w_ref gold" || \
       ! netlist shared_vs_ref "$W" gate "$files" "chparam -set W $W w_shared; rename w_shared gate"; then
        echo "shared_vs_ref,$W,sat,ERROR," >> "$CSV"
        echo "shared_vs_ref,$W,abc,ERROR," >> "$CSV"
        echo "  shared_vs_ref W=$W: netlist generation failed" >&2
        continue
    fi
    if [ "$SAT_STOPPED" -eq 0 ]; then
        run_sat shared_vs_ref "$W"
        if [ "$LAST_RESULT" = TIMEOUT ]; then SAT_STOPPED=1; fi
    else
        echo "shared_vs_ref,$W,sat,NOT_RUN," >> "$CSV"
        echo "  sat  shared_vs_ref W=$W: NOT_RUN (earlier TIMEOUT)"
    fi
    if [ "$ABC_STOPPED" -eq 0 ]; then
        run_abc shared_vs_ref "$W"
        if [ "$LAST_RESULT" = TIMEOUT ]; then ABC_STOPPED=1; fi
    else
        echo "shared_vs_ref,$W,abc,NOT_RUN," >> "$CSV"
        echo "  abc  shared_vs_ref W=$W: NOT_RUN (earlier TIMEOUT)"
    fi
done

echo "(d) negative control, 8-bit"
check negative_bug_vs_ref 8 "$REF $BUG $WRAP" \
    "chparam -set W 8 w_ref; rename w_ref gold" \
    "chparam -set W 8 w_shared; rename w_shared gate"

# Enforce the pass criteria from the CSV.
FAILURES=0
awk -F, '
    NR == 1 { next }
    $1 ~ /^(rtl_vs_ref|shared_vs_rtl)$/ && $4 != "PASS" { bad++; print "real-unit check not PASS: " $0 > "/dev/stderr" }
    $1 == "negative_bug_vs_ref" && $4 != "FAIL" { bad++; print "negative control not FAIL: " $0 > "/dev/stderr" }
    END { exit (bad ? 1 : 0) }
' "$CSV" || FAILURES=1

echo "Results written to $CSV"
if [ "$FAILURES" -ne 0 ]; then
    echo "FAIL: equivalence criteria not met" >&2
    exit 1
fi
echo "PASS: real unit proven equivalent; negative control rejected"
