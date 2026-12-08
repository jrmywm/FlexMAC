"""W8A5 fixed-precision baseline and held-out certification rates.

Part 1 (W8A5): the raw digits pixels take only 17 values, so p-8 in [-8, 8] is
an exact 5-bit signed activation. It is multiplied by the frozen INT8 weights
unchanged; only the bias is requantized for the new activation scale (1/8). No
training, clipping search or test-set selection takes place.

Part 2 (held-out): the agreement certificates were derived from the frozen model
alone, but every reported fallback rate so far used training/calibration images.
This measures both certificates on the 360 test images, which played no part in
certificate design, the K multiplier, or the existing reports.

Writes committed fixtures (model/w8a5/, rtl/digits_bias_w8a5.v), a committed
summary (docs/data/w8a5_heldout/study.json) and replay fixtures under build/.
"""
from pathlib import Path
import hashlib
import json
import shutil
import sys
import numpy as np
from sklearn.datasets import load_digits

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'scripts'))
from model.certification import derive_bounds, quantized_pixels, read_models
from screen_compact_refinement import refine

SPLITS = ('train', 'calibration', 'test')
FIXTURES = ROOT/'model/w8a5'
SUMMARY = ROOT/'docs/data/w8a5_heldout'
STAGE = ROOT/'build/heldout'
ADAPTIVE_CYCLES = {'certified': 394, 'fallback': 1034}   # tests/tb_adaptive.v, no gaps


def compact_cycles(exact_classes):
    # tests/tb_compact_refine.v: 253 + (10 + 33 per exact class) when refining.
    return 253 + (10 + 33*exact_classes if exact_classes else 0)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8', newline='\n')


def hex_lines(values, width):
    mask = (1 << width) - 1
    return ''.join(f'{int(v) & mask:0{width//4}x}\n' for v in values)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def argmax_first(scores):
    # numpy argmax keeps the lowest index on ties, matching the RTL strict '>'.
    return scores.argmax(axis=1)


def conditioned_tables(residual):
    q4 = np.array(quantized_pixels(4))
    residual = np.array(residual)
    low = np.array([[[residual[c, i, q4 == v].min() for v in range(-7, 8)] for i in range(64)] for c in range(10)])
    high = np.array([[[residual[c, i, q4 == v].max() for v in range(-7, 8)] for i in range(64)] for c in range(10)])
    return low, high


