import { parseOpm, parseMuc, serializeOpm, operatorFields, channelFields, lfoFields } from './voices.js';
import { renderAlgorithm, operatorDisplayOrder, operatorDisplayNames } from './algorithm.js';

const $ = (id) => document.getElementById(id);
let voices = [];
let current = 0;
let operator = 0;
let sourceName = 'voices';
let dirty = false;
let audio;
let audioPromise;
const pressed = new Map();
const computerKeys = new Map();

function status(message, error = false) {
  $('status').textContent = message;
  $('status').classList.toggle('error', error);
}

function updateAudio() {
  if (audio && voices.length) audio.port.postMessage({ type: 'voice', voice: voices[current] });
}

function controls(container, fields, values, onChange) {
  container.replaceChildren();
  fields.forEach(([name, max], index) => {
    const label = document.createElement('label');
    label.className = 'control';
    const text = document.createElement('span');
    text.textContent = name;
    const number = document.createElement('input');
    number.type = 'number';
    number.min = 0;
    number.max = max;
    number.value = values[index];
    number.setAttribute('aria-label', name);
    const range = document.createElement('input');
    range.type = 'range';
    range.min = 0;
    range.max = max;
    range.value = values[index];
    range.setAttribute('aria-label', `${name} スライダー`);
    const change = (input) => {
      if (input.value === '' || !input.validity.valid || !Number.isInteger(Number(input.value))) return;
      values[index] = Number(input.value);
      number.value = range.value = values[index];
      dirty = true;
      onChange();
    };
    range.addEventListener('input', () => change(range));
    number.addEventListener('input', () => change(number));
    number.addEventListener('blur', () => { number.value = values[index]; });
    label.append(text, number, range);
    container.append(label);
  });
}

function renderTabs() {
  const tabs = $('operator-tabs');
  tabs.replaceChildren();
  operatorDisplayOrder.forEach((i) => {
    const tab = document.createElement('button');
    tab.textContent = operatorDisplayNames[i];
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-selected', String(i === operator));
    tab.addEventListener('click', () => { operator = i; renderTabs(); renderOperator(); updateDiagram(); });
    tabs.append(tab);
  });
}

function updateDiagram() {
  const voice = voices[current];
  renderAlgorithm($('algorithm-diagram'), voice.ch[2], voice.ch[1], operator);
}

function updateChannel() {
  updateDiagram();
  updateAudio();
}

function renderOperator() {
  controls($('operator-controls'), operatorFields, voices[current].ops[operator], updateAudio);
}

function renderVoice() {
  const voice = voices[current];
  $('voice-name').value = voice.name;
  $('voice-select').value = String(current);
  controls($('channel-controls'), channelFields, voice.ch, updateChannel);
  controls($('lfo-controls'), lfoFields, voice.lfo, updateAudio);
  updateDiagram();
  renderTabs();
  renderOperator();
  updateAudio();
}

$('file').addEventListener('change', async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  if (dirty && !window.confirm('未保存の編集内容が失われます。別のファイルを開きますか？')) {
    event.target.value = '';
    return;
  }
  try {
    const text = await file.text();
    const parsed = file.name.toLowerCase().endsWith('.muc') ? parseMuc(text) : parseOpm(text);
    stop();
    voices = parsed;
    dirty = false;
    current = 0;
    sourceName = file.name.replace(/\.(opm|muc)$/i, '');
    $('file-name').textContent = file.name;
    $('voice-select').replaceChildren(...voices.map((voice, i) => {
      const option = document.createElement('option');
      option.value = i;
      option.textContent = `@${voice.number}  ${voice.name}`;
      return option;
    }));
    $('voice-select').disabled = $('voice-name').disabled = $('save').disabled = false;
    renderVoice();
    status(`${voices.length}音色を読み込みました。${file.name.toLowerCase().endsWith('.muc') ? ' MUCOMに存在しないDT2・AM・LFOは初期値です。' : ''}`);
  } catch (error) {
    status(`読み込みエラー: ${error.message}`, true);
  } finally {
    event.target.value = '';
  }
});

