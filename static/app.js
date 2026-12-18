"use strict";

const byId = (id) => document.getElementById(id);
const frequency = (channel) => (channel / 1000).toFixed(3).replace(".", ",");
const storageKey = "vhf-favoris";
let grids;
let state;
let pending = Promise.resolve();
let favorites = [];
let webAudio;
const filterTypes = ["highpass", "lowpass"];

function report(error) {
  byId("error").textContent = error.message;
  byId("error").hidden = false;
}

async function api(path, changes) {
  const options = changes === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(changes)
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error);
    error.status = response.status;
    throw error;
  }
  return data;
}

function render() {
  const channels = grids[state.mode];
  const dial = byId("dial");
  dial.max = channels.length - 1;
  dial.value = channels.indexOf(state.channel);
  dial.setAttribute("aria-valuetext", frequency(state.channel) + " MHz");
  byId("channel").textContent = frequency(state.channel);
  byId("entry").value = frequency(state.channel);
  const station = byId("station");
  station.replaceChildren();
  if (state.names.length > 1) {
    station.append(stationDetails(state.names));
  } else {
    station.textContent = state.name || "Canal sans nom dans le catalogue";
  }
  byId("carrier").textContent = "Porteuse " + (state.hz / 1e6).toFixed(6).replace(".", ",") + " MHz";
  byId("spacing").value = state.mode;
  byId("receiver-gain").value = state.gain ?? "";
  byId("monitor").setAttribute("aria-pressed", String(state.monitor));
  byId("monitor-state").textContent = state.monitor ? "ON" : "OFF";
  for (const key of ["volume", "squelch"]) {
    byId(key).value = state[key];
    byId(key + "-value").textContent = state[key] + " %";
  }
}

const meterFloor = -60;

function renderOutputLevel(level) {
  const meter = byId("output-level");
  const rounded = Math.round(level);
  if (meter.getAttribute("aria-valuenow") === String(rounded)) return;
  meter.style.setProperty("--level", ((rounded - meterFloor) / -meterFloor) * 100 + "%");
  meter.setAttribute("aria-valuenow", String(rounded));
  meter.setAttribute("aria-valuetext", rounded === meterFloor ? "Sous −60 dBFS" : rounded + " dBFS");
}

function startOutputMeter(player) {
  const samples = new Float32Array(player.analyser.fftSize);
  let displayed = meterFloor;
  let previousTime = performance.now();

  function tick(time) {
    if (webAudio !== player) return;
    let peak = 0;
    if (player.context.state === "running") {
      player.analyser.getFloatTimeDomainData(samples);
      for (const sample of samples) peak = Math.max(peak, Math.abs(sample));
    }
    const measured = Math.min(0, 20 * Math.log10(peak));
    const decay = 0.12 * (time - previousTime);
    displayed = Math.max(meterFloor, measured, displayed - decay);
    previousTime = time;
    renderOutputLevel(displayed);
    player.meterFrame = requestAnimationFrame(tick);
  }

  player.meterFrame = requestAnimationFrame(tick);
}

function createAudioFilters(context) {
  const input = context.createGain();
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  analyser.connect(context.destination);
  const filters = filterTypes.map((type) => {
    const node = context.createBiquadFilter();
    node.type = type;
    node.Q.value = Math.SQRT1_2;
    return node;
  });
  return { input, filters, analyser };
}

function updateFilterFrequencies() {
  filterTypes.forEach((type, index) => {
    const frequency = Number(byId(type + "-frequency").value);
    byId(type + "-value").textContent = frequency.toLocaleString("fr-FR") + " Hz";
    if (webAudio) {
      const { context, filters } = webAudio;
      filters[index].frequency.setTargetAtTime(frequency, context.currentTime, 0.02);
    }
  });
}

function connectAudioFilters() {
  if (!webAudio) return;
  const { input, filters, analyser } = webAudio;
  const chain = [input, ...filters.filter((node) => byId(node.type + "-enabled").checked)];
  for (const node of [input, ...filters]) node.disconnect();
  chain.forEach((node, index) => node.connect(chain[index + 1] || analyser));
}

function stopWebAudio() {
  const player = webAudio;
  webAudio = undefined;
  byId("web-audio").setAttribute("aria-pressed", "false");
  player.controller.abort();
  cancelAnimationFrame(player.meterFrame);
  renderOutputLevel(meterFloor);
  byId("output-level").setAttribute("aria-valuetext", "Silence");
  player.context.close().catch(() => {});
  showNoiseStatus();
}

function noiseStrength() {
  return byId("noise-enabled").checked ? Number(byId("noise-strength").value) / 100 : 0;
}

