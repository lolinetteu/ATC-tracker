"use strict";

// FFT radix 2. Les mêmes tables servent à l’analyse et à la reconstruction.
class AudioSpectrum {
  constructor(size) {
    this.size = size;
    const bits = Math.log2(size);
    this.order = Uint16Array.from({ length: size }, (_, index) => {
      let reversed = 0;
      for (let bit = 0; bit < bits; bit += 1) {
        reversed = (reversed << 1) | ((index >> bit) & 1);
      }
      return reversed;
    });
    this.cos = Float64Array.from({ length: size / 2 }, (_, index) => Math.cos(2 * Math.PI * index / size));
    this.sin = Float64Array.from({ length: size / 2 }, (_, index) => Math.sin(2 * Math.PI * index / size));
  }

  transform(real, imag, inverse = false) {
    const { size, order, cos, sin } = this;
    for (let index = 0; index < size; index += 1) {
      const other = order[index];
      if (other > index) {
        const r = real[index];
        const i = imag[index];
        real[index] = real[other];
        imag[index] = imag[other];
        real[other] = r;
        imag[other] = i;
      }
    }
    const sign = inverse ? 1 : -1;
    for (let width = 2; width <= size; width *= 2) {
      const half = width / 2;
      for (let start = 0; start < size; start += width) {
        for (let index = 0; index < half; index += 1) {
          const phase = index * size / width;
          const odd = start + index + half;
          const even = start + index;
          const r = real[odd] * cos[phase] - imag[odd] * sin[phase] * sign;
          const i = imag[odd] * cos[phase] + real[odd] * sin[phase] * sign;
          real[odd] = real[even] - r;
          imag[odd] = imag[even] - i;
          real[even] += r;
          imag[even] += i;
        }
      }
    }
  }
}

class NoiseReducer {
  constructor(rate) {
    this.size = rate <= 12000 ? 512 : 1024;
    this.hop = this.size / 2;
    this.spectrum = new AudioSpectrum(this.size);
    this.window = Float64Array.from({ length: this.size }, (_, index) =>
      Math.sin(Math.PI * (index + 0.5) / this.size));
    this.input = new Float64Array(this.size);
    this.real = new Float64Array(this.size);
    this.imag = new Float64Array(this.size);
    this.overlap = new Float64Array(this.hop);
    this.output = new Float64Array(this.hop);
    const bins = this.hop + 1;
    this.power = new Float64Array(bins);
    this.gain = new Float64Array(bins).fill(1);
    this.minimum = new Float64Array(bins).fill(Infinity);
    this.history = [];
    this.frames = 0;
    this.position = 0;
  }

  process(samples, strength) {
    for (let index = 0; index < samples.length; index += 1) {
      this.input[this.hop + this.position] = samples[index];
      samples[index] = this.output[this.position];
      this.position += 1;
      if (this.position === this.hop) {
        this.processFrame(strength);
        this.input.copyWithin(0, this.hop);
        this.position = 0;
      }
    }
  }

  processFrame(strength) {
    const { input, window, real, imag, size, hop } = this;
    let energy = 0;
    for (let index = 0; index < size; index += 1) {
      real[index] = input[index] * window[index];
      energy += real[index] ** 2;
    }
    // Ignorer le silence numérique produit par le squelch ou le volume à zéro.
    if (energy > 1e-10) {
      imag.fill(0);
      this.spectrum.transform(real, imag);
      this.reduceSpectrum(strength);
      this.spectrum.transform(real, imag, true);
    }
    const scale = energy > 1e-10 ? 1 / size : 1;
    for (let index = 0; index < hop; index += 1) {
      this.output[index] = this.overlap[index] + real[index] * scale * window[index];
      this.overlap[index] = real[index + hop] * scale * window[index + hop];
    }
  }

  reduceSpectrum(strength) {
    const { real, imag, power, minimum, history, gain, hop, size } = this;
    for (let bin = 0; bin <= hop; bin += 1) {
      const instantaneous = real[bin] ** 2 + imag[bin] ** 2;
      power[bin] = this.frames ? 0.75 * power[bin] + 0.25 * instantaneous : instantaneous;
      minimum[bin] = Math.min(minimum[bin], power[bin]);
    }
    this.frames += 1;
    // Un minimum par fenêtre de 0,32 s, sur environ deux secondes de son.
    if (this.frames % 15 === 0) {
      history.push(minimum.slice());
      if (history.length > 6) history.shift();
      minimum.fill(Infinity);
    }
    if (!history.length) return;
    for (let bin = 0; bin <= hop; bin += 1) {
      let noise = Infinity;
      for (const windowMinimum of history) noise = Math.min(noise, windowMinimum[bin]);
      const ratio = 2.0 * noise / Math.max(power[bin], 1e-10);
      // Limiter l’atténuation et lisser le gain pour préserver les consonnes.
      const target = 1 - strength * Math.min(0.9, ratio);
      const smoothing = target > gain[bin] ? 0.55 : 0.2;
      gain[bin] += smoothing * (target - gain[bin]);
      real[bin] *= gain[bin];
      imag[bin] *= gain[bin];
      if (bin > 0 && bin < hop) {
        real[size - bin] *= gain[bin];
        imag[size - bin] *= gain[bin];
      }
    }
  }
}
