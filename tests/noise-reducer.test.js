"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(require.resolve("../static/noise-reducer.js"), "utf8");
const NoiseReducer = vm.runInNewContext(source + "\nNoiseReducer");

// Signal AM reproductible à deux tons avec décalage d'accord, souffle et parasites.
function fixture(rate, offset, noise, spur = 0, impulse = 0, start = 0) {
  const count = 16 * 1024;
  const view = new DataView(new ArrayBuffer(16 * 4100));
  const clean = new Float32Array(count);
  const envelope = new Float32Array(count);
  let seed = 42;
  function random() {
    seed = (1664525 * seed + 1013904223) >>> 0;
    return (seed / 2 ** 32 - 0.5) * noise;
  }
  for (let n = 0; n < count; n += 1) {
    const t = 2 * Math.PI * n / rate;
    const pos = n * 4 + Math.floor(n / 1024) * 4;
    if (n % 1024 === 0) view.setFloat32(pos, 1 / 16384, true);
    clean[n] = n < start ? 0 : (230 * Math.sin(700 * t) + 100 * Math.cos(2160 * t)) / 16384;
    const signal = 900 + 16384 * clean[n];
    const phase = offset * t + 0.7;
    const i = signal * Math.cos(phase) + random() + spur * Math.cos(1530 * t) +
      (n % 391 === 13 ? impulse : 0);
    const q = signal * Math.sin(phase) + random() + spur * Math.sin(1530 * t);
    view.setInt16(pos + 4, i, true);
    view.setInt16(pos + 6, q, true);
    envelope[n] = Math.hypot(i, q) / 16384;
  }
  return { view, clean, envelope };
}

// Rapport signal/erreur après alignement du délai, du niveau et de la moyenne.
function quality(reference, samples, delay) {
  const data = samples.subarray(delay + 1024);
  const mean = data.reduce((a, b) => a + b) / data.length;
  let xx = 0, xy = 0, yy = 0;
  data.forEach((value, i) => {
    const x = reference[i + 1024];
    const y = value - mean;
    xx += x * x;
    xy += x * y;
    yy += y * y;
  });
  assert.ok(xy / xx > 0.45, "Le signal utile a été trop atténué");
  return 10 * Math.log10(xy * xy / (xx * yy - xy * xy));
}

for (const rate of [12000, 24000]) {
  test("Souffle continu et reprise de la modulation à " + rate + " Hz", () => {
    const start = 8192;
    const { view, clean } = fixture(rate, 90, 1800, 0, 0, start);
    function measure(reduceHiss) {
      const reducer = new NoiseReducer(rate);
      const data = new Float32Array(clean.length);
      reducer.process(view, data, 0.65, reduceHiss);
      const audio = data.subarray(reducer.latency);
      const background = audio.subarray(2048, start - reducer.latency);
      const noise = background.reduce((sum, y) => sum + y * y, 0);
      // Mesurer le signal corrélé au début de la modulation, indépendamment du bruit.
      let voice = 0;
      for (let n = start; n < start + 2048; n += 1) voice += clean[n] * audio[n];
      return { noise, voice };
    }
    const before = measure(false);
    const after = measure(true);
    // Au moins 4 dB de souffle en moins sans couper le début du signal.
    assert.ok(after.noise > 0 && after.noise < 0.4 * before.noise);
    assert.ok(before.voice > 0 && after.voice > 0.9 * before.voice);
  });

  test("Réduction du souffle et continuité à " + rate + " Hz", () => {
    const offset = rate === 12000 ? -113 : 237;
    const { view, clean, envelope } = fixture(rate, offset, 1550);
    const reducer = new NoiseReducer(rate);
    const audio = new Float32Array(clean.length);
    reducer.process(view, audio, 0.65);
    assert.ok(Math.abs(reducer.carrier.omega * rate / (2 * Math.PI) - offset) < 5);
    assert.ok(quality(clean, audio, reducer.latency) > quality(clean, envelope, 0) + 5);
    const chunks = new NoiseReducer(rate);
    const result = new Float32Array(clean.length);
    for (let n = 0; n < 16; n += 1) {
      const block = new DataView(view.buffer, n * 4100, 4100);
      chunks.process(block, result.subarray(n * 1024, (n + 1) * 1024), 0.65);
    }
    assert.deepEqual(result, audio);
  });
}

test("Raie sur une seule bande latérale et impulsions", () => {
  const { view, clean } = fixture(12000, 90, 100, 600, 23000);
  const reducer = new NoiseReducer(12000);
  const audio = new Float32Array(clean.length);
  reducer.process(view, audio, 0.65);
  assert.ok(quality(clean, audio, reducer.latency) > 15);
});

test("Repli sur l'enveloppe sans porteuse proche, puis fermeture du squelch", () => {
  const { view, clean } = fixture(12000, 4200, 0);
  const reducer = new NoiseReducer(12000);
  const audio = new Float32Array(clean.length);
  reducer.process(view, audio, 1);
  assert.equal(reducer.carrier, null);
  assert.ok(quality(clean, audio, reducer.latency) > 15);
  reducer.process(new DataView(new ArrayBuffer(view.byteLength)), audio, 1);
  assert.ok(audio.subarray(reducer.latency).every((x) => x === 0));
  assert.equal(reducer.active, false);
});

for (const rate of [12000, 24000]) {
  test("Fin de transmission et reprise après une pause à " + rate + " Hz", () => {
    const { view } = fixture(rate, 80, 120);
    const input = new Uint8Array(3 * 4100);
    const tone = new Uint8Array(view.buffer, 0, 4100);
    input.set(tone);
    input.set(tone, 2 * 4100);
    const audio = new Float32Array(3 * 1024);
    const reducer = new NoiseReducer(rate);
    reducer.process(new DataView(input.buffer), audio, 0.65);
    const end = 1024 + reducer.latency;
    assert.ok(audio.subarray(end - 64, end).some(x => Math.abs(x) > 0.005));
    assert.ok(audio.subarray(end, 2048).every(x => x === 0));
    // Le retour du signal doit être identique à un démarrage à froid.
    assert.deepEqual(audio.slice(2048), audio.slice(0, 1024));
  });
}
