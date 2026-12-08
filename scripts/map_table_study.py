"""Separate constant-table cost from arithmetic/control cost, and map W8A5.

Every engine is mapped twice in one run with the pinned library and flow:

full      the normal flattened map (tables synthesized as constant logic),
          identical in method to the archived studies;
external  the same RTL with every constant-table module (model weights/biases,
          residual ranges, agreement thresholds) read as a black box and turned
          into top-level ports with `expose -evert`. The table outputs become
          inputs arriving io_max_fraction of a period after the clock, and table
          addresses become outputs due io_max_fraction before it: a synchronous
          table with one cycle of read latency. The external variant is an
          area/timing model of the remaining logic only. It is not functionally
          replayed and the RTL schedules are not changed for it.

The W8A5 full netlist gets full compiled gate replay of all 1,797 images and
four-state replay of the 359 calibration images. The other full netlists are
compared with the archived, already-replayed netlists by SHA-256.
"""
import csv
import gzip
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'scripts'))
import check_mapping as m
from model.certification import derive_bounds, read_models

OUT = ROOT/'build/table_study/map'
ARCHIVE = ROOT/'docs/data/table_study'
COMMON = ['rtl/digits_model_rom.v', 'rtl/digits_pixel_quantizer.v']
MODEL_ROM = 'rtl/digits_model_rom.v'
DESIGNS = [
    {'name': 'int8x2', 'top': 'flexmac_int8x2_scorepipe', 'params': {},
     'sources': COMMON+['rtl/flexmac_baselines.v', 'rtl/flexmac_int8x2.v', 'rtl/flexmac_int8x2_scorepipe.v'],
     'tables': [MODEL_ROM], 'storage': ['int8_weights', 'int8_bias'],
     'archived': ('docs/data/compact_refinement/results.json', 'int8x2')},
    {'name': 'int8x4', 'top': 'flexmac_int8x4_scorepipe', 'params': {},
     'sources': COMMON+['rtl/flexmac_baselines.v', 'rtl/flexmac_int8x4_scorepipe.v'],
     'tables': [MODEL_ROM], 'storage': ['int8_weights', 'int8_bias'],
     'archived': ('docs/data/compact_refinement/results.json', 'int8x4')},
    {'name': 'w8a5x4', 'top': 'flexmac_w8a5x4_scorepipe', 'params': {},
     'sources': [MODEL_ROM, 'rtl/digits_bias_w8a5.v', 'rtl/flexmac_w8a5x4_scorepipe.v'],
     'tables': [MODEL_ROM, 'rtl/digits_bias_w8a5.v'], 'storage': ['int8_weights', 'w8a5_bias'],
     'archived': None},
    {'name': 'compact', 'top': 'flexmac_compact_refine', 'params': {},
     'sources': COMMON+['rtl/flexmac_product.v', 'rtl/digits_agreement_bounds.v', 'rtl/flexmac_compact_refine.v'],
     'tables': [MODEL_ROM, 'rtl/digits_agreement_bounds.v'],
     'storage': ['int8_weights', 'int4_weights', 'int8_bias', 'int4_bias', 'thresholds'],
     'archived': ('docs/data/compact_refinement/results.json', 'compact')},
    {'name': 'adaptive_shared', 'top': 'flexmac_adaptive',
     'params': {'FORCE_INT8': 0, 'INT8_LANES': 1, 'PRODUCT_IMPL': 0},
     'sources': list(m.SOURCES),
     'tables': [MODEL_ROM, 'rtl/digits_residual_rom.v'],
     'storage': ['int8_weights', 'int4_weights', 'int8_bias', 'int4_bias', 'residual_ranges', 'residual_bias'],
     'archived': ('docs/data/mapping/manifest.json', 'adaptive_shared')},
]
TABLE_MODULES = {MODEL_ROM: ['digits_model_rom'], 'rtl/digits_bias_w8a5.v': ['digits_bias_w8a5'],
                 'rtl/digits_agreement_bounds.v': ['digits_agreement_bounds'],
                 'rtl/digits_residual_rom.v': ['digits_residual_rom', 'digits_residual_bias']}


def signed_width(values):
    return max((v.bit_length() if v >= 0 else (-v-1).bit_length()) + 1 for v in values)