$('voice-select').addEventListener('change', (event) => {
  stop();
  current = Number(event.target.value);
  renderVoice();
});
$('voice-name').addEventListener('input', (event) => {
  voices[current].name = event.target.value;
  dirty = true;
  $('voice-select').options[current].textContent = `@${voices[current].number}  ${event.target.value}`;
});
$('save').addEventListener('click', () => {
  const url = URL.createObjectURL(new Blob([serializeOpm(voices)], { type: 'text/plain;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `${sourceName}-edited.opm`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  dirty = false;
  status('すべての音色のOPMダウンロードを開始しました。');
});
window.addEventListener('beforeunload', (event) => {
  if (dirty) event.preventDefault();
});

async function ensureAudio() {
  if (!audioPromise) {
    audioPromise = (async () => {
      const context = new AudioContext();
      try {
        if (!context.audioWorklet) throw new Error('この環境ではAudioWorkletを使用できません');
        const workletSource = typeof __WORKLET_SOURCE__ === 'string' ? __WORKLET_SOURCE__ : null;
        const workletUrl = workletSource
          ? URL.createObjectURL(new Blob([workletSource], { type: 'text/javascript' }))
          : './worklet.js';
        try {
          await context.audioWorklet.addModule(workletUrl);
        } finally {
          if (workletSource) URL.revokeObjectURL(workletUrl);
        }
        const node = new AudioWorkletNode(context, 'ym2151-voice', { outputChannelCount: [2] });
        node.connect(context.destination);
        audio = node;
        return context;
      } catch (error) {
        await context.close();
        throw error;
      }
    })().catch((error) => { audioPromise = null; throw error; });
  }
  const context = await audioPromise;
  if (context.state !== 'running') await context.resume();
  updateAudio();
}

async function noteOn(id, note) {
  if (!voices.length || pressed.has(id)) return;
  pressed.set(id, note);
  paintKeys();
  try {
    await ensureAudio();
    if (pressed.get(id) === note) audio.port.postMessage({ type: 'on', note });
  } catch (error) {
    pressed.delete(id);
    paintKeys();
    status(`音源を開始できません: ${error.message}。対応ブラウザで開いてください。`, true);
  }
}

function noteOff(id) {
  const note = pressed.get(id);
  if (note === undefined) return;
  pressed.delete(id);
  if (![...pressed.values()].includes(note) && audio) audio.port.postMessage({ type: 'off', note });
  paintKeys();
}

function stop() {
  pressed.clear();
  computerKeys.clear();
  if (audio) audio.port.postMessage({ type: 'stop' });
  paintKeys();
}
$('stop').addEventListener('click', stop);
window.addEventListener('blur', stop);

function paintKeys() {
  const active = new Set(pressed.values());
  document.querySelectorAll('.key').forEach((key) => key.classList.toggle('active', active.has(Number(key.dataset.note))));
}

const keyboard = $('keyboard');
const blackNotes = new Set([1, 3, 6, 8, 10]);
let whiteCount = 0;
for (let note = 48; note < 84; note++) {
  const black = blackNotes.has(note % 12);
  const key = document.createElement('button');
  key.className = `key ${black ? 'black' : 'white'}`;
  key.dataset.note = note;
  key.setAttribute('aria-label', `MIDI ${note}`);
  if (black) key.style.left = `${whiteCount * 40 - 12.5}px`;
  else {
    whiteCount++;
    if (note % 12 === 0) {
      const label = document.createElement('span');
      label.textContent = `C${note / 12 - 1}`;
      key.append(label);
    }
  }
  key.addEventListener('pointerdown', (event) => {
    event.preventDefault();
    key.setPointerCapture(event.pointerId);
    noteOn(`pointer-${event.pointerId}`, note);
  });
  key.addEventListener('pointerup', (event) => noteOff(`pointer-${event.pointerId}`));
  key.addEventListener('pointercancel', (event) => noteOff(`pointer-${event.pointerId}`));
  key.addEventListener('lostpointercapture', (event) => noteOff(`pointer-${event.pointerId}`));
  keyboard.append(key);
}

const keys = 'awsedftgyhujk';
window.addEventListener('keydown', (event) => {
  if (event.repeat || event.ctrlKey || event.altKey || event.metaKey ||
      /^(INPUT|SELECT|TEXTAREA)$/.test(event.target.tagName) ||
      (event.target.tagName === 'BUTTON' && !event.target.classList.contains('key'))) return;
  const index = keys.indexOf(event.key.toLowerCase());
  if (index < 0) return;
  event.preventDefault();
  const id = `key-${event.code}`;
  computerKeys.set(event.code, id);
  noteOn(id, 60 + index);
});
window.addEventListener('keyup', (event) => {
  const id = computerKeys.get(event.code);
  if (id) { noteOff(id); computerKeys.delete(event.code); }
});