function showNoiseStatus(reducer, connectionMessage = "") {
  const status = byId("noise-status");
  let text = "";
  if (connectionMessage) {
    text = connectionMessage;
  } else if (noiseStrength()) {
    if (!webAudio) text = "Active « Son sur cette page » pour écouter.";
    else if (!reducer) text = "En attente de son";
    else if (!reducer.active) text = "Audio coupé par le squelch ou le volume";
    else text = reducer.carrier ? "AM synchrone · porteuse détectée" : "AM classique · recherche de la porteuse";
  }
  if (status.textContent !== text) status.textContent = text;
}

function delay(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

async function fetchAudio(query, signal) {
  const request = new AbortController();
  const cancel = () => request.abort();
  signal.addEventListener("abort", cancel, { once: true });
  const timeout = setTimeout(cancel, 2000);
  try {
    const response = await fetch("/api/audio?" + query, { signal: request.signal });
    if (response.status >= 500) {
      const { error } = await response.json().catch(() => ({}));
      return { retry: error || "Le serveur audio est indisponible." };
    }
    if (!response.ok) throw new Error((await response.json()).error);
    return { response, bytes: await response.arrayBuffer() };
  } catch (error) {
    if (request.signal.aborted || error instanceof TypeError) {
      return { retry: "Le flux audio ne répond plus." };
    }
    throw error;
  } finally {
    clearTimeout(timeout);
    signal.removeEventListener("abort", cancel);
  }
}

async function playWebAudio(player) {
  const { context, controller } = player;
  let sequence;
  let generation;
  let nextTime = 0;
  let output;
  let noiseReducer;
  let retryDelay = 160;
  while (webAudio === player) {
    if (context.state !== "running" || nextTime - context.currentTime > 0.55) {
      // Garder les prochains blocs sur le Pi jusqu'à ce qu'ils soient utiles.
      await delay(100);
      continue;
    }
    const requestStarted = performance.now();
    const strength = noiseStrength();
    const query = new URLSearchParams();
    if (strength) query.set("format", "iq");
    if (sequence !== undefined) query.set("after", sequence);
    const packet = await fetchAudio(query, controller.signal);
    if (webAudio !== player) return;
    if (packet.retry) {
      const message = retryDelay === 1000 ? packet.retry + " Reconnexion…" : "Reconnexion audio…";
      showNoiseStatus(noiseReducer, message);
      await delay(retryDelay);
      retryDelay = Math.min(1000, retryDelay * 2);
      continue;
    }
    if (retryDelay !== 160) showNoiseStatus(noiseReducer);
    retryDelay = 160;
    const { response, bytes } = packet;
    if (strength && response.headers.get("X-Audio-Format") !== "iq") {
      throw new Error("Le flux I/Q nécessite la mise à jour du serveur ATC-tracker.");
    }
    const rate = Number(response.headers.get("X-Audio-Rate"));
    const previous = sequence;
    sequence = Number(response.headers.get("X-Audio-Sequence"));
    const nextGeneration = response.headers.get("X-Audio-Generation");
    if (generation !== nextGeneration || sequence < previous) {
      if (output) output.disconnect();
      output = context.createGain();
      output.connect(player.input);
      generation = nextGeneration;
      nextTime = 0;
      noiseReducer = undefined;
    }
    if (bytes.byteLength) {
      const samples = new DataView(bytes);
      const blocks = bytes.byteLength / (strength ? IQ_BLOCK_BYTES : 2 * AUDIO_BLOCK_SAMPLES);
      if (!Number.isInteger(blocks)) throw new Error("Bloc audio incomplet.");
      const buffer = context.createBuffer(1, blocks * AUDIO_BLOCK_SAMPLES, rate);
      const channel = buffer.getChannelData(0);
      if (strength) {
        if (!noiseReducer || sequence - previous !== blocks) noiseReducer = new NoiseReducer(rate);
        noiseReducer.process(samples, channel, strength, byId("hiss-enabled").checked);
      } else {
        noiseReducer = undefined;
        for (let index = 0; index < channel.length; index += 1) {
          channel[index] = samples.getInt16(index * 2, true) / 32768;
        }
      }
      showNoiseStatus(noiseReducer);
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(output);
      const now = context.currentTime;
      if (nextTime <= now) {
        // Couvrir un cycle de requête (100 ms), un retard réseau de 210 ms
        // et un bloc de capture (jusqu’à 85 ms) avec une marge de décodage.
        nextTime = now + Math.max(0.04, 0.43 - buffer.duration);
      }
      source.start(nextTime);
      nextTime += buffer.duration;
    }
    await delay(Math.max(0, 100 - (performance.now() - requestStarted)));
  }
}

async function toggleWebAudio() {
  if (webAudio) {
    stopWebAudio();
    return;
  }
  const AudioContext = window.AudioContext || window.webkitAudioContext;
  if (!AudioContext) {
    report(new Error("Ce navigateur ne prend pas en charge la lecture audio."));
    return;
  }
  let player;
  try {
    const context = new AudioContext();
    player = { context, controller: new AbortController() };
    webAudio = player;
    Object.assign(player, createAudioFilters(context));
    updateFilterFrequencies();
    connectAudioFilters();
    byId("error").hidden = true;
    byId("web-audio").setAttribute("aria-pressed", "true");
    await player.context.resume();
    if (webAudio !== player) return;
    startOutputMeter(player);
    await playWebAudio(player);
  } catch (error) {
    if (player && webAudio !== player) return;
    if (webAudio) stopWebAudio();
    report(error);
  }
}

function enqueue(operation) {
  pending = pending.then(async () => {
    byId("error").hidden = true;
    await operation();
  }).catch((error) => {
    render();
    report(error);
  });
}

function update(getChanges) {
  enqueue(async () => {
    state = await api("/api/radio", getChanges());
    render();
  });
}

function tune(channel, mode) {
  update(() => ({ channel, mode }));
}

function step(amount) {
  update(() => {
    const channels = grids[state.mode];
    const index = channels.indexOf(state.channel) + amount;
    return { channel: channels[Math.max(0, Math.min(index, channels.length - 1))] };
  });
}

function button(label, action, accessibleLabel) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = label;
  if (accessibleLabel) element.setAttribute("aria-label", accessibleLabel);
  element.addEventListener("click", action);
  return element;
}

