"""RTL checks for the W8A5 baseline and held-out replay of the frozen engines.

1. W8A5 RTL against independent fixtures on all 1,797 images, plus calibration
   (the mapped-replay reference) and a rejected unsigned-weight mutation.
2. The 360 test images through the frozen adaptive, compact and INT8 benches.
   The benches read fixed relative paths, so each run executes from a staged root
   (build/heldout/<name>) whose fixture files swap test images into the replayed
   slots. RTL, benches and committed fixtures are unchanged.
"""
from pathlib import Path
import csv
import hashlib
import json
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT/'build/w8a5'
STAGE = ROOT/'build/heldout'
OUT = ROOT/'docs/data/w8a5_heldout'
W8A5_SOURCES = ['rtl/digits_model_rom.v', 'rtl/digits_bias_w8a5.v', 'rtl/flexmac_w8a5x4_scorepipe.v']


def need_tools():
    missing = [t for t in ('iverilog', 'vvp') if not shutil.which(t)]
    if missing:
        print(f'BLOCKED: missing {missing}', file=sys.stderr)
        raise SystemExit(2)


def run(args, cwd=ROOT, log=None, expect_fail=False):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=3600)
    text = result.stdout + result.stderr
    if log:
        Path(log).write_text(text, encoding='utf-8', newline='\n')
    if expect_fail:
        if result.returncode == 0:
            raise SystemExit(f'FAIL negative control passed: {args}')
    elif result.returncode != 0:
        raise SystemExit(f'FAIL {args}\n{text[-3000:]}')
    return text


def read(path):
    with Path(path).open() as f:
        return list(csv.DictReader(f))


def abs_sources(paths):
    return [str(ROOT/p) for p in paths]


def w8a5_rtl():
    BUILD.mkdir(parents=True, exist_ok=True)
    binary = BUILD/'all.vvp'
    run(['iverilog', '-g2012', '-s', 'tb_w8a5', '-Ptb_w8a5.FIRST=0', '-Ptb_w8a5.COUNT=1797',
         '-o', str(binary), *W8A5_SOURCES, 'tests/tb_w8a5.v'])
    print(run(['vvp', str(binary), f'+report={BUILD/"all.csv"}'], log=BUILD/'all.log').strip().splitlines()[-1])
    binary = BUILD/'cal.vvp'
    run(['iverilog', '-g2012', '-s', 'tb_w8a5', '-o', str(binary), *W8A5_SOURCES, 'tests/tb_w8a5.v'])
    print(run(['vvp', str(binary), f'+report={BUILD/"rtl.csv"}'], log=BUILD/'cal.log').strip().splitlines()[-1])
    # Mutation: treat weights as unsigned. It must compile and then be rejected.
    source = (ROOT/'rtl/flexmac_w8a5x4_scorepipe.v').read_text()
    broken = source.replace('activation * $signed(weight)', "activation * $signed({1'b0, weight})")
    assert broken != source
    (BUILD/'broken.v').write_text(broken, encoding='utf-8', newline='\n')
    run(['iverilog', '-g2012', '-s', 'tb_w8a5', '-o', str(BUILD/'negative.vvp'),
         *W8A5_SOURCES[:2], str(BUILD/'broken.v'), 'tests/tb_w8a5.v'])
    text = run(['vvp', str(BUILD/'negative.vvp'), f'+report={BUILD/"negative.csv"}'],
               log=BUILD/'negative.log', expect_fail=True)
    assert 'w8a5 score mismatch' in text
    print('PASS w8a5 negative control: unsigned-weight mutation rejected')
    rows = read(BUILD/'all.csv')
    assert [int(r['sample']) for r in rows] == list(range(1797))
    return rows