def main():
    metadata = json.loads((ROOT/'model/digits/metadata.json').read_text(encoding='utf-8'))
    floating = json.loads((ROOT/'model/digits/floating_model.json').read_text(encoding='utf-8'))
    rom_path = ROOT/'rtl/digits_model_rom.v'
    w8, w4, b8, b4 = read_models(rom_path.read_text(encoding='utf-8'))
    W8, W4, B8, B4 = (np.array(v, dtype=np.int64) for v in (w8, w4, b8, b4))
    data = load_digits()
    raw, labels = data.data.astype(np.int64), data.target.astype(np.int64)
    index = {s: np.array(metadata['split_indices'][s]) for s in SPLITS}
    assert [len(index[s]) for s in SPLITS] == [1078, 359, 360]
    assert raw.min() == 0 and raw.max() == 16

    # Frozen reference scores, recomputed from the committed ROM.
    q8, q4 = np.array(quantized_pixels(8)), np.array(quantized_pixels(4))
    s8 = {s: q8[raw[index[s]]] @ W8.T + B8 for s in SPLITS}
    s4 = {s: q4[raw[index[s]]] @ W4.T + B4 for s in SPLITS}
    p8 = {s: argmax_first(s8[s]) for s in SPLITS}
    p4 = {s: argmax_first(s4[s]) for s in SPLITS}
    assert int((p8['test'] == labels[index['test']]).sum()) == metadata['modes']['8']['test_correct']
    assert int((p4['test'] == labels[index['test']]).sum()) == metadata['modes']['4']['test_correct']
    committed8 = [int(v, 16) for v in (ROOT/'model/agreement/scores_int8.hex').read_text().split()]
    committed8 = [(v + (1 << 31)) % (1 << 32) - (1 << 31) for v in committed8]
    assert committed8 == np.concatenate([s8['train'], s8['calibration']]).ravel().tolist()

    # ---- Part 1: W8A5 ---------------------------------------------------------
    weight_scale = metadata['modes']['8']['weight_scale']
    input_scale = 1/8                       # x = p/8 - 1 = (p-8)/8, exactly
    bias5 = np.rint(np.array(floating['bias'])/(input_scale*weight_scale)).astype(np.int64)
    activation = np.arange(17) - 8
    bound = int((np.abs(W8).sum(axis=1)*8 + np.abs(bias5)).max())
    assert bound < (1 << 17), bound          # a signed 18-bit score suffices
    s5 = {s: activation[raw[index[s]]] @ W8.T + bias5 for s in SPLITS}
    p5 = {s: argmax_first(s5[s]) for s in SPLITS}
    y = {s: labels[index[s]] for s in SPLITS}
    pf_test = np.array([int(v, 16) for v in (ROOT/'model/digits/float_predictions.hex').read_text().split()])
    correct = {name: {s: int((p[s] == y[s]).sum()) for s in SPLITS}
               for name, p in (('int8', p8), ('int4', p4), ('w8a5', p5))}
    float_test = metadata['floating_test_correct']
    discordant = {s: {'w8a5_right_int8_wrong': int(((p5[s] == y[s]) & (p8[s] != y[s])).sum()),
                      'int8_right_w8a5_wrong': int(((p8[s] == y[s]) & (p5[s] != y[s])).sum())} for s in SPLITS}
    w8a5 = {
        'definition': 'activation p-8 in [-8,8] (exact, 5-bit signed) times frozen INT8 weights; bias requantized at scale (1/8)*w8_scale',
        'bias': bias5.tolist(),
        'score_magnitude_bound': bound,
        'score_bits_required': bound.bit_length() + 1,
        'correct': correct, 'samples': {s: int(len(index[s])) for s in SPLITS},
        'test_accuracy_drop_vs_float_pp': {k: 100*(float_test - v['test'])/360 for k, v in correct.items()},
        'decision_agreement_with_int8': {s: int((p5[s] == p8[s]).sum()) for s in SPLITS},
        'discordant_vs_int8': discordant,
        'float_test_correct': float_test,
        'float_and_w8a5_test_agreement': int((p5['test'] == pf_test).sum()),
    }

    # Fixtures in split order train, calibration, test (1,797 images).
    order = np.concatenate([index[s] for s in SPLITS])
    all5 = np.concatenate([s5[s] for s in SPLITS])
    write(FIXTURES/'raw_pixels.hex', hex_lines(raw[order].ravel(), 8))
    write(FIXTURES/'scores.hex', hex_lines(all5.ravel(), 32))
    write(FIXTURES/'predictions.hex', hex_lines(argmax_first(all5), 8))
    write(FIXTURES/'labels.hex', hex_lines(labels[order], 8))
    cases = '\n'.join(f"            4'd{c}: bias = 32'h{int(v) & 0xffffffff:08x};" for c, v in enumerate(bias5))
    write(ROOT/'rtl/digits_bias_w8a5.v', f'''// Generated by scripts/study_w8a5_heldout.py. Frozen W8A5 class biases.
module digits_bias_w8a5(input wire [3:0] class_index, output reg signed [31:0] bias);
    always @* begin
        bias = 32'sd0;
        case (class_index)
{cases}
            default: bias = 32'sd0;
        endcase
    end
endmodule
''')

    # ---- Part 2: held-out certification --------------------------------------
    K = 366
    bounds, residual, offset = derive_bounds(w8, w4, b8, b4, K)
    low, high = conditioned_tables(residual)
    offset = np.array(offset)
    expected_conditioned = [int(v, 16) for v in (ROOT/'model/agreement/expected_conditioned.hex').read_text().split()]
    committed_masks = [int(v, 16) for v in (ROOT/'docs/data/compact_refinement/active_masks.hex').read_text().split()]
    certification, masks_by_split, conditioned_by_split = {}, {}, {}
    position = 0
    for s in SPLITS:
        pixels = raw[index[s]]
        values4 = q4[pixels]
        accepted, masks, histogram, cyc_compact, cyc_adaptive = [], [], [0]*11, [], []
        for n in range(len(pixels)):
            score4 = s4[s][n].tolist()
            winner = int(s4[s][n].argmax())
            lo = offset + low[:, np.arange(64), values4[n]+7].sum(axis=1)
            hi = offset + high[:, np.arange(64), values4[n]+7].sum(axis=1)
            ok = all(K*score4[winner]+lo[winner] > K*score4[j]+hi[j] for j in range(10) if j != winner)
            accepted.append(int(ok))
            candidate, active = refine(score4, bounds['thresholds'])
            masks.append(sum(1 << c for c in active))
            histogram[len(active)] += 1
            result = min(active, key=lambda c: (-s8[s][n][c], c)) if active else candidate
            assert result == p8[s][n], (s, n)            # both certificates must be sound
            assert not ok or winner == p8[s][n], (s, n)
            cyc_compact.append(compact_cycles(len(active)))
            cyc_adaptive.append(ADAPTIVE_CYCLES['certified' if ok else 'fallback'])
        if s != 'test':  # reproduce the committed train/calibration fixtures exactly
            assert accepted == expected_conditioned[position:position+len(accepted)], s
            assert masks == committed_masks[position:position+len(masks)], s
            position += len(accepted)
        masks_by_split[s], conditioned_by_split[s] = masks, accepted
        count = len(pixels)
        certification[s] = {
            'samples': count,
            'conditioned_adaptive': {'certified': sum(accepted), 'fallbacks': count-sum(accepted),
                                     'fallback_fraction': 1-sum(accepted)/count,
                                     'mean_cycles': sum(cyc_adaptive)/count, 'worst_cycles': max(cyc_adaptive)},
            'compact_refine': {'no_refinement': histogram[0], 'refined': count-histogram[0],
                               'refinement_fraction': 1-histogram[0]/count,
                               'exact_classes_histogram': histogram,
                               'mean_exact_classes': sum(k*v for k, v in enumerate(histogram))/count,
                               'mean_cycles': sum(cyc_compact)/count, 'worst_cycles': max(cyc_compact)}}

    report = {
        'status': 'offline model study; RTL and mapped results are produced separately',
        'w8a5': w8a5,
        'heldout_certification': certification,
        'fixed_cycles_no_gaps': {'int8x2_scorepipe': 394, 'int8x4_scorepipe': 234, 'w8a5x4_scorepipe': 234},
        'scope': ['Test images were used before, for reporting fixed-model accuracy, but never to design or tune either certificate.',
                  'The INT8 clipping fraction was selected on calibration in the original export and is reused unchanged.',
                  'n=360: one image is 0.28 percentage points.'],
        'source_sha256': {p: sha(ROOT/p) for p in ('rtl/digits_model_rom.v', 'model/digits/metadata.json',
                          'model/digits/floating_model.json', 'model/certification.py',
                          'scripts/screen_compact_refinement.py', 'scripts/study_w8a5_heldout.py')},
        'fixture_sha256': {p.relative_to(ROOT).as_posix(): sha(p) for p in
                           sorted(FIXTURES.glob('*.hex')) + [ROOT/'rtl/digits_bias_w8a5.v']},
    }
    write(SUMMARY/'study.json', json.dumps(report, indent=2) + '\n')

    # ---- Replay fixtures for the frozen testbenches (build/ only) ------------
    # The frozen benches read fixed relative paths and replay fixed slot ranges,
    # so each staged root swaps test images into those slots, keeping the
    # train/calibration entries before them. Benches and RTL are unchanged.
    def stage(name, first, test_ids):
        root = STAGE/name
        if root.exists():
            shutil.rmtree(root)
        slots = list(range(first, first+len(test_ids)))
        pixels = [list(v) for v in np.concatenate([raw[index['train']], raw[index['calibration']]])]
        sc8 = [list(v) for v in np.concatenate([s8['train'], s8['calibration']])]
        sc4 = [list(v) for v in np.concatenate([s4['train'], s4['calibration']])]
        ref = list(np.concatenate([p8['train'], p8['calibration']]))
        cond = conditioned_by_split['train'] + conditioned_by_split['calibration']
        mask = masks_by_split['train'] + masks_by_split['calibration']
        for slot, t in zip(slots, test_ids):
            pixels[slot], sc8[slot], sc4[slot] = list(raw[index['test']][t]), list(s8['test'][t]), list(s4['test'][t])
            ref[slot], cond[slot], mask[slot] = p8['test'][t], conditioned_by_split['test'][t], masks_by_split['test'][t]
        agreement = root/'model/agreement'
        write(agreement/'raw_pixels.hex', hex_lines(np.ravel(pixels), 8))
        write(agreement/'scores_int8.hex', hex_lines(np.ravel(sc8), 32))
        write(agreement/'scores_int4.hex', hex_lines(np.ravel(sc4), 32))
        write(agreement/'reference_int8.hex', hex_lines(ref, 8))
        write(agreement/'expected_conditioned.hex', hex_lines(cond, 8))
        shutil.copyfile(ROOT/'model/agreement/residual_ranges.hex', agreement/'residual_ranges.hex')
        write(root/'build/compact_refinement/active_masks.hex', ''.join(f'{m:03x}\n' for m in mask))
        write(root/'slots.json', json.dumps({'slot_to_test_position': dict(zip(map(str, slots), map(int, test_ids)))}) + '\n')
        (root/'build').mkdir(exist_ok=True)

    # Compact bench: FIRST/COUNT parameters; all 360 test images at slots 1077..1436.
    stage('compact', 1077, range(360))
    # Adaptive bench replays slots 1078..1436 only: two roots cover all 360.
    stage('adaptive_a', 1078, range(359))
    stage('adaptive_b', 1078, range(1, 360))   # replay slot 1436 = test image 359
    print(json.dumps({'w8a5': {k: w8a5[k] for k in ('correct', 'decision_agreement_with_int8', 'discordant_vs_int8',
                                                     'score_bits_required')},
                      'heldout': certification}, indent=2))


if __name__ == '__main__':
    main()