function stationDetails(names) {
  const details = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = names.length + " stations possibles";
  const list = document.createElement("ul");
  for (const name of names) {
    const item = document.createElement("li");
    item.textContent = name;
    list.append(item);
  }
  details.append(summary, list);
  return details;
}

async function changeFavorites(change) {
  favorites = await api("/api/favorites", change);
  renderFavorites();
}

async function loadFavorites() {
  favorites = await api("/api/favorites");
  let saved;
  try {
    saved = JSON.parse(localStorage.getItem(storageKey) || "null");
  } catch {
    return;
  }
  if (!Array.isArray(saved)) return;
  const legacy = saved.filter((item) => item && grids[item.mode]?.includes(item.channel) &&
    typeof item.mode === "number" && typeof item.name === "string" && item.name.trim());
  if (legacy.length) {
    await changeFavorites({
      action: "import",
      favorites: legacy.map((item) => ({ ...item, name: Array.from(item.name.trim()).slice(0, 160).join("") }))
    });
  }
  try {
    localStorage.removeItem(storageKey);
  } catch {
    // L’import reste idempotent si le navigateur conserve sa copie.
  }
}

function renderFavorites() {
  const list = byId("favorites-list");
  list.replaceChildren();
  byId("favorites-empty").hidden = favorites.length > 0;
  for (const favorite of favorites) {
    const item = document.createElement("li");
    const label = frequency(favorite.channel) + " · " + favorite.name;
    item.append(
      button(label, () => tune(favorite.channel, favorite.mode)),
      button("Retirer", () => enqueue(() => changeFavorites({
        action: "remove", channel: favorite.channel
      })), "Retirer " + label)
    );
    list.append(item);
  }
}

function bindReceiverGain() {
  const selector = byId("receiver-gain");
  const steps = new Set(state.gain_steps);
  if (state.gain !== null) steps.add(state.gain);
  for (const gain of [...steps].sort((a, b) => a - b)) {
    selector.add(new Option(gain.toLocaleString("fr-FR") + " dB", String(gain)));
  }
  selector.onchange = () => {
    const gain = selector.value === "" ? null : Number(selector.value);
    update(() => ({ gain }));
  };
}