def storage_tables():
    """Minimum stored bits per table: used entries x widest signed value."""
    w8, w4, b8, b4 = read_models((ROOT/MODEL_ROM).read_text())
    bounds, _, offset = derive_bounds(w8, w4, b8, b4, 366)
    study = json.loads((ROOT/'docs/data/w8a5_heldout/study.json').read_text())
    legal = {c*1024+i*16+(v & 15) for c in range(10) for i in range(64) for v in range(-7, 8)}
    entries = [int(x, 16) for x in (ROOT/'model/agreement/residual_ranges.hex').read_text().split()]
    lo_hi = [m_signed for a in sorted(legal) for m_signed in
             (((entries[a] >> 13) + 4096) % 8192 - 4096, ((entries[a] & 8191) + 4096) % 8192 - 4096)]
    thresholds = [bounds['thresholds'][c][j] for c in range(10) for j in range(10) if c != j]
    tables = {
        'int8_weights': (640, signed_width([v for row in w8 for v in row])),
        'int4_weights': (640, signed_width([v for row in w4 for v in row])),
        'int8_bias': (10, signed_width(b8)),
        'int4_bias': (10, signed_width(b4)),
        'w8a5_bias': (10, signed_width(study['w8a5']['bias'])),
        'thresholds': (90, signed_width(thresholds)),
        'residual_ranges': (len(legal), 2*signed_width(lo_hi)),
        'residual_bias': (10, signed_width(offset)),
    }
    return {k: {'entries': n, 'bits_per_entry': w, 'bits': n*w} for k, (n, w) in tables.items()}


def map_external(spec, lib, areas, seq, cfg):
    name = spec['name'] + '_external'
    netlist, stats = OUT/f'{name}.v', OUT/f'{name}.json'
    constr = OUT/'abc.constr'
    m.save(constr, f"set_driving_cell {cfg['input_driving_cell']}\nset_load {cfg['output_load_ff']}\n")
    logic = [p for p in spec['sources'] if p not in spec['tables']]
    modules = [x for t in spec['tables'] for x in TABLE_MODULES[t]]
    commands = [f'read_liberty -lib -overwrite {lib}', f'read_verilog {" ".join(logic)}',
                f'read_verilog -lib {" ".join(spec["tables"])}']
    if spec['params']:
        commands.append('chparam ' + ' '.join(f'-set {k} {v}' for k, v in spec['params'].items()) + ' ' + spec['top'])
    commands += [f'synth -top {spec["top"]} -flatten -noabc',
                 'expose -evert -sep __ ' + ' '.join(f't:{x}' for x in modules),
                 f'dfflibmap -liberty {lib}',
                 f"abc -liberty {lib} -D {round(cfg['mapping_target_ns']*1000)} -constr {constr}",
                 'opt_clean -purge', 'check -assert', f'rename {spec["top"]} flexmac_mapped',
                 f'write_json {stats}', f'write_verilog -noattr -noexpr {netlist}']
    script = OUT/f'{name}.ys'
    m.save(script, ';\n'.join(commands)+'\n')
    subprocess.run(['yosys', '-Q', '-l', str(OUT/f'{name}.yosys.log'), '-s', str(script)],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL, timeout=1800)
    module = json.loads(stats.read_text())['modules']['flexmac_mapped']
    types = [c['type'] for c in module['cells'].values()]
    unknown = set(types) - areas.keys()
    if unknown:
        raise ValueError(f'{name}: tables not removed or unknown cells: {unknown}')
    ports = {p: len(v['bits']) for p, v in module['ports'].items()}
    table_ports = {p: w for p, w in ports.items() if '__' in p}
    if not table_ports:
        raise ValueError(f'{name}: no table ports exposed')
    area = sum(areas[t] for t in types)
    return {'design': name, 'netlist': netlist.relative_to(ROOT).as_posix(), 'netlist_sha256': m.digest(netlist),
            'mapped_cells': len(types), 'area_um2': area,
            'sequential_area_um2': sum(areas[t] for t in types if t in seq),
            'table_port_bits': sum(table_ports.values()), 'table_ports': table_ports}


def search(name, sta, lib, cfg):
    """Directly tested setup-period bracket, as in the archived studies."""
    low = .25
    if m.sta_design(name, low, 'negative', sta, lib, cfg)['setup_met']:
        raise ValueError('negative timing control passed')
    high = cfg['mapping_target_ns']
    test = m.sta_design(name, high, 'target', sta, lib, cfg)
    target_met = test['setup_met']
    while not test['setup_met']:
        low, high = high, high*2
        if high > 320:
            raise ValueError('no passing period')
        test = m.sta_design(name, high, f'expand{high}', sta, lib, cfg)
    n = 0
    while high-low > cfg['period_resolution_ns']:
        mid = (low+high)/2
        n += 1
        if m.sta_design(name, mid, f'search{n}', sta, lib, cfg)['setup_met']:
            high = mid
        else:
            low = mid
    passed = m.sta_design(name, high, 'pass', sta, lib, cfg, details=True)
    if not passed['setup_met'] or not passed['hold_met']:
        raise ValueError(f'{name}: endpoint setup/hold failure')
    return {'mapping_target_met': target_met, 'setup_period_fail_ns': low, 'setup_period_pass_ns': high,
            'setup_wns_at_pass_ns': passed['setup_wns_ns'], 'hold_wns_at_pass_ns': passed['hold_wns_ns'],
            'electrical_violations_at_pass': passed['electrical_violations_reported'],
            'critical_groups_at_pass': passed['groups']}


