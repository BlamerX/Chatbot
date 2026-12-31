// Local Piper TTS playback queue and Whisper STT microphone dictation.

function setMicrophoneState(recording) {
  const button = el("mic");
  setIcon(button, recording ? "microphone" : "microphoneOff");
  button.setAttribute("aria-pressed", String(recording));
  button.setAttribute("aria-label", recording ? "Stop recording" : "Start microphone recording");
  button.title = recording ? "Listening — click to stop" : "Microphone off — click to dictate";
}
setMicrophoneState(false);
let activeAudio = null,
  activeSpeaker = null;
let voiceReplies = false,
  voiceSession = 0,
  voiceQueue = Promise.resolve(),
  voiceAudio = null,
  voicePending = 0,
  voicePaused = false,
  voiceResume = null,
  voiceComplete = null;
function speakerState(button, state) {
  if (!button) return;
  setIcon(
    button,
    state === "playing" ? "pause" : state === "paused" ? "play" : "speaker",
  );
  const label =
    state === "playing"
      ? "Pause reading"
      : state === "paused"
        ? "Resume reading"
        : "Read aloud";
  button.title = label;
  button.setAttribute("aria-label", label);
}
function syncVoiceButtons() {
  document.querySelectorAll("[data-voice-session]").forEach((button) => {
    if (Number(button.dataset.voiceSession) === voiceSession) {
      speakerState(
        button,
        voicePending > 0 ? (voicePaused ? "paused" : "playing") : "idle",
      );
    } else if (button !== activeSpeaker) speakerState(button, "idle");
  });
}
function setVoiceReplies(value) {
  voiceReplies = value;
  if (!value) cancelVoiceQueue();
}
function cancelVoiceQueue() {
  voiceSession++;
  voicePending = 0;
  voicePaused = false;
  voiceResume?.();
  voiceResume = null;
  voiceComplete?.();
  voiceComplete = null;
  voiceQueue = Promise.resolve();
  if (voiceAudio) {
    voiceAudio.pause();
    URL.revokeObjectURL(voiceAudio.src);
    voiceAudio = null;
  }
  syncVoiceButtons();
}
function toggleAutomaticVoice() {
  if (voicePending < 1) return;
  voicePaused = !voicePaused;
  if (voicePaused) voiceAudio?.pause();
  else {
    voiceResume?.();
    voiceResume = null;
    if (voiceAudio)
      voiceAudio.play().catch(() => {
        voiceComplete?.();
      });
  }
  syncVoiceButtons();
}
function queueVoice(text, session) {
  if (!voiceReplies || session !== voiceSession || !text.trim()) return;
  const clean = text.replace(/\[\d+:[^\]]+\]/g, "").trim();
  if (!clean) return;
  voicePending++;
  syncVoiceButtons();
  const pendingAudio = fetch("/api/voice/speak", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: clean }),
  })
    .then((response) => (response.ok ? response.blob() : null))
    .catch(() => null);
  voiceQueue = voiceQueue.then(async () => {
    let audio = null;
    try {
      const blob = await pendingAudio;
      if (!blob || session !== voiceSession || !voiceReplies) return;
      if (voicePaused)
        await new Promise((resolve) => {
          voiceResume = resolve;
        });
      if (session !== voiceSession || !voiceReplies) return;
      audio = new Audio(URL.createObjectURL(blob));
      voiceAudio = audio;
      await new Promise((resolve, reject) => {
        voiceComplete = resolve;
        audio.onended = resolve;
        audio.onerror = reject;
        audio.play().catch(reject);
      });
    } catch (e) {
      el("status").textContent = "Spoken playback was unavailable.";
    } finally {
      if (audio) URL.revokeObjectURL(audio.src);
      if (voiceAudio === audio) voiceAudio = null;
      if (session === voiceSession) {
        voiceComplete = null;
        voicePending = Math.max(0, voicePending - 1);
        syncVoiceButtons();
      }
    }
  });
}
function resetSpeaker() {
  if (activeSpeaker) {
    speakerState(activeSpeaker, "idle");
    activeSpeaker = null;
  }
}
function stopSpeech() {
  if (activeAudio) {
    activeAudio.pause();
    URL.revokeObjectURL(activeAudio.src);
    activeAudio = null;
  }
  resetSpeaker();
}
async function playPiper(answer, button) {
  if (activeSpeaker === button && activeAudio) {
    if (activeAudio.paused) {
      await activeAudio.play();
      speakerState(button, "playing");
    } else {
      activeAudio.pause();
      speakerState(button, "paused");
    }
    return;
  }
  cancelVoiceQueue();
  stopSpeech();
  activeSpeaker = button;
  speakerState(button, "playing");
  try {
    const text = answer.replace(/\[\d+:[^\]]+\]/g, "").trim();
    const response = await fetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (!response.ok) {
      const error = await response.json();
      throw Error(error.error);
    }
    const blob = await response.blob();
    if (activeSpeaker !== button) return;
    const audio = new Audio(URL.createObjectURL(blob));
    activeAudio = audio;
    audio.onended = () => {
      if (activeAudio === audio) stopSpeech();
    };
    audio.onerror = () => {
      if (activeAudio === audio) {
        stopSpeech();
        el("status").textContent = "Audio playback failed.";
      }
    };
    await audio.play();
  } catch (e) {
    if (activeSpeaker === button) {
      stopSpeech();
      el("status").textContent = e.message;
    }
  }
}
let recorder = null,
  recordingStream = null,
  recordTimer = null,
  transcriptionTimer = null,
  recordingDone = null,
  resolveRecording = null;
