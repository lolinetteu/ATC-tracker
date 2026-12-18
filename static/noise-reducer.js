"use strict";

const AUDIO_BLOCK_SAMPLES = 1024;
const IQ_BLOCK_BYTES = 4 + 4 * AUDIO_BLOCK_SAMPLES;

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
    // Une trame de 42,7 ms, décalée de 21,3 ms à chaque analyse.
    this.size = rate === 12000 ? 512 : 1024;
    this.hop = this.size / 2;
    // Une demi-trame de recouvrement et une demi-trame d’anticipation.
    this.latency = 2 * this.hop;
    this.hz = rate / this.size;
    this.fft = new AudioSpectrum(this.size);
    this.window = Float64Array.from({ length: this.size }, (_, n) =>
      Math.sin(Math.PI * (n + 0.5) / this.size));
    this.i = new Float64Array(this.size);
    this.q = new Float64Array(this.size);
    this.real = new Float64Array(this.size);
    this.imag = new Float64Array(this.size);
    this.overlap = new Float64Array(this.hop);
    this.reference = new Float64Array(Math.floor(3200 / this.hz));
    this.noise = new Float64Array(this.hop + 1);
    this.pendingReal = new Float64Array(this.size);
    this.pendingImag = new Float64Array(this.size);
    this.previousRatio = new Float64Array(this.hop + 1);
    this.pendingRatio = new Float64Array(this.hop + 1);
    this.nextRatio = new Float64Array(this.hop + 1);
    this.localRatio = new Float64Array(this.hop + 1);
    this.carrierRatio = 0;
    this.clean = new Float64Array(this.hop + 1);
    this.gain = new Float64Array(this.hop + 1);
    this.active = false;
    this.carrier = null;
  }

  // Un bloc réseau contient un facteur float32 puis 1 024 paires I/Q int16 LE.
  process(view, output, strength, reduceHiss = true) {
    this.reduceHiss = reduceHiss;
    const { i, q, hop } = this;
    for (let block = 0; block < output.length; block += AUDIO_BLOCK_SAMPLES) {
      let offset = block / AUDIO_BLOCK_SAMPLES * IQ_BLOCK_BYTES;
      const scale = view.getFloat32(offset, true);
      if (!scale) {
        output.fill(0, block, block + AUDIO_BLOCK_SAMPLES);
        if (this.active) {
          // Terminer les deux demi-trames en attente à la fermeture du squelch.
          i.copyWithin(0, hop);
          q.copyWithin(0, hop);
          i.fill(0, hop);
          q.fill(0, hop);
          this.processFrame(output, block, strength, 0, hop);
          this.nextRatio.fill(0);
          this.synthesize(output, block + hop, strength);
          this.reset();
        }
        continue;
      }
      offset += 4;
      for (let start = block; start < block + AUDIO_BLOCK_SAMPLES; start += hop) {
        i.copyWithin(0, hop);
        q.copyWithin(0, hop);
        let energy = 0;
        for (let n = hop; n < this.size; n += 1) {
          i[n] = view.getInt16(offset, true) * scale;
          q[n] = view.getInt16(offset + 2, true) * scale;
          energy += i[n] ** 2 + q[n] ** 2;
          offset += 4;
        }
        if (energy) this.removeImpulses(16 * energy / hop);
        this.processFrame(output, start, strength, this.active ? 0 : hop, this.size);
        this.active = true;
      }
    }
  }

  reset() {
    this.active = false;
    this.carrier = null;
    this.carrierRatio = 0;
    this.gain.fill(0);
    this.clean.fill(0);
    this.overlap.fill(0);
    this.pendingRatio.fill(0);
    this.previousRatio.fill(0);
  }

  // Remplacer uniquement les impulsions isolées dépassant quatre fois
  // l’amplitude efficace. Les syllabes soutenues restent intactes.
  removeImpulses(limit) {
    const { i, q, hop, size } = this;
    for (let n = hop + 1; n < size - 1; n += 1) {
      if (i[n] ** 2 + q[n] ** 2 > limit &&
          i[n - 1] ** 2 + q[n - 1] ** 2 < limit &&
          i[n + 1] ** 2 + q[n + 1] ** 2 < limit) {
        i[n] = (i[n - 1] + i[n + 1]) / 2;
        q[n] = (q[n - 1] + q[n + 1]) / 2;
      }
    }
  }

  findCarrier() {
    const { i, q, real, imag, size, window } = this;
    for (let n = 0; n < size; n += 1) {
      const weight = window[n] ** 2;
      real[n] = i[n] * weight;
      imag[n] = q[n] * weight;
    }
    this.fft.transform(real, imag);
    // Chercher près du centre. Un pic isolé dans le souffle ne suffit pas.
    let peak = 0;
    let total = 0;
    let bin = 0;
    for (let k = 0; k < size; k += 1) {
      const power = real[k] ** 2 + imag[k] ** 2;
      const signed = k > size / 2 ? k - size : k;
      total += power;
      if (Math.abs(signed * this.hz) <= 800 && power > peak) {
        peak = power;
        bin = signed;
      }
    }
    if (peak <= 15 * total / size) return null;
    // Interpolation du pic sous fenêtre de Hann et phase au centre de la trame.
    const k = (bin + size) % size;
    const left = (k + size - 1) % size;
    const right = (k + 1) % size;
    const a = Math.hypot(real[left], imag[left]);
    const b = Math.hypot(real[right], imag[right]);
    const delta = 2 * (b - a) / (a + 2 * Math.sqrt(peak) + b);
    return {
      omega: 2 * Math.PI * (bin + delta) / size,
      phase: Math.atan2(imag[k], real[k]) - Math.PI * delta * (size - 1) / size
    };
  }

  processFrame(output, start, strength, first, end) {
    const { i, q, real, imag, size, window } = this;
    const carrier = this.findCarrier();
    this.carrier = carrier;
    let dc = 0;
    let weight = 0;
    for (let n = first; n < end; n += 1) {
      if (carrier) {
        // Après rotation, une émission AM idéale ne module que l'axe réel.
        const phase = carrier.phase + n * carrier.omega;
        const c = Math.cos(phase);
        const s = Math.sin(phase);
        real[n] = i[n] * c + q[n] * s;
        imag[n] = q[n] * c - i[n] * s;
      } else {
        // Sans porteuse fiable, conserver la détection d’enveloppe.
        real[n] = Math.hypot(i[n], q[n]);
        imag[n] = 0;
      }
      dc += real[n] * window[n];
      weight += window[n];
    }
    dc /= weight;
    for (let n = 0; n < size; n += 1) {
      const w = n >= first && n < end ? window[n] : 0;
      real[n] = (real[n] - dc) * w;
      imag[n] *= w;
    }
    this.fft.transform(real, imag);
    const carrierRatio = this.analyzeSpectrum(dc);
    // La trame qui vient d’arriver renseigne sur les attaques de la précédente.
    if (this.active) this.synthesize(output, start, strength);
    else output.fill(0, start, start + this.hop);

    this.carrierRatio = carrierRatio;
    this.pendingReal.set(real);
    this.pendingImag.set(imag);
    this.previousRatio.set(this.pendingRatio);
    this.pendingRatio.set(this.nextRatio);
  }

  analyzeSpectrum(dc) {
    const { real, imag, noise, reference, hop, size } = this;
    real[0] = imag[0] = real[hop] = imag[hop] = 0;
    // Séparer les spectres de deux signaux réels calculés en une seule FFT.
    // Conserver la voix en bas du tableau et la quadrature en haut.
    for (let k = 1; k < hop; k += 1) {
      const mirror = size - k;
      const qr = (imag[k] + imag[mirror]) / 2;
      const qi = (real[mirror] - real[k]) / 2;
      real[k] = (real[k] + real[mirror]) / 2;
      imag[k] = (imag[k] - imag[mirror]) / 2;
      real[mirror] = qr;
      imag[mirror] = qi;
    }
    // La médiane résiste aux raies parasites et aux brèves erreurs de phase.
    for (let n = 0; n < reference.length; n += 1) {
      const k = n + Math.ceil(200 / this.hz);
      const bin = this.carrier ? size - k : k;
      reference[n] = real[bin] ** 2 + imag[bin] ** 2;
    }
    reference.sort();
    const floor = Math.max(1e-14, reference[reference.length >> 1] / Math.LN2);
    for (let k = 1; k < hop; k += 1) {
      const qr = real[size - k];
      const qi = imag[size - k];
      const residual = qr * qr + qi * qi;
      // Une raie sur une seule bande latérale est probablement un parasite.
      // Privilégier la copie de la voix présente sur l'autre bande.
      if (residual > 6 * floor) {
        const balance = 2 * (imag[k] * qr - real[k] * qi) / (real[k] ** 2 + imag[k] ** 2 + residual);
        const correction = Math.sign(balance) * Math.max(0, (Math.abs(balance) - 0.6) / 0.4);
        real[k] += correction * qi;
        imag[k] -= correction * qr;
      }
      const estimate = this.carrier ? 0.2 * floor + 0.8 * Math.min(residual, 6 * floor) : floor;
      // La première fenêtre ne contient qu’une demi-trame de signal.
      // Initialiser la mémoire à la puissance attendue sur une fenêtre entière.
      noise[k] = this.active ? 0.9 * noise[k] + 0.1 * estimate :
        (this.reduceHiss ? floor + estimate : estimate);
    }

    // Estimer le bruit local sur environ 210 Hz pour suivre un souffle coloré.
    // Les premiers et derniers points hors bande servent de marge au lissage.
    for (let k = 1; k < hop; k += 1) {
      let localNoise = floor;
      if (this.carrier && k >= 5 && k < hop - 4) {
        let sum = 0;
        for (let j = k - 4; j <= k + 4; j += 1) sum += noise[j];
        localNoise = sum / 9;
        if (this.reduceHiss && !this.active) localNoise *= 0.5;
      }
      this.nextRatio[k] = (real[k] ** 2 + imag[k] ** 2) / localNoise;
    }
    // Puissance de la porteuse rapportée au bruit des deux axes sous fenêtre sinus.
    return this.carrier ? dc * dc * size / (4 * floor) : 0;
  }

  synthesize(output, start, strength) {
    const { pendingReal: real, pendingImag: imag, clean, gain, window, overlap, hop, size } = this;
    const { previousRatio, pendingRatio, nextRatio, localRatio, carrierRatio, reduceHiss } = this;
    for (let k = 1; k < hop; k += 1) {
      localRatio[k] = (previousRatio[k] + pendingRatio[k] + nextRatio[k]) / 3;
    }

    // Limiter la contribution de chaque raie pour éviter qu’un sifflement
    // isolé fasse passer tout le spectre pour de la parole.
    let evidence = 0;
    if (reduceHiss) {
      for (let k = Math.ceil(220 / this.hz); k * this.hz < 3050; k += 1) {
        evidence += Math.min(15, Math.max(0, localRatio[k] - 2));
      }
    }
    const speech = evidence / Math.hypot(evidence, 23);
    const confidence = Math.max(0, Math.min(1, (carrierRatio - 0.2) / 1.3));
    // Une porteuse même faible permet d’estimer le souffle en quadrature.
    const lock = Math.min(1, 1.65 * carrierRatio);
    const depth = (0.24 + 0.73 * lock) * strength;
    const minimum = 10 ** (-(1.1 + 0.55 * confidence) * strength);
    const memory = reduceHiss ? 0.94 : 0.85 + 0.065 * confidence;
    const protection = reduceHiss ? 0.95 : 0.85 * Math.sqrt(confidence);
    for (let k = 1; k < hop; k += 1) {
      const instant = Math.max(0, pendingRatio[k] - 1);
      const prior = memory * clean[k] + (1 - memory) * instant;
      const wiener = prior / (prior + 1);
      clean[k] = pendingRatio[k] * wiener ** 2;

      // Les consonnes s'étalent sur plusieurs fréquences. Une présence
      // probable de parole rapproche le gain de 1, sans seuil de coupure.
      const radius = Math.max(2, Math.round(k / 18));
      const first = Math.max(1, k - radius);
      const last = Math.min(hop - 1, k + radius);
      let sum = 0;
      for (let j = first; j <= last; j += 1) sum += localRatio[j];
      const width = last - first + 1;
      const ratio = sum / width;
      // Un voisinage plus large dans les aigus réduit les fluctuations du
      // bruit et permet de protéger aussi les consonnes moins énergétiques.
      const treble = Math.min(1, k * this.hz / 2000);
      const margin = reduceHiss ? 3.95 - 0.6 * treble : Math.max(2.85, 4.2 - radius * 0.2);
      const threshold = 1 + margin / Math.sqrt(width);
      const presence = ratio ** 6 / (ratio ** 6 + threshold ** 6);
      const protectedGain = wiener + protection * presence * (1 - wiener);
      let floor = minimum;
      let signalGain = protectedGain;
      if (reduceHiss) {
        // Abaisser le souffle de fond en continu. Relâcher la correction
        // dans les aigus dès l’attaque d’une syllabe, sans fermer le son.
        const residual = 10 ** (-depth * (1 - 0.9 * speech * treble));
        floor *= residual;
        // Réduire les pics de bruit peu probables et relever les composantes
        // intermédiaires quand la porteuse est faible mais exploitable.
        const rejected = 1 - protectedGain;
        signalGain *= 1 - (1 - lock * residual) * rejected ** 2;
        signalGain *= 1 + 0.85 * lock * (1 - confidence) * rejected;
      }
      const target = floor + (1 - floor) * signalGain;
      gain[k] += (target > gain[k] ? 0.85 : 0.4) * (target - gain[k]);
    }
    for (let k = 1; k < hop; k += 1) {
      // Transitions progressives aux bords de la bande de parole.
      const hz = k * this.hz;
      const band = Math.max(0, Math.min(1, (hz - 90) / 120, (3650 - hz) / 550));
      const scale = band * (0.15 * gain[k - 1] + 0.7 * gain[k] + 0.15 * gain[k + 1]);
      real[k] *= scale;
      imag[k] *= scale;
      real[size - k] = real[k];
      imag[size - k] = -imag[k];
    }
    this.fft.transform(real, imag, true);
    for (let n = 0; n < hop; n += 1) {
      const sample = overlap[n] + real[n] * window[n] / size;
      output[start + n] = Math.max(-1, Math.min(1, sample));
      overlap[n] = real[n + hop] * window[n + hop] / size;
    }
  }
}
