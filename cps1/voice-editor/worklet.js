import { Ym2151 } from './node_modules/@datamoc/mwg-retro-audio/dist/chips/Ym2151.js';
import { VoiceSynth } from './synth.js';

class Ym2151Processor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.chip = new Ym2151({ sampleRate, clock: 3579545 });
    this.synth = new VoiceSynth(this.chip);
    this.port.onmessage = ({ data }) => {
      if (data.type === 'voice') this.synth.setVoice(data.voice);
      else if (data.type === 'on') this.synth.noteOn(data.note);
      else if (data.type === 'off') this.synth.noteOff(data.note);
      else if (data.type === 'stop') {
        this.synth.stop();
        this.chip.reset();
        if (this.synth.voice) this.synth.setVoice(this.synth.voice);
      }
    };
  }

  process(_inputs, outputs) {
    const [left, right] = outputs[0];
    this.chip.render(left, right, 0, left.length);
    return true;
  }
}

registerProcessor('ym2151-voice', Ym2151Processor);