function bind() {
  const dial = byId("dial");
  dial.addEventListener("input", () => {
    const channel = grids[Number(byId("spacing").value)]?.[Number(dial.value)];
    if (channel === undefined) return;
    byId("channel").textContent = frequency(channel);
    dial.setAttribute("aria-valuetext", frequency(channel) + " MHz");
  });
  dial.addEventListener("change", () => {
    const channel = grids[state.mode][Number(dial.value)];
    tune(channel, state.mode);
  });
  byId("spacing").addEventListener("change", (event) => {
    const mode = Number(event.target.value);
    update(() => ({ mode }));
  });
  const jump = byId("jump");
  function labelJumps() {
    byId("back-large").textContent = "−" + jump.value;
    byId("forward-large").textContent = "+" + jump.value;
    byId("back-large").setAttribute("aria-label", "Reculer de " + jump.value + " canaux");
    byId("forward-large").setAttribute("aria-label", "Avancer de " + jump.value + " canaux");
  }
  jump.addEventListener("change", labelJumps);
  labelJumps();
  byId("back").onclick = () => step(-1);
  byId("forward").onclick = () => step(1);
  byId("back-large").onclick = () => step(-Number(jump.value));
  byId("forward-large").onclick = () => step(Number(jump.value));
  for (const key of ["volume", "squelch"]) {
    byId(key).addEventListener("input", (event) => {
      byId(key + "-value").textContent = event.target.value + " %";
    });
    byId(key).addEventListener("change", (event) => {
      const value = Number(event.target.value);
      update(() => ({ [key]: value }));
    });
  }
  byId("monitor").onclick = () => update(() => ({ monitor: !state.monitor }));
  byId("direct").onsubmit = (event) => {
    event.preventDefault();
    const text = byId("entry").value.trim();
    if (!/^\d{3}([.,]\d{1,3})?$/.test(text)) {
      report(new Error("Saisis un canal en MHz, par exemple 118,025."));
      return;
    }
    const channel = Math.round(Number(text.replace(",", ".")) * 1000);
    const mode = [25, 8].find((candidate) => grids[candidate].includes(channel));
    if (mode === undefined) {
      report(new Error("Ce désignateur ne correspond à aucun canal de la bande."));
      return;
    }
    tune(channel, mode);
  };
  byId("favorite-form").onsubmit = (event) => {
    event.preventDefault();
    const field = byId("nickname");
    const name = field.value.trim();
    enqueue(async () => {
      const favorite = { channel: state.channel, mode: state.mode, name: name || state.name || "Sans nom" };
      await changeFavorites({ action: "save", favorite });
      field.value = "";
    });
  };
  byId("scan-form").onsubmit = (event) => {
    event.preventDefault();
    const radius = byId("radius").value;
    const summary = byId("scan-summary");
    const results = byId("results");
    enqueue(async () => {
      const center = frequency(state.channel);
      const mode = state.mode;
      results.replaceChildren();
      summary.textContent = "Balayage en cours…";
      try {
        const channels = await api("/api/scan?radius=" + encodeURIComponent(radius));
        summary.textContent = channels.length + " signal(aux) autour de " + center + " MHz (±" + radius + " kHz).";
        for (const signal of channels) {
          const item = document.createElement("li");
          const name = signal.name || (signal.names.length ? "" : "Sans nom");
          const label = [frequency(signal.channel) + " MHz", name, signal.level + " %"]
            .filter(Boolean).join(" · ");
          item.append(button(label, () => tune(signal.channel, mode)));
          if (signal.names.length > 1) item.append(stationDetails(signal.names));
          results.append(item);
        }
      } catch (error) {
        summary.textContent = "Le balayage a échoué.";
        throw error;
      }
    });
  };
}

async function waitForRadio() {
  const status = byId("receiver-status");
  while (true) {
    try {
      const radio = await api("/api/radio");
      status.hidden = true;
      return radio;
    } catch (error) {
      if (error.status !== 503) throw error;
      status.textContent = error.message;
      status.hidden = false;
      await delay(2000);
    }
  }
}

async function start() {
  const controls = document.querySelectorAll("input, select, button");
  controls.forEach((control) => { control.disabled = true; });
  try {
    grids = await api("/api/channels");
    state = await waitForRadio();
    try {
      await loadFavorites();
    } catch (error) {
      report(error);
    }
    bindReceiverGain();
    render();
    renderFavorites();
    bind();
    controls.forEach((control) => { control.disabled = false; });
    byId("web-audio").hidden = false;
    byId("web-audio").onclick = toggleWebAudio;
    byId("audio-filters").hidden = false;
    for (const type of filterTypes) {
      byId(type + "-enabled").addEventListener("change", connectAudioFilters);
      byId(type + "-frequency").addEventListener("input", updateFilterFrequencies);
    }
    updateFilterFrequencies();
    const updateNoiseControls = () => {
      byId("hiss-option").hidden = !noiseStrength();
      byId("noise-value").textContent = byId("noise-strength").value + " %";
      if (!webAudio || !noiseStrength()) showNoiseStatus();
    };
    byId("noise-enabled").onchange = updateNoiseControls;
    byId("noise-strength").oninput = updateNoiseControls;
    updateNoiseControls();
  } catch (error) {
    report(error);
  }
}

start();
