import test from 'node:test';
import assert from 'node:assert/strict';
import { Ym2151 } from '@datamoc/mwg-retro-audio/chips/Ym2151';
import { parseOpm, parseMuc, serializeOpm } from './voices.js';
import { VoiceSynth } from './synth.js';
import { algorithms, operatorDisplayOrder, operatorDisplayNames } from './algorithm.js';

const opm = `// CPS-1 output
@:5 Example 005
LFO: 12 13 14 2 4
CH: 64 7 5 1 2 120 0
M1: 31 17 0 3 2 10 1 5 3 2 1
M2: 31 17 0 3 2 20 1 5 3 2 1
C1: 31 17 0 3 2 30 1 5 3 2 1
C2: 31 17 0 3 2 40 1 5 3 2 1
`;
const muc = `; CPS-1 output
  @5:{
    7,  5
   31, 17, 0, 3, 2, 10, 1, 5, 3
   31, 17, 0, 3, 2, 20, 1, 5, 3
   31, 17, 0, 3, 2, 30, 1, 5, 3
   31, 17, 0, 3, 2, 40, 1, 5, 3,"Example 005"}
`;

test('all eight diagrams match the YM2151 operator routes and carriers', () => {
  const expected = [
    [[[0, 2], [2, 1], [1, 3]], [3]],
    [[[0, 1], [2, 1], [1, 3]], [3]],
    [[[2, 1], [0, 3], [1, 3]], [3]],
    [[[0, 2], [2, 3], [1, 3]], [3]],
    [[[0, 2], [1, 3]], [2, 3]],
    [[[0, 2], [0, 1], [0, 3]], [2, 1, 3]],
    [[[0, 2]], [2, 1, 3]],
    [[], [0, 2, 1, 3]],
  ];
  assert.equal(algorithms.length, 8);
  algorithms.forEach(({ edges, outputs, positions }, index) => {
    assert.deepEqual([edges, outputs], expected[index]);
    assert.equal(new Set(positions.map((point) => point.join(','))).size, 4);
  });
});

test('OPM preserves all fields across an edited library round trip', () => {
  const voices = parseOpm(opm);
  voices[0].ops[2][9] = 3;
  voices[0].name = 'Edited // voice';
  assert.deepEqual(parseOpm(serializeOpm(voices)), voices);
  voices[0].name = '';
  assert.deepEqual(parseOpm(serializeOpm(voices)), voices);
});

test('operator labels select the correct OPM fields without changing the file format', () => {
  const voice = parseOpm(opm)[0];
  assert.deepEqual(operatorDisplayOrder.map((i) => operatorDisplayNames[i]), ['OP1', 'OP2', 'OP3', 'OP4']);
  assert.deepEqual(operatorDisplayOrder.map((i) => voice.ops[i][5]), [10, 30, 20, 40]);
  voice.ops[operatorDisplayOrder[1]][5] = 77;
  const saved = serializeOpm([voice]);
  assert.match(saved, /^C1: 31 17 0 3 2 77 /m);
  assert.match(saved, /^M2: 31 17 0 3 2 20 /m);
  assert.deepEqual(parseOpm(saved)[0], voice);
});

test('MUCOM imports operator order and uses neutral missing parameters', () => {
  const voice = parseMuc(muc)[0];
  assert.equal(voice.name, 'Example 005');
  assert.deepEqual(voice.ch, [64, 7, 5, 0, 0, 120, 0]);
  assert.deepEqual(voice.ops.map((op) => op[5]), [10, 20, 30, 40]);
  assert.deepEqual(voice.ops[0].slice(9), [0, 0]);
  assert.deepEqual(parseOpm(serializeOpm([voice]))[0], voice);
});

test('malformed, incomplete, duplicate, and out-of-range definitions fail', () => {
  assert.throws(() => parseOpm(opm.replace('M1: 31', 'M1: 32')), /AR/);
  assert.throws(() => parseOpm(opm.replace(/C2:.*\n/, '')), /不足/);
  assert.throws(() => parseOpm(opm + opm), /重複/);
  assert.throws(() => parseMuc(muc.replace('31, 17, 0, 3, 2, 40', '32, 17, 0, 3, 2, 40')), /AR/);
  assert.throws(() => parseMuc(muc + '@6:{ invalid'), /不明/);
});

test('registers map pitch, operators, key on/off and noise channel', () => {
  const writes = [];
  const synth = new VoiceSynth({ write: (address, value) => writes.push([address & 255, value]) });
  const voice = parseOpm(opm)[0];
  synth.setVoice(voice);
  assert.ok(writes.some(([reg, value]) => reg === 0x40 && value === 0x35));
  assert.ok(writes.some(([reg, value]) => reg === 0x50 && value === 0x35));
  writes.length = 0;
  synth.noteOn(60);
  synth.noteOn(69);
  synth.noteOff(60);
  assert.deepEqual(writes, [[0x28, 0x3e], [0x30, 0], [8, 120], [0x29, 0x4a], [0x31, 0], [8, 121], [8, 0]]);
  synth.stop();
  voice.ch[6] = 1;
  synth.setVoice(voice);
  writes.length = 0;
  synth.noteOn(60);
  assert.equal(writes[0][0], 0x2f);
  assert.equal(writes[2][1], 127);
});

test('YM2151 produces audio for a key press and releases it', () => {
  const chip = new Ym2151({ sampleRate: 44100 });
  const synth = new VoiceSynth(chip);
  const voice = parseOpm(opm)[0];
  voice.ch = [64, 0, 7, 0, 0, 120, 0];
  voice.ops = voice.ops.map(() => [31, 0, 0, 15, 0, 0, 0, 1, 0, 0, 0]);
  synth.setVoice(voice);
  synth.noteOn(69);
  const left = new Float32Array(44100);
  const right = new Float32Array(left.length);
  chip.render(left, right, 0, left.length);
  assert.ok(left.some((sample) => Math.abs(sample) > 0.01));
  synth.noteOff(69);
  left.fill(0);
  right.fill(0);
  chip.render(left, right, 0, left.length);
  assert.ok(Math.max(...left.slice(-1000).map(Math.abs)) < 0.001);
});
