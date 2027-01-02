const NOTE_CODES = [14, 0, 1, 2, 4, 5, 6, 8, 9, 10, 12, 13];

export class VoiceSynth {
  constructor(chip) {
    this.chip = chip;
    this.notes = new Map();
    this.voice = null;
  }

  write(register, value) {
    this.chip.write(0x100 | register, value);
  }

  setVoice(voice) {
    this.voice = voice;
    const [frequency, amd, pmd, waveform, noiseFrequency] = voice.lfo;
    this.write(0x18, frequency);
    this.write(0x19, amd);
    this.write(0x19, 0x80 | pmd);
    this.write(0x1b, waveform);
    this.write(0x0f, (voice.ch[6] ? 0x80 : 0) | noiseFrequency);
    for (let channel = 0; channel < 8; channel++) this.applyChannel(channel);
  }

  applyChannel(channel) {
    const { ch, ops } = this.voice;
    const [pan, fb, alg, ams, pms] = ch;
    const stereo = pan < 32 ? 2 : pan > 95 ? 1 : 3;
    this.write(0x20 + channel, stereo << 6 | fb << 3 | alg);
    this.write(0x38 + channel, pms << 4 | ams);
    ops.forEach((op, slot) => {
      const [ar, dr, sr, rr, sl, tl, ks, mul, dt1, dt2, am] = op;
      const offset = slot * 8 + channel;
      this.write(0x40 + offset, dt1 << 4 | mul);
      this.write(0x60 + offset, tl);
      this.write(0x80 + offset, ks << 6 | ar);
      this.write(0xa0 + offset, am << 7 | dr);
      this.write(0xc0 + offset, dt2 << 6 | sr);
      this.write(0xe0 + offset, sl << 4 | rr);
    });
  }

  noteOn(note) {
    if (!this.voice || this.notes.has(note)) return;
    const used = new Set(this.notes.values());
    const order = this.voice.ch[6] ? [7, 0, 1, 2, 3, 4, 5, 6] : [0, 1, 2, 3, 4, 5, 6, 7];
    const channel = order.find((i) => !used.has(i));
    if (channel === undefined) return;
    const octave = Math.floor(note / 12) - 1 - (note % 12 === 0 ? 1 : 0);
    this.write(0x28 + channel, octave << 4 | NOTE_CODES[note % 12]);
    this.write(0x30 + channel, 0);
    this.write(0x08, (this.voice.ch[5] & 0x78) | channel);
    this.notes.set(note, channel);
  }

  noteOff(note) {
    const channel = this.notes.get(note);
    if (channel === undefined) return;
    this.write(0x08, channel);
    this.notes.delete(note);
  }

  stop() {
    for (const note of this.notes.keys()) this.noteOff(note);
  }
}