async function finishRecording() {
  if (!recorder) return;
  if (recorder.state === "recording") recorder.stop();
  if (recordingDone) await recordingDone;
}

el("mic").onclick = async () => {
  if (recorder && recorder.state === "recording") {
    recorder.stop();
    return;
  }
  if (recorder) return;
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    el("status").textContent =
      "Microphone recording requires a supported browser and HTTPS or localhost.";
    return;
  }
  try {
    const chat = conversations[active];
    const original = el("query").value.trim();
    cancelVoiceQueue();
    stopSpeech();
    setVoiceReplies(false);
    recordingStream = await navigator.mediaDevices.getUserMedia({
      audio: true,
    });
    const localRecorder = new MediaRecorder(recordingStream);
    recorder = localRecorder;
    recordingDone = new Promise((resolve) => {
      resolveRecording = resolve;
    });
    const chunks = [];
    let pending = null,
      stopped = false,
      lastText = "",
      lastBytes = 0;
    async function transcribeSnapshot(final = false) {
      if (pending) {
        if (!final) return;
        await pending;
      }
      const blob = new Blob(chunks, {
        type: localRecorder.mimeType || "audio/webm",
      });
      if (!blob.size || (!final && blob.size === lastBytes)) return;
      lastBytes = blob.size;
      pending = (async () => {
        try {
          const response = await fetch("/api/voice/transcribe", {
            method: "POST",
            headers: {
              "Content-Type": blob.type || "application/octet-stream",
            },
            body: blob,
          });
          const data = await response.json();
          if (!response.ok) throw Error(data.error);
          if (conversations[active] !== chat) return;
          if (data.text && data.text.trim()) {
            lastText = data.text.trim();
            el("query").value = [original, lastText].filter(Boolean).join(" ");
            chat.voiceNext = true;
          }
          if (final)
            el("status").textContent = lastText ? "" : "No speech detected.";
        } catch (e) {
          if (final && conversations[active] === chat)
            el("status").textContent = e.message;
        }
      })();
      await pending;
      pending = null;
    }
    localRecorder.ondataavailable = (e) => {
      if (e.data.size) chunks.push(e.data);
    };
    localRecorder.onstart = () => {
      setMicrophoneState(true);
      el("status").textContent = "Listening and transcribing…";
      transcriptionTimer = setInterval(() => {
        if (!stopped && chunks.length) transcribeSnapshot(false);
      }, 1600);
      recordTimer = setTimeout(() => {
        if (localRecorder.state === "recording") localRecorder.stop();
      }, 60000);
    };
    localRecorder.onstop = async () => {
      stopped = true;
      clearInterval(transcriptionTimer);
      clearTimeout(recordTimer);
      recordingStream?.getTracks().forEach((track) => track.stop());
      recordingStream = null;
      setMicrophoneState(false);
      el("status").textContent = "Finalizing transcription…";
      try {
        await transcribeSnapshot(true);
        if (conversations[active] === chat) el("query").focus();
      } finally {
        recorder = null;
        resolveRecording?.();
        recordingDone = null;
        resolveRecording = null;
      }
    };
    localRecorder.onerror = () => {
      stopped = true;
      clearInterval(transcriptionTimer);
      clearTimeout(recordTimer);
      recordingStream?.getTracks().forEach((track) => track.stop());
      recordingStream = null;
      recorder = null;
      resolveRecording?.();
      recordingDone = null;
      resolveRecording = null;
      setMicrophoneState(false);
      el("status").textContent = "Microphone recording failed.";
    };
    localRecorder.start(500);
  } catch (e) {
    recordingStream?.getTracks().forEach((track) => track.stop());
    recordingStream = null;
    recorder = null;
    resolveRecording?.();
    recordingDone = null;
    resolveRecording = null;
    el("status").textContent = "Microphone access unavailable.";
  }
};