def heldout():
    """Replay the 360 test images through the frozen benches from staged roots."""
    test_slots = {}
    runs = {}
    adaptive_sources = ['rtl/flexmac_product.v', 'rtl/flexmac_baselines.v', 'rtl/flexmac_int8x2.v',
                        'rtl/digits_model_rom.v', 'rtl/digits_residual_rom.v',
                        'rtl/digits_pixel_quantizer.v', 'rtl/flexmac_adaptive.v']
    compact_sources = ['rtl/flexmac_product.v', 'rtl/digits_model_rom.v', 'rtl/digits_pixel_quantizer.v',
                       'rtl/digits_agreement_bounds.v', 'rtl/flexmac_compact_refine.v']
    four_sources = ['rtl/flexmac_baselines.v', 'rtl/digits_model_rom.v',
                    'rtl/digits_pixel_quantizer.v', 'rtl/flexmac_int8x4_scorepipe.v']
    for name in ('compact', 'adaptive_a', 'adaptive_b'):
        slots = json.loads((STAGE/name/'slots.json').read_text())['slot_to_test_position']
        test_slots[name] = {int(k): v for k, v in slots.items()}

    def compact_bench(label, defines, sources):
        root = STAGE/'compact'
        binary = root/f'{label}.vvp'
        run(['iverilog', '-g2012', *defines, '-s', 'tb_compact_refine', '-Ptb_compact_refine.FIRST=1077',
             '-Ptb_compact_refine.COUNT=360', '-o', str(binary), *abs_sources(sources),
             str(ROOT/'tests/tb_compact_refine.v')], cwd=root)
        print(run(['vvp', str(binary), f'+report={root/(label+".csv")}'], cwd=root,
                  log=root/f'{label}.log').strip().splitlines()[-1])
        rows = read(root/f'{label}.csv')
        return [{**r, 'test_position': test_slots['compact'][int(r['sample'])]} for r in rows]

    runs['compact_refine'] = compact_bench('compact', [], compact_sources)
    runs['int8x4_scorepipe'] = compact_bench('int8x4', ['-DBASELINE4'], four_sources)

    def adaptive_bench(label, params, root_name, only_last=False):
        root = STAGE/root_name
        binary = root/f'{label}.vvp'
        run(['iverilog', '-g2012', '-s', 'tb_adaptive', *[f'-Ptb_adaptive.{k}={v}' for k, v in params.items()],
             '-o', str(binary), *abs_sources(adaptive_sources), str(ROOT/'tests/tb_adaptive.v')], cwd=root)
        extra = []
        if only_last:
            (root/'last.hex').write_text('0000059c\n', encoding='ascii', newline='\n')   # slot 1436
            extra = [f'+indices={root/"last.hex"}', '+count=1']
        print(run(['vvp', str(binary), f'+report={root/(label+".csv")}', *extra], cwd=root,
                  log=root/f'{label}.log').strip().splitlines()[-1])
        rows = read(root/f'{label}.csv')
        return [{**r, 'test_position': test_slots[root_name][int(r['sample'])]} for r in rows]

    for label, params in (('adaptive_shared', {'PRODUCT_IMPL': 0}),
                          ('int8x2_adaptive_two_lane', {'FORCE_INT8': 1, 'INT8_LANES': 2})):
        rows = adaptive_bench(label, params, 'adaptive_a') + adaptive_bench(label, params, 'adaptive_b', True)
        runs[label] = rows

    summary = {}
    study = json.loads((OUT/'study.json').read_text())['heldout_certification']['test']
    for label, rows in runs.items():
        positions = sorted(r['test_position'] for r in rows)
        assert positions == list(range(360)), (label, len(positions))
        cycles_key = 'cycles' if 'cycles' in rows[0] else 'command_to_valid_cycles'
        no_gap = [int(r[cycles_key]) - (int(r['input_gaps']) if 'input_gaps' in r else
                  (10 if int(r['sample']) % 11 == 0 else 0)) for r in rows]
        fallbacks = sum(int(r['fallback']) for r in rows)
        summary[label] = {'frames': len(rows), 'fallbacks': fallbacks,
                          'mean_cycles_no_gaps': sum(no_gap)/len(rows), 'worst_cycles_no_gaps': max(no_gap)}
    # The RTL must reproduce the offline held-out predictions exactly.
    assert summary['adaptive_shared']['fallbacks'] == study['conditioned_adaptive']['fallbacks']
    assert abs(summary['adaptive_shared']['mean_cycles_no_gaps'] - study['conditioned_adaptive']['mean_cycles']) < 1e-9
    assert summary['compact_refine']['fallbacks'] == study['compact_refine']['refined']
    assert abs(summary['compact_refine']['mean_cycles_no_gaps'] - study['compact_refine']['mean_cycles']) < 1e-9
    return summary


def main():
    need_tools()
    run([sys.executable, 'scripts/study_w8a5_heldout.py'], log=None)
    rows = w8a5_rtl()
    summary = {'w8a5_rtl_all_images': {'frames': len(rows),
                                       'source_sha256': {p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest()
                                                         for p in W8A5_SOURCES + ['tests/tb_w8a5.v']}},
               'heldout_rtl_replay': heldout(),
               'scope': 'RTL simulation (Icarus). Held-out benches are the frozen ones, run from staged fixture roots.'}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/'rtl_heldout.json').write_text(json.dumps(summary, indent=2)+'\n', encoding='utf-8', newline='\n')
    print(json.dumps(summary['heldout_rtl_replay'], indent=2))
    print('PASS W8A5 RTL (1,797 images) and held-out replay of frozen engines')


if __name__ == '__main__':
    main()