def read(path):
    with Path(path).open() as f:
        return list(csv.DictReader(f))


def replay_w8a5(lib, row):
    """Full compiled replay of all 1,797 images, four-state replay of calibration."""
    name = 'w8a5x4'
    gates = OUT/f'{name}.gates.v'
    commands = (f'read_liberty -overwrite -ignore_miss_func -ignore_miss_dir {lib}; read_verilog -defer {ROOT/row["netlist"]}; '
                f'hierarchy -check -top flexmac_mapped; flatten; opt_clean; check -assert; write_verilog -noattr {gates}')
    with (OUT/f'{name}.conversion.log').open('w') as f:
        subprocess.run(['yosys', '-Q', '-p', commands], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, check=True, timeout=300)
    if 'sky130_fd_sc_hd__' in gates.read_text():
        raise ValueError('unexpanded cells')
    reference = read(ROOT/'build/w8a5/all.csv')
    everything = OUT/'all.indices.hex'
    m.save(everything, ''.join(f'{i:08x}\n' for i in range(1797)))
    obj = OUT/f'{name}.obj'
    with (OUT/f'{name}.verilator.log').open('w') as f:
        subprocess.run(['verilator', '--binary', '--timing', '--assert', '-Wno-fatal', '-O3', '-j', '2', '-DGATE_LEVEL',
                        '--top-module', 'tb_w8a5', '--Mdir', str(obj), '-o', 'replay', str(gates), 'tests/tb_w8a5.v'],
                       cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, check=True, timeout=1800)
    full = OUT/f'{name}.replay.csv'
    with (OUT/f'{name}.replay.log').open('w') as f:
        subprocess.run([str(obj/'replay'), f'+report={full}', f'+indices={everything}', '+count=1797',
                        '+verilator+rand+reset+2', '+verilator+seed+20261208'],
                       cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, check=True, timeout=1800)
    if read(full) != reference:
        raise ValueError('compiled mapped replay mismatch')
    binary, four = OUT/f'{name}.vvp', OUT/f'{name}.icarus.csv'
    with (OUT/f'{name}.compile.log').open('w') as f:
        subprocess.run(['iverilog', '-g2012', '-DGATE_LEVEL', '-s', 'tb_w8a5', '-o', str(binary), str(gates),
                        'tests/tb_w8a5.v'], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, check=True, timeout=300)
    with (OUT/f'{name}.icarus.log').open('w') as f:
        subprocess.run(['vvp', str(binary), f'+report={four}'], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT,
                       check=True, timeout=3600)
    if read(four) != [r for r in reference if 1078 <= int(r['sample']) < 1437]:
        raise ValueError('four-state mapped replay mismatch')
    return {'compiled_replay_frames': 1797, 'four_state_frames': 359,
            'compiled_replay_sha256': m.digest(full), 'four_state_sha256': m.digest(four),
            'gate_model_sha256': m.digest(gates)}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    m.MAP = OUT
    cfg = json.loads(m.CONFIG.read_text())
    src = ROOT/cfg['library_path']
    sta = os.environ.get('STA') or shutil.which('sta')
    if not sta or not all(shutil.which(t) for t in ('yosys', 'verilator', 'iverilog', 'vvp')) or not src.exists():
        raise SystemExit('BLOCKED: pinned EDA tools and both replay simulators required')
    if m.digest(src) != cfg['library_sha256']:
        raise ValueError('library hash mismatch')
    for key, path in (('opensta_commit', '.tools/OpenSTA'), ('cudd_commit', '.tools/cudd')):
        if subprocess.check_output(['git', '-C', str(ROOT/path), 'rev-parse', 'HEAD'], text=True).strip() != cfg[key]:
            raise ValueError('tool revision mismatch')
    if not (ROOT/'build/w8a5/all.csv').exists():
        raise SystemExit('BLOCKED: run scripts/check_w8a5_heldout.py first')
    libtext, areas, seq = m.prepare_library(gzip.decompress(src.read_bytes()).decode())
    lib = OUT/'library_pruned.lib'
    m.save(lib, libtext)
    storage = storage_tables()
    flop = 'sky130_fd_sc_hd__dfxtp_1'
    study = json.loads((ROOT/'docs/data/w8a5_heldout/study.json').read_text())
    cycles = {'int8x2': (394, 394), 'int8x4': (234, 234), 'w8a5x4': (234, 234),
              'compact': (study['heldout_certification']['calibration']['compact_refine']['mean_cycles'],
                          study['heldout_certification']['test']['compact_refine']['mean_cycles']),
              'adaptive_shared': (study['heldout_certification']['calibration']['conditioned_adaptive']['mean_cycles'],
                                  study['heldout_certification']['test']['conditioned_adaptive']['mean_cycles'])}
    rows = []
    only = set(sys.argv[1:])
    for spec in DESIGNS:
        if only and spec['name'] not in only:
            continue
        name = spec['name']
        full = m.map_design(name, spec['params'], lib, areas, seq, cfg, top=spec['top'], sources=spec['sources'])
        full.update(search(name, sta, lib, cfg))
        external = map_external(spec, lib, areas, seq, cfg)
        external.update(search(external['design'], sta, lib, cfg))
        bits = sum(storage[t]['bits'] for t in spec['storage'])
        row = {'design': name, 'top': spec['top'], 'params': spec['params'], 'full': full, 'external': external,
               'storage_tables': spec['storage'], 'stored_bits': bits,
               'flop_storage_lower_bound_um2': bits*areas[flop],
               'table_logic_area_um2': full['area_um2'] - external['area_um2'],
               'mean_cycles_calibration': cycles[name][0], 'mean_cycles_test': cycles[name][1]}
        for key in ('full', 'external'):
            period = row[key]['setup_period_pass_ns']
            row[key]['mean_latency_calibration_ns'] = cycles[name][0]*period
            row[key]['mean_latency_test_ns'] = cycles[name][1]*period
        if spec['archived']:
            path, design = spec['archived']
            data = json.loads((ROOT/path).read_text())
            archived = next(r for r in (data['rows'] if 'rows' in data else data) if r['design'] == design)
            row['archived'] = {'source': path, 'area_um2': archived['area_um2'],
                               'netlist_sha256': archived['netlist_sha256'],
                               'setup_period_pass_ns': archived['setup_period_pass_ns'],
                               'netlist_identical': archived['netlist_sha256'] == full['netlist_sha256']}
        if name == 'w8a5x4':
            row['gate_replay'] = replay_w8a5(lib, full)
        rows.append(row)
        print(f"PASS {name}: full {full['area_um2']:.1f}um2 @ {full['setup_period_pass_ns']:.4f}ns; "
              f"external {external['area_um2']:.1f}um2 @ {external['setup_period_pass_ns']:.4f}ns; "
              f"stored {bits} bits" + (f"; archived netlist identical={row['archived']['netlist_identical']}"
                                       if 'archived' in row else ''), flush=True)
    report = {'status': 'complete' if not only else 'partial',
              'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
              'scope': 'pre-layout, typical corner, ideal clock and wires; external variants are area/timing models of '
                       'the logic outside the constant tables, not functional designs; no power claim',
              'storage': storage, 'flop_cell': flop, 'flop_area_um2': areas[flop],
              'yosys_version': subprocess.check_output(['yosys', '-V'], text=True).strip(),
              'verilator_version': subprocess.check_output(['verilator', '--version'], text=True).strip(),
              'sta_binary_sha256': m.digest(sta), 'library_sha256': m.digest(src), 'config': cfg,
              'source_sha256': {p: m.digest(ROOT/p) for p in dict.fromkeys(
                  [p for s in DESIGNS for p in s['sources']] + ['tests/tb_w8a5.v', 'scripts/map_table_study.py'])},
              'rows': rows}
    m.save(OUT/'results.json', json.dumps(report, indent=2)+'\n')
    if not only:
        ARCHIVE.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OUT/'results.json', ARCHIVE/'results.json')
        for spec in DESIGNS:
            for name in (spec['name'], spec['name']+'_external'):
                for suffix in ('.ys', '.cells.json', '_pass.sta.log'):
                    if (OUT/f'{name}{suffix}').exists():
                        shutil.copyfile(OUT/f'{name}{suffix}', ARCHIVE/f'{name}{suffix}')
                # mtime=0 and no stored filename keep the archive byte-reproducible.
                with (OUT/f'{name}.v').open('rb') as f, (ARCHIVE/f'{name}.v.gz').open('wb') as raw, \
                        gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as g:
                    shutil.copyfileobj(f, g)
        for suffix in ('replay.csv', 'icarus.csv', 'replay.log', 'icarus.log'):
            shutil.copyfile(OUT/f'w8a5x4.{suffix}', ARCHIVE/f'w8a5x4.{suffix}')


if __name__ == '__main__':
    main()
