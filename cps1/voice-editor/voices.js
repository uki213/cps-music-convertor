export const operatorNames = ['M1', 'M2', 'C1', 'C2'];
export const operatorFields = [
  ['AR', 31], ['DR', 31], ['SR', 31], ['RR', 15], ['SL', 15],
  ['TL', 127], ['KS', 3], ['MUL', 15], ['DT1', 7], ['DT2', 3], ['AM', 1],
];
export const channelFields = [
  ['PAN', 127], ['FB', 7], ['ALG', 7], ['AMS', 3], ['PMS', 7], ['SLOT', 127], ['NE', 1],
];
export const lfoFields = [['LFRQ', 255], ['AMD', 127], ['PMD', 127], ['WF', 3], ['NFRQ', 31]];

function numbers(text, fields, label) {
  const parts = text.trim().split(/[\s,]+/);
  if (parts.length !== fields.length || parts.some((v) => !/^\d+$/.test(v))) {
    throw new Error(`${label}: ${fields.length}個の整数が必要です`);
  }
  return parts.map((part, i) => {
    const value = Number(part);
    if (value > fields[i][1]) throw new Error(`${label}: ${fields[i][0]}は0〜${fields[i][1]}です`);
    return value;
  });
}

function validateVoices(voices) {
  if (!voices.length) throw new Error('音色定義が見つかりません');
  const seen = new Set();
  for (const voice of voices) {
    if (seen.has(voice.number)) throw new Error(`音色番号 ${voice.number} が重複しています`);
    seen.add(voice.number);
    if (!voice.lfo || !voice.ch || voice.ops.some((op) => !op)) {
      throw new Error(`音色 ${voice.number} の定義が不足しています`);
    }
  }
  return voices;
}

export function parseOpm(text) {
  const voices = [];
  let current;
  for (const raw of text.replace(/^\uFEFF/, '').split(/\r?\n/)) {
    const trimmed = raw.trim();
    const line = trimmed.startsWith('@:') ? trimmed : trimmed.replace(/\/\/.*$/, '').trim();
    if (!line) continue;
    const header = /^@:(\d+)(?:\s+(.*))?$/.exec(line);
    if (header) {
      const number = Number(header[1]);
      if (number > 127) throw new Error(`音色番号 ${number} は範囲外です`);
      current = { number, name: header[2] ?? '', lfo: null, ch: null, ops: [null, null, null, null] };
      voices.push(current);
      continue;
    }
    const match = /^(LFO|CH|M1|M2|C1|C2)\s*:\s*(.*)$/.exec(line);
    if (!match || !current) throw new Error(`不明なOPM行: ${line}`);
    const [, label, value] = match;
    const index = operatorNames.indexOf(label);
    if (index >= 0) {
      if (current.ops[index]) throw new Error(`${label} が重複しています`);
      current.ops[index] = numbers(value, operatorFields, label);
    } else {
      const key = label.toLowerCase();
      if (current[key]) throw new Error(`${label} が重複しています`);
      current[key] = numbers(value, label === 'CH' ? channelFields : lfoFields, label);
    }
  }
  return validateVoices(voices);
}

export function parseMuc(text) {
  const voices = [];
  const input = text.replace(/^\uFEFF/, '').replace(/;[^\r\n]*/g, '');
  const pattern = /@(\d+)\s*:\s*\{([^}]*)\}/g;
  let match;
  let remainder = input;
  while ((match = pattern.exec(input))) {
    const number = Number(match[1]);
    if (number > 127) throw new Error(`音色番号 ${number} は範囲外です`);
    const body = match[2];
    const nameMatch = /,\s*"([^"]*)"\s*$/.exec(body);
    const data = (nameMatch ? body.slice(0, nameMatch.index) : body).trim();
    const lines = data.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    if (lines.length !== 5) throw new Error(`音色 ${number}: 5行のパラメーターが必要です`);
    const [fb, alg] = numbers(lines[0], [['FB', 7], ['ALG', 7]], `音色 ${number}`);
    const ops = lines.slice(1).map((line) => [
      ...numbers(line, operatorFields.slice(0, 9), `音色 ${number}`), 0, 0,
    ]);
    voices.push({
      number, name: nameMatch?.[1] || `Voice ${number}`,
      lfo: [0, 0, 0, 0, 0], ch: [64, fb, alg, 0, 0, 120, 0], ops,
    });
    remainder = remainder.replace(match[0], '');
  }
  if (remainder.trim()) throw new Error('MUCOM音色定義に不明な内容があります');
  return validateVoices(voices);
}

export function serializeOpm(voices) {
  return voices.map((voice) => [
    `@:${voice.number} ${voice.name.replace(/[\r\n]/g, ' ')}`,
    `LFO: ${voice.lfo.join(' ')}`,
    `CH: ${voice.ch.join(' ')}`,
    ...operatorNames.map((name, i) => `${name}: ${voice.ops[i].join(' ')}`),
  ].join('\n')).join('\n\n') + '\n';
}
