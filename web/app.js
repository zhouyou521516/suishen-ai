(() => {
  "use strict";

  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => Array.from(document.querySelectorAll(selector));
  const app = $("#app");
  const camera = $("#camera");
  const connectionBadge = $("#connectionBadge");
  const connectionLabel = $("#connectionLabel");
  const stageFallback = $("#stageFallback");
  const fallbackEyebrow = $("#fallbackEyebrow");
  const fallbackTitle = $("#fallbackTitle");
  const fallbackDescription = $("#fallbackDescription");
  const startCallButton = $("#startCallButton");
  const callStateLabel = $("#callStateLabel");
  const callTimer = $("#callTimer");
  const liveTranscript = $("#liveTranscript");
  const answerPreview = $("#answerPreview");
  const talkButton = $("#talkButton");
  const cameraToggle = $("#cameraToggle");
  const switchCameraButton = $("#switchCameraButton");
  const hangupButton = $("#hangupButton");
  const soundToggle = $("#soundToggle");
  const chatToggle = $("#chatToggle");
  const chatPanel = $("#chatPanel");
  const closeChatButton = $("#closeChatButton");
  const newSessionButton = $("#newSessionButton");
  const messageList = $("#messageList");
  const textComposer = $("#textComposer");
  const textInput = $("#textInput");
  const settingsButton = $("#settingsButton");
  const settingsModal = $("#settingsModal");
  const settingsForm = $("#settingsForm");
  const settingsStatus = $("#settingsStatus");
  const baseUrlInput = $("#baseUrlInput");
  const apiKeyInput = $("#apiKeyInput");
  const modelInput = $("#modelInput");
  const visionModelInput = $("#visionModelInput");
  const extraHeadersInput = $("#extraHeadersInput");
  const ttsVoiceInput = $("#ttsVoiceInput");
  const ttsRateInput = $("#ttsRateInput");
  const ttsEngineSelect = $("#ttsEngineSelect");
  const browserVoiceSelect = $("#browserVoiceSelect");
  const asrEngineInput = $("#asrEngineInput");
  const asrBackendInput = $("#asrBackendInput");
  const asrQualityInput = $("#asrQualityInput");
  const voiceBargeInInput = $("#voiceBargeInInput");
  const visionPolicySelect = $("#visionPolicySelect");
  const autoListenInput = $("#autoListenInput");
  const saveDebugAudioInput = $("#saveDebugAudioInput");
  const testModelButton = $("#testModelButton");
  const resetSessionButton = $("#resetSessionButton");
  const toast = $("#toast");

  const state = {
    sessionId: getOrCreateSessionId(),
    mode: "vision",
    callActive: false,
    cameraOn: false,
    facingMode: "environment",
    cameraDeviceId: localStorage.getItem("suishen.cameraDeviceId") || "",
    videoDevices: [],
    videoTrack: null,
    audioTrack: null,
    audioContext: null,
    analyserSource: null,
    processor: null,
    processorGain: null,
    listening: false,
    captureChunks: [],
    captureStartedAt: 0,
    lastVoiceAt: 0,
    speechStarted: false,
    processing: false,
    speaking: false,
    speakingStartedAt: 0,
    playbackEpoch: 0,
    ttsEngine: "auto",
    browserVoiceURI: localStorage.getItem("suishen.browserVoice") || "",
    voiceBargeIn: true,
    visionPolicy: "smart",
    bargeChunks: [],
    bargeHits: 0,
    lastBargeAt: 0,
    audioFrameMs: 85,
    soundOn: true,
    autoListen: true,
    configured: false,
    messages: [],
    timerHandle: null,
    callStartedAt: 0,
    currentAudio: null,
    playbackResolve: null,
    toastHandle: null,
    settingsLoaded: false,
    lastSpokenText: "",
  };

  function getOrCreateSessionId() {
    let value = localStorage.getItem("suishen.sessionId");
    if (value && /^[A-Za-z0-9_-]{8,96}$/.test(value)) {
      return value;
    }
    value = createSessionId();
    localStorage.setItem("suishen.sessionId", value);
    return value;
  }

  function createSessionId() {
    if (crypto.randomUUID) {
      return crypto.randomUUID().replaceAll("-", "");
    }
    return Array.from(crypto.getRandomValues(new Uint8Array(16)))
      .map((value) => value.toString(16).padStart(2, "0"))
      .join("");
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });
    let data = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }
    if (!response.ok) {
      throw new Error(data?.error || `请求失败 (${response.status})`);
    }
    return data;
  }

  function showToast(message, type = "info", duration = 3400) {
    clearTimeout(state.toastHandle);
    toast.textContent = message;
    toast.classList.toggle("is-error", type === "error");
    toast.classList.add("is-visible");
    state.toastHandle = setTimeout(() => toast.classList.remove("is-visible"), duration);
  }

  function setIcon(button, name) {
    button.innerHTML = `<i data-lucide="${name}"></i>`;
    window.lucide?.createIcons();
  }

  function setCallButtonLabel(label, icon) {
    startCallButton.innerHTML = `<i data-lucide="${icon}"></i><span>${escapeHtml(label)}</span>`;
    window.lucide?.createIcons();
  }

  function setUiState(name) {
    app.dataset.state = name;
    app.classList.remove("is-listening", "is-thinking", "is-speaking");
    if (name === "listening") {
      app.classList.add("is-listening");
    } else if (name === "thinking") {
      app.classList.add("is-thinking");
    } else if (name === "speaking") {
      app.classList.add("is-speaking");
    }
  }

  function setCallState(label, uiState = null) {
    callStateLabel.textContent = label;
    if (uiState) {
      setUiState(uiState);
    }
  }

  function updateControls() {
    talkButton.disabled = !state.callActive || state.processing;
    cameraToggle.disabled = !state.callActive;
    switchCameraButton.disabled = !state.callActive || !state.cameraOn;
    hangupButton.disabled = !state.callActive;
    chatToggle.disabled = false;
  }

  function updateCameraUi() {
    app.classList.toggle("has-video", state.cameraOn);
    app.classList.toggle("camera-front", state.facingMode === "user");
    cameraToggle.classList.toggle("is-off", !state.cameraOn);
    setIcon(cameraToggle, state.cameraOn ? "video" : "video-off");
    if (state.callActive && !state.cameraOn) {
      stageFallback.classList.add("is-camera-off");
      fallbackEyebrow.textContent = "MICROPHONE LIVE";
      fallbackTitle.textContent = "摄像头已关闭";
      fallbackDescription.textContent = "语音连接仍然保持。";
      setCallButtonLabel("打开摄像头", "video");
    } else if (!state.callActive) {
      stageFallback.classList.remove("is-camera-off");
      fallbackEyebrow.textContent = "随身的眼睛";
      fallbackTitle.textContent = "看见，就能问";
      fallbackDescription.textContent = "视频只在你提问时取一帧，不上传整段画面。";
      setCallButtonLabel("开始视频通话", "video");
    }
    updateControls();
  }

  const VIRTUAL_CAMERA_PATTERN =
    /(virtual|ev camera|ev虚拟|obs|snap camera|manycam|droidcam|iriun|xsplit|youcam|fake|vcam|虚拟)/i;
  const FRONT_CAMERA_PATTERN = /(front|user|前置|integrated|facetime)/i;
  const BACK_CAMERA_PATTERN = /(back|rear|environment|后置|world)/i;

  function rememberCameraDevice(deviceId) {
    if (!deviceId) {
      return;
    }
    state.cameraDeviceId = deviceId;
    localStorage.setItem("suishen.cameraDeviceId", deviceId);
  }

  function forgetCameraDevice() {
    state.cameraDeviceId = "";
    localStorage.removeItem("suishen.cameraDeviceId");
  }

  async function refreshVideoDevices() {
    if (!navigator.mediaDevices?.enumerateDevices) {
      state.videoDevices = [];
      return [];
    }
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      state.videoDevices = devices
        .filter((device) => device.kind === "videoinput" && device.deviceId)
        .sort(
          (left, right) =>
            Number(VIRTUAL_CAMERA_PATTERN.test(left.label || "")) -
            Number(VIRTUAL_CAMERA_PATTERN.test(right.label || ""))
        );
    } catch (error) {
      console.warn("cannot enumerate cameras", error);
      state.videoDevices = [];
    }
    return state.videoDevices;
  }

  function preferredCameraDevice(currentTrack = null) {
    const devices = state.videoDevices;
    if (!devices.length) {
      return null;
    }
    if (state.cameraDeviceId) {
      const saved = devices.find((device) => device.deviceId === state.cameraDeviceId);
      if (saved) {
        return saved;
      }
      forgetCameraDevice();
    }
    const currentLabel = currentTrack?.label || "";
    if (currentTrack && !VIRTUAL_CAMERA_PATTERN.test(currentLabel)) {
      return null;
    }
    return (
      devices.find((device) => device.label && !VIRTUAL_CAMERA_PATTERN.test(device.label)) ||
      devices.find((device) => !VIRTUAL_CAMERA_PATTERN.test(device.label)) ||
      devices[0] ||
      null
    );
  }

  async function acquireVideoTrack(deviceId = "") {
    const video = deviceId
      ? {
          deviceId: { exact: deviceId },
          width: { ideal: 1280 },
          height: { ideal: 720 },
          frameRate: { ideal: 30, max: 30 },
        }
      : {
          facingMode: { ideal: state.facingMode },
          width: { ideal: 1280 },
          height: { ideal: 720 },
          frameRate: { ideal: 30, max: 30 },
        };
    const stream = await navigator.mediaDevices.getUserMedia({ video });
    return stream.getVideoTracks()[0] || null;
  }

  async function ensurePreferredVideoTrack(currentTrack) {
    await refreshVideoDevices();
    const desired = preferredCameraDevice(currentTrack);
    const currentId = currentTrack?.getSettings?.().deviceId || "";
    if (!desired || desired.deviceId === currentId) {
      if (currentTrack) {
        rememberCameraDevice(currentId);
      }
      return currentTrack;
    }
    try {
      const replacement = await acquireVideoTrack(desired.deviceId);
      if (!replacement) {
        return currentTrack;
      }
      currentTrack?.stop();
      rememberCameraDevice(desired.deviceId);
      return replacement;
    } catch (error) {
      console.warn("preferred camera failed, keep current", error);
      forgetCameraDevice();
      return currentTrack;
    }
  }

  function setVideoTrack(track) {
    if (state.videoTrack && state.videoTrack !== track) {
      state.videoTrack.stop();
    }
    state.videoTrack = track || null;
    state.cameraOn = Boolean(track);
    if (track) {
      const label = track.label || "";
      if (FRONT_CAMERA_PATTERN.test(label)) {
        state.facingMode = "user";
      } else if (BACK_CAMERA_PATTERN.test(label)) {
        state.facingMode = "environment";
      }
      camera.srcObject = new MediaStream([track]);
      camera.play().catch(() => {});
    } else {
      camera.srcObject = null;
    }
    updateCameraUi();
  }

  function setConnection(online, label) {
    connectionBadge.dataset.online = String(online);
    connectionLabel.textContent = label;
  }

  async function refreshHealth() {
    try {
      const data = await api("/api/health");
      state.configured = Boolean(data.configured);
      setConnection(true, state.configured ? "服务器在线" : "待配置");
    } catch (error) {
      state.configured = false;
      setConnection(false, "服务器离线");
      console.error(error);
    }
  }

  function setMode(mode) {
    if (!["chat", "vision", "pro"].includes(mode)) {
      return;
    }
    state.mode = mode;
    app.dataset.mode = mode;
    $$(".mode-button").forEach((button) => {
      const active = button.dataset.mode === mode;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", String(active));
    });
  }

  async function loadSession() {
    try {
      const data = await api(`/api/session?sessionId=${encodeURIComponent(state.sessionId)}`);
      state.messages = Array.isArray(data.session?.messages) ? data.session.messages : [];
      renderMessages();
    } catch (error) {
      state.messages = [];
      renderMessages();
      console.error(error);
    }
  }

  function formatClock(seconds) {
    const minutes = Math.floor(seconds / 60);
    const remaining = seconds % 60;
    return `${String(minutes).padStart(2, "0")}:${String(remaining).padStart(2, "0")}`;
  }

  function startCallTimer() {
    stopCallTimer();
    state.callStartedAt = Date.now();
    callTimer.textContent = "00:00";
    state.timerHandle = setInterval(() => {
      const seconds = Math.floor((Date.now() - state.callStartedAt) / 1000);
      callTimer.textContent = formatClock(seconds);
    }, 1000);
  }

  function stopCallTimer() {
    if (state.timerHandle) {
      clearInterval(state.timerHandle);
      state.timerHandle = null;
    }
    callTimer.textContent = "00:00";
  }

  async function acquireCombinedMedia() {
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error("当前页面不能访问摄像头，请通过电脑本机地址或 USB 反向转发地址打开。");
    }
    try {
      return await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: state.facingMode },
          width: { ideal: 1280 },
          height: { ideal: 720 },
          frameRate: { ideal: 30, max: 30 },
        },
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          voiceIsolation: true,
          channelCount: 1,
          googEchoCancellation: true,
          googNoiseSuppression: true,
          googAutoGainControl: true,
          googHighpassFilter: true,
        },
      });
    } catch (error) {
      console.warn("camera+mic failed, trying audio only", error);
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          voiceIsolation: true,
          channelCount: 1,
          googEchoCancellation: true,
          googNoiseSuppression: true,
          googAutoGainControl: true,
          googHighpassFilter: true,
        },
      });
      stream.__cameraDenied = true;
      return stream;
    }
  }

  async function startCall() {
    if (state.callActive) {
      await enableCamera();
      return;
    }
    setCallState("正在连接", "thinking");
    startCallButton.disabled = true;
    try {
      const stream = await acquireCombinedMedia();
      let videoTrack = stream.getVideoTracks()[0] || null;
      const audioTrack = stream.getAudioTracks()[0] || null;
      if (!audioTrack) {
        stream.getTracks().forEach((track) => track.stop());
        throw new Error("没有取得麦克风权限");
      }
      if (videoTrack) {
        videoTrack = await ensurePreferredVideoTrack(videoTrack);
      }
      state.callActive = true;
      state.audioTrack = audioTrack;
      if (videoTrack) {
        setVideoTrack(videoTrack);
        await camera.play().catch(() => {});
      } else {
        state.videoTrack = null;
        state.cameraOn = false;
        camera.srcObject = null;
      }
      setupAudioGraph(new MediaStream([audioTrack]));
      app.classList.add("call-active");
      stageFallback.classList.remove("is-camera-off");
      startCallTimer();
      setCallState("已连接", "idle");
      updateCameraUi();
      if (!videoTrack || stream.__cameraDenied) {
        showToast("摄像头未授权，语音仍可使用", "error");
      }
      audioTrack.addEventListener("ended", () => {
        if (state.callActive) {
          hangup("麦克风已断开");
        }
      });
    } catch (error) {
      console.error(error);
      setCallState("连接失败", "idle");
      showToast(error.message || "无法启动摄像头和麦克风", "error", 5200);
    } finally {
      startCallButton.disabled = false;
    }
  }

  async function enableCamera() {
    if (!state.callActive) {
      await startCall();
      return;
    }
    if (state.cameraOn) {
      return;
    }
    startCallButton.disabled = true;
    try {
      let videoTrack = await acquireVideoTrack();
      if (!videoTrack) {
        throw new Error("没有取得摄像头权限");
      }
      videoTrack = await ensurePreferredVideoTrack(videoTrack);
      setVideoTrack(videoTrack);
      await camera.play().catch(() => {});
    } catch (error) {
      showToast(error.message || "无法打开摄像头", "error");
    } finally {
      startCallButton.disabled = false;
    }
  }

  function disableCamera() {
    state.videoTrack?.stop();
    state.videoTrack = null;
    state.cameraOn = false;
    camera.srcObject = null;
    updateCameraUi();
  }

  async function toggleCamera() {
    if (!state.callActive) {
      return;
    }
    if (state.cameraOn) {
      disableCamera();
      setCallState("语音连接中", state.speaking ? "speaking" : "idle");
    } else {
      await enableCamera();
      if (state.cameraOn) {
        setCallState("已连接", "idle");
      }
    }
  }

  async function switchCamera() {
    if (!state.callActive || !state.cameraOn) {
      return;
    }
    switchCameraButton.disabled = true;
    try {
      await refreshVideoDevices();
      const devices = state.videoDevices;
      if (devices.length > 1) {
        const currentId = state.videoTrack?.getSettings?.().deviceId || "";
        const currentIndex = devices.findIndex((device) => device.deviceId === currentId);
        const next = devices[(currentIndex + 1 + devices.length) % devices.length];
        state.videoTrack?.stop();
        state.videoTrack = null;
        state.cameraOn = false;
        const track = await acquireVideoTrack(next.deviceId);
        if (!track) {
          throw new Error("没有取得摄像头权限");
        }
        rememberCameraDevice(next.deviceId);
        setVideoTrack(track);
        showToast(`已切换：${next.label || "摄像头"}`);
      } else {
        state.facingMode = state.facingMode === "environment" ? "user" : "environment";
        state.videoTrack?.stop();
        state.videoTrack = null;
        state.cameraOn = false;
        const track = await acquireVideoTrack();
        if (!track) {
          throw new Error("没有取得摄像头权限");
        }
        setVideoTrack(track);
        showToast("只有一个可用摄像头");
      }
    } catch (error) {
      showToast(error.message || "切换摄像头失败", "error");
      if (!state.cameraOn) {
        await enableCamera();
      }
    } finally {
      switchCameraButton.disabled = !state.callActive || !state.cameraOn;
      updateCameraUi();
    }
  }

  function setupAudioGraph(stream) {
    try {
      state.processor?.disconnect();
      state.processorGain?.disconnect();
      state.analyserSource?.disconnect();
      state.audioContext?.close().catch(() => {});
    } catch {
      // Rebuilding the graph is best-effort.
    }

    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    let context;
    try {
      context = new AudioContextClass({ sampleRate: 16000, latencyHint: "interactive" });
    } catch {
      context = new AudioContextClass();
    }
    const source = context.createMediaStreamSource(stream);
    const frameSize = context.sampleRate >= 32000 ? 2048 : 1024;
    const processor = context.createScriptProcessor(frameSize, 1, 1);
    const gain = context.createGain();
    gain.gain.value = 0;
    source.connect(processor);
    processor.connect(gain);
    gain.connect(context.destination);
    processor.onaudioprocess = onAudioProcess;
    state.audioContext = context;
    state.analyserSource = source;
    state.processor = processor;
    state.processorGain = gain;
    state.audioFrameMs = (frameSize / context.sampleRate) * 1000;
  }

  function onAudioProcess(event) {
    const input = event.inputBuffer.getChannelData(0);
    const now = performance.now();
    if (!state.listening) {
      if (state.speaking && state.voiceBargeIn) {
        watchForBargeIn(input, now);
      }
      return;
    }
    state.captureChunks.push(new Float32Array(input));
    let sum = 0;
    for (let index = 0; index < input.length; index += 1) {
      sum += input[index] * input[index];
    }
    const rms = Math.sqrt(sum / input.length);
    if (rms > 0.016) {
      state.speechStarted = true;
      state.lastVoiceAt = now;
    }
    const elapsed = now - state.captureStartedAt;
    if (state.speechStarted && now - state.lastVoiceAt > 900) {
      finishListening(true);
    } else if (!state.speechStarted && elapsed > 7500) {
      finishListening(false);
    } else if (elapsed > 30000) {
      finishListening(true);
    }
  }

  function audioRms(input) {
    let sum = 0;
    for (let index = 0; index < input.length; index += 1) {
      sum += input[index] * input[index];
    }
    return Math.sqrt(sum / input.length);
  }

  function watchForBargeIn(input, now) {
    state.bargeChunks.push(new Float32Array(input));
    const keepFrames = Math.max(8, Math.ceil(1400 / state.audioFrameMs));
    if (state.bargeChunks.length > keepFrames) {
      state.bargeChunks.splice(0, state.bargeChunks.length - keepFrames);
    }
    if (now - state.speakingStartedAt < 900) {
      return;
    }
    const rms = audioRms(input);
    if (rms > 0.045) {
      state.bargeHits += 1;
      state.lastBargeAt = now;
    } else {
      state.bargeHits = Math.max(0, state.bargeHits - 2);
    }
    if (state.bargeHits >= 5) {
      const seedFrames = Math.ceil(700 / state.audioFrameMs);
      const seedChunks = state.bargeChunks.slice(-seedFrames);
      const durationMs = seedChunks.length * state.audioFrameMs;
      state.bargeChunks = [];
      state.bargeHits = 0;
      showToast("检测到你在说话，已停止回答", "info", 1800);
      startListening({ chunks: seedChunks, durationMs });
    }
  }

  async function startListening(seed = null) {
    if (!state.callActive || state.processing || state.listening) {
      return;
    }
    if (!state.configured) {
      openSettings();
      showToast("先填写 API Key", "error");
      return;
    }
    if (!state.audioTrack || state.audioTrack.readyState !== "live") {
      showToast("麦克风没有连接", "error");
      return;
    }
    stopPlayback();
    try {
      if (state.audioContext?.state === "suspended") {
        await state.audioContext.resume();
      }
    } catch {
      // The capture graph will report another error if audio cannot resume.
    }
    const now = performance.now();
    state.captureChunks = Array.isArray(seed?.chunks) ? seed.chunks.slice() : [];
    state.captureStartedAt = now - (seed?.durationMs || 0);
    state.lastVoiceAt = now;
    state.speechStarted = Boolean(seed?.chunks?.length);
    state.bargeChunks = [];
    state.bargeHits = 0;
    state.listening = true;
    liveTranscript.textContent = "我在听…";
    answerPreview.textContent = "";
    setCallState("我在听", "listening");
    setIcon(talkButton, "square");
    updateControls();
  }

  async function finishListening(shouldSend) {
    if (!state.listening) {
      return;
    }
    state.listening = false;
    const elapsed = performance.now() - state.captureStartedAt;
    const chunks = state.captureChunks;
    state.captureChunks = [];
    setIcon(talkButton, "mic");
    if (!shouldSend || elapsed < 350 || chunks.length === 0) {
      liveTranscript.textContent = "";
      setCallState("已连接", "idle");
      updateControls();
      return;
    }

    setCallState("正在识别", "thinking");
    const sampleRate = state.audioContext?.sampleRate || 48000;
    const wav = encodeWav(chunks, sampleRate, 16000);
    try {
      const result = await api("/api/recognize", {
        method: "POST",
        body: JSON.stringify({ audio: arrayBufferToBase64(wav) }),
      });
      const text = String(result.text || "").trim();
      if (!text) {
        throw new Error("没有听清");
      }
      liveTranscript.textContent = text;
      await askAssistant(text, { fromVoice: true, includeFrame: shouldAttachFrame(text) });
    } catch (error) {
      console.error(error);
      liveTranscript.textContent = "";
      setCallState("已连接", "idle");
      showToast(error.message || "没有听清，再说一次", "error");
      updateControls();
    }
  }

  function mergeFloat32(chunks) {
    const length = chunks.reduce((total, chunk) => total + chunk.length, 0);
    const merged = new Float32Array(length);
    let offset = 0;
    for (const chunk of chunks) {
      merged.set(chunk, offset);
      offset += chunk.length;
    }
    return merged;
  }

  function downsampleBuffer(buffer, inputRate, outputRate) {
    if (outputRate >= inputRate) {
      return buffer;
    }
    const ratio = inputRate / outputRate;
    const outputLength = Math.round(buffer.length / ratio);
    const output = new Float32Array(outputLength);
    for (let index = 0; index < outputLength; index += 1) {
      const start = Math.floor(index * ratio);
      const end = Math.min(buffer.length, Math.floor((index + 1) * ratio));
      let sum = 0;
      let count = 0;
      for (let cursor = start; cursor < end; cursor += 1) {
        sum += buffer[cursor];
        count += 1;
      }
      output[index] = count ? sum / count : 0;
    }
    return output;
  }

  function encodeWav(chunks, inputRate, outputRate) {
    const merged = mergeFloat32(chunks);
    const samples = downsampleBuffer(merged, inputRate, outputRate);
    const buffer = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buffer);
    writeAscii(view, 0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    writeAscii(view, 8, "WAVE");
    writeAscii(view, 12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, outputRate, true);
    view.setUint32(28, outputRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeAscii(view, 36, "data");
    view.setUint32(40, samples.length * 2, true);
    let offset = 44;
    for (const sample of samples) {
      const clamped = Math.max(-1, Math.min(1, sample));
      view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
      offset += 2;
    }
    return buffer;
  }

  function writeAscii(view, offset, text) {
    for (let index = 0; index < text.length; index += 1) {
      view.setUint8(offset + index, text.charCodeAt(index));
    }
  }

  function arrayBufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    const parts = [];
    const chunkSize = 0x8000;
    for (let offset = 0; offset < bytes.length; offset += chunkSize) {
      parts.push(String.fromCharCode(...bytes.subarray(offset, offset + chunkSize)));
    }
    return btoa(parts.join(""));
  }

  function shouldAttachFrame(text) {
    if (!state.callActive || !state.cameraOn || state.mode === "chat") {
      return false;
    }
    if (state.visionPolicy === "off") {
      return false;
    }
    if (state.visionPolicy === "always") {
      return true;
    }
    const visualQuery =
      /(看|画面|图像|图片|照片|镜头|屏幕|这个|那个|这里|那里|上面|前面|手上|桌上|颜色|文字|什么字|读一下|认得|识别|长什么样|多大|几个人|表情|环境|周围|穿什么)/;
    if (visualQuery.test(text || "")) {
      return true;
    }
    return state.mode === "vision" && !state.messages.some((message) => message.hasImage);
  }

  function captureFrame() {
    if (!state.cameraOn || !state.videoTrack || camera.readyState < 2) {
      return null;
    }
    const sourceWidth = camera.videoWidth;
    const sourceHeight = camera.videoHeight;
    if (!sourceWidth || !sourceHeight) {
      return null;
    }
    const scale = Math.min(1, 896 / Math.max(sourceWidth, sourceHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(sourceWidth * scale);
    canvas.height = Math.round(sourceHeight * scale);
    const context = canvas.getContext("2d");
    if (state.facingMode === "user") {
      context.translate(canvas.width, 0);
      context.scale(-1, 1);
    }
    context.drawImage(camera, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.72);
  }

  async function askAssistant(text, options = {}) {
    if (state.processing) {
      return;
    }
    if (!state.configured) {
      openSettings();
      showToast("先完成模型设置", "error");
      return;
    }
    state.processing = true;
    updateControls();
    setCallState("正在思考", "thinking");
    answerPreview.textContent = "";

    const image = options.includeFrame ? captureFrame() : null;
    if (image) {
      setCallState("已抓取画面，正在分析", "thinking");
      answerPreview.textContent = "已抓取当前画面，正在结合问题分析…";
    }
    const userMessage = {
      role: "user",
      content: text,
      mode: state.mode,
      hasImage: Boolean(image),
      image,
      createdAt: Date.now() / 1000,
    };
    state.messages.push(userMessage);
    renderMessages();

    try {
      const data = await api("/api/chat", {
        method: "POST",
        body: JSON.stringify({
          sessionId: state.sessionId,
          text,
          mode: state.mode,
          image,
          voice: Boolean(options.fromVoice),
        }),
      });
      const assistantMessage = {
        role: "assistant",
        content: data.answer,
        mode: state.mode,
        model: data.model,
        usedVision: Boolean(data.usedVision),
        toolEvents: data.toolEvents || [],
        latencyMs: data.latencyMs,
        createdAt: Date.now() / 1000,
      };
      state.messages.push(assistantMessage);
      renderMessages();
      liveTranscript.textContent = "";
      answerPreview.textContent = data.answer;
      setCallState("回答完成", "idle");
      state.processing = false;
      updateControls();
      if (state.soundOn && (options.fromVoice || state.callActive)) {
        await speakAnswer(data.answer);
      }
    } catch (error) {
      console.error(error);
      state.messages.pop();
      renderMessages();
      setCallState("请求失败", "idle");
      showToast(error.message || "模型请求失败", "error", 5600);
      if (/API Key|配置/.test(error.message || "")) {
        openSettings();
      }
    } finally {
      state.processing = false;
      updateControls();
      if (!state.speaking) {
        setCallState(state.callActive ? "已连接" : "待机", "idle");
      }
      if (state.callActive && state.autoListen) {
        scheduleNextListen();
      }
    }
  }

  function stopPlayback() {
    state.playbackEpoch += 1;
    if (state.playbackResolve) {
      const resolve = state.playbackResolve;
      state.playbackResolve = null;
      resolve();
    }
    if (state.currentAudio) {
      try {
        state.currentAudio.pause();
        state.currentAudio.currentTime = 0;
      } catch {
        // Ignore a media element that has already ended.
      }
      state.currentAudio = null;
    }
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    state.speaking = false;
    state.speakingStartedAt = 0;
    state.bargeChunks = [];
    state.bargeHits = 0;
  }

  async function speakAnswer(text) {
    stopPlayback();
    const epoch = state.playbackEpoch;
    state.speaking = true;
    state.speakingStartedAt = performance.now();
    state.bargeChunks = [];
    state.bargeHits = 0;
    setCallState("正在说 · 直接说话可打断", "speaking");
    const plain = String(text || "")
      .replace(/```[\s\S]*?```/g, " ")
      .replace(/[#*_>`~|]/g, " ")
      .replace(/\[(.*?)\]\((.*?)\)/g, "$1")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 4500);
    if (!plain) {
      state.speaking = false;
      return;
    }
    state.lastSpokenText = plain;
    try {
      const engine = state.ttsEngine === "windows" ? "windows" : "browser";
      if (engine === "browser") {
        const spoken = await browserSpeak(plain, epoch);
        if (spoken || epoch !== state.playbackEpoch) {
          return;
        }
      }
      const data = await api("/api/tts", {
        method: "POST",
        body: JSON.stringify({ text: plain }),
      });
      if (epoch !== state.playbackEpoch) {
        return;
      }
      await playAudioUrl(data.url, epoch);
    } catch (error) {
      if (epoch !== state.playbackEpoch) {
        return;
      }
      console.warn("server TTS failed, using browser speech", error);
      await browserSpeak(plain, epoch);
    } finally {
      state.speaking = false;
      state.currentAudio = null;
      if (!state.listening && !state.processing) {
        setCallState(state.callActive ? "已连接" : "待机", "idle");
        if (state.callActive && state.autoListen) {
          scheduleNextListen();
        }
      }
      updateControls();
    }
  }

  function playAudioUrl(url, epoch = state.playbackEpoch) {
    return new Promise((resolve, reject) => {
      if (epoch !== state.playbackEpoch) {
        resolve();
        return;
      }
      const audio = new Audio(url);
      let settled = false;
      const finish = () => {
        if (settled) {
          return;
        }
        settled = true;
        state.playbackResolve = null;
        resolve();
      };
      state.currentAudio = audio;
      state.playbackResolve = finish;
      audio.onended = finish;
      audio.onerror = () => {
        if (!settled) {
          settled = true;
          state.playbackResolve = null;
          reject(new Error("音频播放失败"));
        }
      };
      audio.play().catch((error) => {
        if (!settled) {
          settled = true;
          state.playbackResolve = null;
          reject(error);
        }
      });
    });
  }

  function loadBrowserVoices() {
    return new Promise((resolve) => {
      if (!("speechSynthesis" in window)) {
        resolve([]);
        return;
      }
      const existing = window.speechSynthesis.getVoices();
      if (existing.length) {
        resolve(existing);
        return;
      }
      let settled = false;
      const finish = () => {
        if (settled) {
          return;
        }
        settled = true;
        resolve(window.speechSynthesis.getVoices());
      };
      window.speechSynthesis.addEventListener("voiceschanged", finish, { once: true });
      setTimeout(finish, 1200);
    });
  }

  function pickBrowserVoice(voices) {
    if (!voices.length) {
      return null;
    }
    if (state.browserVoiceURI) {
      const chosen = voices.find((voice) => voice.voiceURI === state.browserVoiceURI);
      if (chosen) {
        return chosen;
      }
    }
    const chinese = voices.filter(
      (voice) => /^zh([-_]|$)/i.test(voice.lang) || /chinese|中文|普通话|国语/i.test(voice.name),
    );
    if (!chinese.length) {
      return null;
    }
    const score = (voice) => {
      const name = voice.name.toLowerCase();
      let value = voice.localService ? 8 : 0;
      if (/xiaoxiao|晓晓/.test(name)) value += 100;
      if (/yunxi|云希/.test(name)) value += 92;
      if (/xiaoyi|晓伊/.test(name)) value += 88;
      if (/huihui|慧慧/.test(name)) value += 80;
      if (/huawei|华为/.test(name)) value += 76;
      if (/tingting|婷婷/.test(name)) value += 70;
      if (/google/.test(name)) value += 55;
      if (/natural|neural/.test(name)) value += 45;
      if (/-cn$/i.test(voice.lang)) value += 12;
      return value;
    };
    return chinese.sort((left, right) => score(right) - score(left))[0];
  }

  function populateBrowserVoices(voices) {
    if (!browserVoiceSelect) {
      return;
    }
    const chinese = voices.filter(
      (voice) => /^zh([-_]|$)/i.test(voice.lang) || /chinese|中文|普通话|国语/i.test(voice.name),
    );
    const current = state.browserVoiceURI;
    browserVoiceSelect.innerHTML = "";
    const autoOption = document.createElement("option");
    autoOption.value = "";
    autoOption.textContent = chinese.length ? "自动选择最自然的中文音色" : "系统默认（未发现中文音色）";
    browserVoiceSelect.appendChild(autoOption);
    chinese.forEach((voice) => {
      const option = document.createElement("option");
      option.value = voice.voiceURI;
      option.textContent = `${voice.name} (${voice.lang})`;
      browserVoiceSelect.appendChild(option);
    });
    if (current && chinese.some((voice) => voice.voiceURI === current)) {
      browserVoiceSelect.value = current;
    }
  }

  async function browserSpeak(text, epoch = state.playbackEpoch) {
    if (!("speechSynthesis" in window)) {
      return false;
    }
    const voices = await loadBrowserVoices();
    if (epoch !== state.playbackEpoch) {
      return false;
    }
    populateBrowserVoices(voices);
    const voice = pickBrowserVoice(voices);
    if (!voice && state.ttsEngine === "auto") {
      return false;
    }
    return new Promise((resolve) => {
      let settled = false;
      let started = false;
      let startTimer = null;
      let maxTimer = null;
      const finish = (spoken) => {
        if (settled) {
          return;
        }
        settled = true;
        clearTimeout(startTimer);
        clearTimeout(maxTimer);
        if (!spoken && "speechSynthesis" in window) {
          window.speechSynthesis.cancel();
        }
        state.playbackResolve = null;
        resolve(Boolean(spoken));
      };
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = "zh-CN";
      utterance.rate = 1.02;
      utterance.pitch = 1;
      utterance.volume = 1;
      if (voice) {
        utterance.voice = voice;
        utterance.lang = voice.lang || "zh-CN";
      }
      utterance.onstart = () => {
        started = true;
        clearTimeout(startTimer);
      };
      utterance.onend = () => finish(true);
      utterance.onerror = () => finish(false);
      state.playbackResolve = () => finish(false);
      window.speechSynthesis.cancel();
      startTimer = setTimeout(() => {
        if (!started) {
          finish(false);
        }
      }, 2500);
      maxTimer = setTimeout(() => {
        if (started) {
          window.speechSynthesis.cancel();
          finish(true);
        }
      }, Math.max(12000, Math.min(90000, text.length * 220)));
      setTimeout(() => {
        if (settled) {
          return;
        }
        try {
          window.speechSynthesis.speak(utterance);
        } catch {
          finish(false);
        }
      }, 30);
    });
  }

  function scheduleNextListen() {
    if (!state.callActive || !state.autoListen || state.processing) {
      return;
    }
    setTimeout(() => {
      if (state.callActive && !state.listening && !state.processing && !state.speaking) {
        startListening();
      }
    }, 500);
  }

  async function hangup(reason = "") {
    state.listening = false;
    state.callActive = false;
    state.cameraOn = false;
    state.captureChunks = [];
    stopPlayback();
    state.videoTrack?.stop();
    state.audioTrack?.stop();
    state.videoTrack = null;
    state.audioTrack = null;
    camera.srcObject = null;
    try {
      state.processor?.disconnect();
      state.processorGain?.disconnect();
      state.analyserSource?.disconnect();
      await state.audioContext?.close();
    } catch {
      // The audio graph may already be closed.
    }
    state.audioContext = null;
    state.processor = null;
    state.processorGain = null;
    state.analyserSource = null;
    app.classList.remove("call-active");
    stageFallback.classList.remove("is-camera-off");
    stopCallTimer();
    setCallState(reason || "已结束", "idle");
    liveTranscript.textContent = "";
    answerPreview.textContent = "";
    setIcon(talkButton, "mic");
    updateCameraUi();
    updateControls();
  }

  function renderMessages() {
    messageList.innerHTML = "";
    if (!state.messages.length) {
      const empty = document.createElement("div");
      empty.className = "empty-chat";
      empty.textContent = "还没有对话";
      messageList.appendChild(empty);
      return;
    }
    const fragment = document.createDocumentFragment();
    for (const message of state.messages) {
      const item = document.createElement("article");
      item.className = `message message-${message.role === "user" ? "user" : "assistant"}`;

      const meta = document.createElement("div");
      meta.className = "message-meta";
      const modeName = { chat: "聊天", vision: "看画面", pro: "专业" }[message.mode] || "";
      const time = message.createdAt
        ? new Date(Number(message.createdAt) * 1000).toLocaleTimeString("zh-CN", {
            hour: "2-digit",
            minute: "2-digit",
          })
        : "";
      meta.textContent = [modeName, time].filter(Boolean).join(" · ");

      const body = document.createElement("div");
      body.className = "message-body";
      if (message.role === "assistant") {
        body.innerHTML = renderMarkdown(message.content || "");
      } else {
        body.textContent = message.content || "";
      }
      if (message.image) {
        const image = document.createElement("img");
        image.src = message.image;
        image.alt = "提问时的画面";
        body.appendChild(image);
      }

      item.append(meta, body);
      if (message.toolEvents?.length) {
        const note = document.createElement("span");
        note.className = "tool-note";
        note.innerHTML = `<i data-lucide="wrench"></i><span>${escapeHtml(
          message.toolEvents.map((event) => event.name).join("、")
        )}</span>`;
        item.appendChild(note);
      }
      fragment.appendChild(item);
    }
    messageList.appendChild(fragment);
    messageList.scrollTop = messageList.scrollHeight;
    window.lucide?.createIcons();
  }

  function escapeHtml(value) {
    return String(value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function renderMarkdown(value) {
    let text = escapeHtml(value);
    const codeBlocks = [];
    text = text.replace(/```(?:[a-zA-Z0-9_-]+)?\n?([\s\S]*?)```/g, (_, code) => {
      const token = `@@CODE${codeBlocks.length}@@`;
      codeBlocks.push(`<pre><code>${code.trim()}</code></pre>`);
      return token;
    });
    text = text.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    text = text.replace(/^###\s+(.+)$/gm, "<strong>$1</strong>");
    text = text.replace(/^##\s+(.+)$/gm, "<strong>$1</strong>");
    text = text.replace(/^#\s+(.+)$/gm, "<strong>$1</strong>");
    text = text.replace(/^\s*[-*]\s+(.+)$/gm, "<li>$1</li>");
    text = text.replace(/(<li>[\s\S]*?<\/li>)(?!\s*<li>)/g, "<ul>$1</ul>");
    const paragraphs = text.split(/\n{2,}/).map((block) => {
      if (/<(ul|pre|ol|li)/.test(block) || /^@@CODE\d+@@$/.test(block.trim())) {
        return block;
      }
      return `<p>${block.replace(/\n/g, "<br>")}</p>`;
    });
    let html = paragraphs.join("");
    codeBlocks.forEach((code, index) => {
      html = html.replace(`@@CODE${index}@@`, code);
    });
    return html;
  }

  function openChat(open = true) {
    app.classList.toggle("chat-open", open);
    chatPanel.setAttribute("aria-hidden", String(!open));
    if (open) {
      closeChatButton.focus({ preventScroll: true });
      messageList.scrollTop = messageList.scrollHeight;
    }
  }

  async function sendTextMessage() {
    const text = textInput.value.trim();
    if (!text) {
      return;
    }
    textInput.value = "";
    resizeComposer();
    openChat(true);
    await askAssistant(text, { fromVoice: false, includeFrame: shouldAttachFrame(text) });
  }

  function resizeComposer() {
    textInput.style.height = "auto";
    textInput.style.height = Math.min(130, textInput.scrollHeight) + "px";
  }

  async function openSettings() {
    settingsModal.hidden = false;
    settingsStatus.textContent = "正在读取设置…";
    try {
      const data = await api("/api/settings");
      applySettings(data.settings);
      const asrLabel =
        data.settings.asrActiveBackend === "faster-whisper"
          ? "faster-whisper"
          : data.settings.asrActive === "whisper"
            ? "Whisper"
            : "SAPI";
      const keyLabel = data.settings.apiKeyConfigured ? "密钥已保存" : "尚未保存 API Key";
      settingsStatus.textContent = `${keyLabel} · 识别 ${asrLabel} · API 工具 ${data.settings.toolCount || 0} 个`;
      state.settingsLoaded = true;
      if (data.settings.apiKeyConfigured) {
        baseUrlInput.focus();
      } else {
        apiKeyInput.focus();
      }
    } catch (error) {
      settingsStatus.textContent = error.message;
    }
  }

  function closeSettings() {
    settingsModal.hidden = true;
  }

  function applySettings(settings) {
    baseUrlInput.value = settings.baseUrl || "";
    apiKeyInput.value = "";
    apiKeyInput.placeholder = settings.apiKeyConfigured ? "已保存，留空不修改" : "输入 API Key";
    modelInput.value = settings.model || "";
    visionModelInput.value = settings.visionModel || "";
    const headerKeys = Array.isArray(settings.extraHeaderKeys) ? settings.extraHeaderKeys : [];
    extraHeadersInput.value = headerKeys.length ? "" : "{}";
    extraHeadersInput.placeholder = headerKeys.length
      ? `已配置：${headerKeys.join(", ")}；留空保持，输入 {} 清除`
      : "可选；输入 JSON 对象";
    ttsVoiceInput.value = settings.ttsVoice || "Microsoft Huihui Desktop";
    ttsRateInput.value = settings.ttsRate ?? 1;
    ttsEngineSelect.value = settings.ttsEngine || "auto";
    asrEngineInput.value = settings.asrEngine || "auto";
    asrBackendInput.value = settings.asrBackend || "auto";
    asrQualityInput.value = settings.asrQuality || "balanced";
    voiceBargeInInput.checked = settings.voiceBargeIn !== false;
    visionPolicySelect.value = settings.visionPolicy || "smart";
    autoListenInput.checked = Boolean(settings.autoListen);
    saveDebugAudioInput.checked = Boolean(settings.saveDebugAudio);
    state.ttsEngine = settings.ttsEngine || "auto";
    state.voiceBargeIn = settings.voiceBargeIn !== false;
    state.visionPolicy = settings.visionPolicy || "smart";
    state.autoListen = Boolean(settings.autoListen);
  }

  async function saveSettings({ close = true, quiet = false } = {}) {
    let extraHeaders = null;
    const headerText = extraHeadersInput.value.trim();
    if (headerText) {
      try {
        const parsed = JSON.parse(headerText);
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          extraHeaders = parsed;
        } else {
          throw new Error("额外请求头必须是 JSON 对象");
        }
      } catch (error) {
        settingsStatus.textContent = error.message;
        if (!quiet) {
          showToast(error.message, "error");
        }
        throw error;
      }
    }
    const payload = {
      baseUrl: baseUrlInput.value.trim(),
      model: modelInput.value.trim(),
      visionModel: visionModelInput.value.trim(),
      ttsEngine: ttsEngineSelect.value,
      ttsVoice: ttsVoiceInput.value.trim(),
      ttsRate: Number(ttsRateInput.value || 1),
      asrEngine: asrEngineInput.value,
      asrBackend: asrBackendInput.value,
      asrQuality: asrQualityInput.value,
      autoListen: autoListenInput.checked,
      voiceBargeIn: voiceBargeInInput.checked,
      visionPolicy: visionPolicySelect.value,
      saveDebugAudio: saveDebugAudioInput.checked,
    };
    if (headerText === "{}") {
      payload.clearExtraHeaders = true;
    } else if (extraHeaders && Object.keys(extraHeaders).length) {
      payload.extraHeaders = extraHeaders;
    }
    if (apiKeyInput.value.trim()) {
      payload.apiKey = apiKeyInput.value.trim();
    }
    settingsStatus.textContent = "正在保存…";
    const data = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    applySettings(data.settings);
    state.configured = Boolean(data.settings.apiKeyConfigured);
    state.autoListen = Boolean(data.settings.autoListen);
    state.voiceBargeIn = data.settings.voiceBargeIn !== false;
    state.visionPolicy = data.settings.visionPolicy || "smart";
    await refreshHealth();
    const asrLabel =
      data.settings.asrActiveBackend === "faster-whisper"
        ? "faster-whisper"
        : data.settings.asrActive === "whisper"
          ? "Whisper"
          : "SAPI";
    settingsStatus.textContent = `设置已保存 · 识别 ${asrLabel} · API 工具 ${data.settings.toolCount || 0} 个`;
    if (!quiet) {
      showToast("设置已保存");
    }
    if (close) {
      closeSettings();
    }
    return data.settings;
  }

  async function testModel() {
    testModelButton.disabled = true;
    settingsStatus.textContent = "正在测试模型…";
    try {
      await saveSettings({ close: false, quiet: true });
      const data = await api("/api/test-model", { method: "POST", body: "{}" });
      settingsStatus.textContent = `连接正常 · ${data.latencyMs} ms · ${data.answer || ""}`;
    } catch (error) {
      settingsStatus.textContent = error.message;
      showToast(error.message, "error");
    } finally {
      testModelButton.disabled = false;
    }
  }

  async function resetConversation() {
    try {
      await api("/api/reset", {
        method: "POST",
        body: JSON.stringify({ sessionId: state.sessionId }),
      });
      state.messages = [];
      renderMessages();
      state.sessionId = createSessionId();
      localStorage.setItem("suishen.sessionId", state.sessionId);
      liveTranscript.textContent = "";
      answerPreview.textContent = "";
      showToast("已开始新对话");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  function bindEvents() {
    startCallButton.addEventListener("click", () => {
      if (state.callActive && !state.cameraOn) {
        enableCamera();
      } else {
        startCall();
      }
    });

    talkButton.addEventListener("click", () => {
      if (state.speaking) {
        stopPlayback();
        startListening();
      } else if (state.listening) {
        finishListening(true);
      } else {
        startListening();
      }
    });

    cameraToggle.addEventListener("click", toggleCamera);
    switchCameraButton.addEventListener("click", switchCamera);
    hangupButton.addEventListener("click", () => hangup("已结束"));

    soundToggle.addEventListener("click", () => {
      state.soundOn = !state.soundOn;
      soundToggle.classList.toggle("is-off", !state.soundOn);
      soundToggle.setAttribute("aria-label", state.soundOn ? "关闭声音" : "打开声音");
      setIcon(soundToggle, state.soundOn ? "volume-2" : "volume-x");
      if (!state.soundOn) {
        stopPlayback();
      }
    });

    chatToggle.addEventListener("click", () => openChat(!app.classList.contains("chat-open")));
    closeChatButton.addEventListener("click", () => openChat(false));
    newSessionButton.addEventListener("click", resetConversation);

    $$(".mode-button").forEach((button) => {
      button.addEventListener("click", () => setMode(button.dataset.mode));
    });

    textComposer.addEventListener("submit", (event) => {
      event.preventDefault();
      sendTextMessage();
    });
    textInput.addEventListener("input", resizeComposer);
    textInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendTextMessage();
      }
    });

    settingsButton.addEventListener("click", openSettings);
    $$("[data-close-settings]").forEach((element) => {
      element.addEventListener("click", closeSettings);
    });
    settingsForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      try {
        await saveSettings({ close: true });
      } catch (error) {
        showToast(error.message, "error");
      }
    });
    testModelButton.addEventListener("click", testModel);
    resetSessionButton.addEventListener("click", resetConversation);
    browserVoiceSelect?.addEventListener("change", () => {
      state.browserVoiceURI = browserVoiceSelect.value;
      if (state.browserVoiceURI) {
        localStorage.setItem("suishen.browserVoice", state.browserVoiceURI);
      } else {
        localStorage.removeItem("suishen.browserVoice");
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if (!settingsModal.hidden) {
          closeSettings();
        } else if (app.classList.contains("chat-open")) {
          openChat(false);
        }
      }
    });

    window.addEventListener("pagehide", () => {
      state.videoTrack?.stop();
      state.audioTrack?.stop();
    });
  }

  async function init() {
    window.lucide?.createIcons();
    bindEvents();
    if ("speechSynthesis" in window) {
      const refreshVoices = () => populateBrowserVoices(window.speechSynthesis.getVoices());
      window.speechSynthesis.addEventListener("voiceschanged", refreshVoices);
      loadBrowserVoices().then(refreshVoices);
    }
    setMode(state.mode);
    updateCameraUi();
    updateControls();
    await Promise.all([refreshHealth(), loadSession()]);
    if ("serviceWorker" in navigator && location.protocol === "http:") {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    document.documentElement.dataset.ready = "1";
  }

  init().catch((error) => {
    console.error(error);
    showToast("页面初始化失败", "error");
    document.documentElement.dataset.ready = "error";
  });
})();
