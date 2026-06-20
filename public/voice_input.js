/* Voice input for the Chainlit composer.
 *
 * Click the mic -> record (with a live waveform) -> stop -> the audio is POSTed
 * to /api/voice -> the returned transcript is dropped into the input box, where
 * the user can tweak it and hit send. The API key stays on the server.
 */
(function () {
  "use strict";

  const TAG = "[voice]";
  const VOICE_URL = "/api/voice";

  let recorder = null;
  let buffers = [];
  let micStream = null;
  let audioCtx = null;
  let analyser = null;
  let frameReq = null;
  let isRecording = false;
  let aborted = false;

  // ---- composer plumbing --------------------------------------------------

  function grabComposer() {
    return document.querySelector("#chat-input") || document.querySelector("textarea");
  }

  function grabSendBtn() {
    return (
      document.querySelector("#chat-submit") ||
      document.querySelector('button[type="submit"]')
    );
  }

  // React owns the textarea, so a bare `el.value = x` gets ignored. Go through
  // the native setter and fire a real input event so React notices.
  function writeToComposer(el, value) {
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLTextAreaElement.prototype,
      "value"
    ).set;
    setter.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function dropTranscript(text) {
    const el = grabComposer();
    if (!el) return;
    const prev = el.value || "";
    const next = prev.trim() ? prev.trimEnd() + " " + text : text;
    writeToComposer(el, next);
    el.focus();
  }

  function chooseMime() {
    const options = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/mp4",
    ];
    if (window.MediaRecorder && MediaRecorder.isTypeSupported) {
      for (const o of options) {
        if (MediaRecorder.isTypeSupported(o)) return o;
      }
    }
    return "";
  }

  // ---- mic button ---------------------------------------------------------

  function micGlyph() {
    return (
      '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" ' +
      'stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
      'stroke-linejoin="round">' +
      '<path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"></path>' +
      '<path d="M19 10v2a7 7 0 0 1-14 0v-2"></path>' +
      '<line x1="12" y1="19" x2="12" y2="23"></line>' +
      '<line x1="8" y1="23" x2="16" y2="23"></line>' +
      "</svg>"
    );
  }

  function busyGlyph() {
    return '<span class="vin-spinner" aria-hidden="true"></span>';
  }

  function paintButton(state) {
    const btn = document.getElementById("vin-mic");
    if (!btn) return;
    btn.classList.remove("vin-mic--rec", "vin-mic--busy");
    if (state === "recording") {
      btn.classList.add("vin-mic--rec");
      btn.innerHTML = micGlyph();
      btn.title = "Stop recording";
    } else if (state === "loading") {
      btn.classList.add("vin-mic--busy");
      btn.innerHTML = busyGlyph();
      btn.title = "Transcribing…";
    } else {
      btn.innerHTML = micGlyph();
      btn.title = "Speak your question";
    }
  }

  function mountButton() {
    if (document.getElementById("vin-mic")) return;
    const composer = grabComposer();
    if (!composer) return; // composer not on the page yet
    const send = grabSendBtn();

    const btn = document.createElement("button");
    btn.id = "vin-mic";
    btn.type = "button";
    btn.className = "vin-mic";
    btn.title = "Speak your question";
    btn.innerHTML = micGlyph();
    btn.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      toggle();
    });

    if (send && send.parentElement) {
      send.parentElement.insertBefore(btn, send);
    } else {
      btn.classList.add("vin-mic--float");
      (composer.parentElement || document.body).appendChild(btn);
    }
  }

  // ---- recording overlay (waveform + timer) -------------------------------

  function openOverlay() {
    closeOverlay();
    const bar = document.createElement("div");
    bar.id = "vin-bar";
    bar.className = "vin-bar";
    bar.innerHTML =
      '<button type="button" class="vin-cancel" title="Cancel">✕</button>' +
      '<canvas class="vin-wave" width="320" height="40"></canvas>' +
      '<span class="vin-timer">0:00</span>' +
      '<button type="button" class="vin-stop" title="Stop & transcribe">Stop</button>';
    document.body.appendChild(bar);

    bar.querySelector(".vin-cancel").addEventListener("click", abortCapture);
    bar.querySelector(".vin-stop").addEventListener("click", endCapture);

    placeOverlay();
    beginClock();
    paintWave();
  }

  function placeOverlay() {
    const bar = document.getElementById("vin-bar");
    const composer = grabComposer();
    if (!bar || !composer) return;
    const r = composer.getBoundingClientRect();
    bar.style.left = r.left + "px";
    bar.style.width = r.width + "px";
    bar.style.bottom = window.innerHeight - r.top + 8 + "px";
  }

  function closeOverlay() {
    const bar = document.getElementById("vin-bar");
    if (bar) bar.remove();
  }

  let clockStart = 0;
  let clockId = null;
  function beginClock() {
    clockStart = Date.now();
    clockId = setInterval(function () {
      const el = document.querySelector("#vin-bar .vin-timer");
      if (!el) return;
      const secs = Math.floor((Date.now() - clockStart) / 1000);
      el.textContent =
        Math.floor(secs / 60) + ":" + String(secs % 60).padStart(2, "0");
    }, 250);
  }
  function endClock() {
    if (clockId) clearInterval(clockId);
    clockId = null;
  }

  function paintWave() {
    const canvas = document.querySelector("#vin-bar .vin-wave");
    if (!canvas || !analyser) return;
    const ctx = canvas.getContext("2d");
    const samples = new Uint8Array(analyser.fftSize);

    function tick() {
      frameReq = requestAnimationFrame(tick);
      analyser.getByteTimeDomainData(samples);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.lineWidth = 2;
      const accent =
        getComputedStyle(document.documentElement).getPropertyValue("--vin-accent") ||
        "#e11d48";
      ctx.strokeStyle = accent.trim() || "#e11d48";
      ctx.beginPath();
      const step = canvas.width / samples.length;
      let x = 0;
      for (let i = 0; i < samples.length; i++) {
        const v = samples[i] / 128.0; // 0..2, 1 == silence
        const y = (v * canvas.height) / 2;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
        x += step;
      }
      ctx.stroke();
    }
    tick();
  }

  // ---- capture lifecycle --------------------------------------------------

  function toggle() {
    if (isRecording) endCapture();
    else beginCapture();
  }

  async function beginCapture() {
    if (isRecording) return;
    aborted = false;
    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      console.error(TAG, "mic permission denied", err);
      alert("Microphone access is blocked. Please allow it in your browser.");
      return;
    }

    const mime = chooseMime();
    buffers = [];
    try {
      recorder = mime
        ? new MediaRecorder(micStream, { mimeType: mime })
        : new MediaRecorder(micStream);
    } catch (err) {
      console.error(TAG, "MediaRecorder init failed", err);
      killStream();
      return;
    }

    recorder.ondataavailable = function (e) {
      if (e.data && e.data.size > 0) buffers.push(e.data);
    };
    recorder.onstop = onCaptured;

    // Wire up the live waveform.
    try {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      audioCtx.createMediaStreamSource(micStream).connect(analyser);
    } catch (err) {
      console.warn(TAG, "waveform unavailable", err);
    }

    recorder.start();
    isRecording = true;
    paintButton("recording");
    openOverlay();
    window.addEventListener("resize", placeOverlay);
  }

  function endCapture() {
    if (!isRecording || !recorder) return;
    isRecording = false;
    try {
      recorder.stop();
    } catch (err) {
      console.error(TAG, "stop failed", err);
    }
  }

  function abortCapture() {
    aborted = true;
    endCapture();
  }

  function onCaptured() {
    dropAnalyser();
    closeOverlay();
    endClock();
    window.removeEventListener("resize", placeOverlay);

    const mime = (recorder && recorder.mimeType) || "audio/webm";
    killStream();

    if (aborted) {
      paintButton("idle");
      buffers = [];
      return;
    }

    const blob = new Blob(buffers, { type: mime });
    buffers = [];
    if (blob.size === 0) {
      paintButton("idle");
      return;
    }
    uploadForText(blob, mime);
  }

  async function uploadForText(blob, mime) {
    paintButton("loading");
    try {
      const resp = await fetch(VOICE_URL, {
        method: "POST",
        headers: { "Content-Type": mime },
        body: blob,
      });
      const data = await resp.json().catch(function () {
        return {};
      });
      if (!resp.ok) {
        throw new Error(data.error || "Transcription failed (" + resp.status + ")");
      }
      const text = (data.text || "").trim();
      if (text) dropTranscript(text);
      else console.warn(TAG, "empty transcript");
    } catch (err) {
      console.error(TAG, err);
      alert(err.message || "Could not transcribe audio. Please try again.");
    } finally {
      paintButton("idle");
    }
  }

  // ---- teardown -----------------------------------------------------------

  function dropAnalyser() {
    if (frameReq) cancelAnimationFrame(frameReq);
    frameReq = null;
    if (audioCtx) {
      audioCtx.close().catch(function () {});
      audioCtx = null;
    }
    analyser = null;
  }

  function killStream() {
    if (micStream) {
      micStream.getTracks().forEach(function (t) {
        t.stop();
      });
      micStream = null;
    }
  }

  // ---- bootstrap ----------------------------------------------------------

  // Chainlit re-renders the composer, so keep re-attaching the button.
  new MutationObserver(function () {
    mountButton();
  }).observe(document.body, { childList: true, subtree: true });
  mountButton();
  console.log(TAG, "mic button ready");
})();
