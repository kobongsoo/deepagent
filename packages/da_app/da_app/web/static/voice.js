//----------------------------------------------------------------------
// deepagent 웹 화면 — 입력창의 마이크로 말해서 적기 (DA-010 US5)
// - 누르고 말한 뒤 다시 누르면 말한 글이 커서 자리에 들어감. 저절로 보내지 않음. Esc = 버리기, Enter = 끝내고 글로 바꾸기
// - 소리는 이 서버(/api/voice)로만 보냄. 브라우저의 음성 인식(SpeechRecognition)은 소리를 외부로 보내므로 쓰지 않음
// - 말하는 동안 2초마다 지금까지의 소리를 글로 바꿔 흐리게 미리 보임. 끝나면 전체를 다시 바꿔 넣음
// - 마이크는 말하는 동안만 켬
// - app.js 보다 먼저 읽힘. app.js 의 questionBox · api · TOKEN 은 누를 때 씀
//----------------------------------------------------------------------
"use strict";

const VOICE_RATE = 16000;                 // 받아쓰기 서버가 받는 소리 (1초에 16,000개)
const PREVIEW_MS = 2000;                  // 미리 보기 간격
const PREVIEW_MAX_SEC = 30;               // 이보다 길게 말하면 미리 보기를 멈춤 (매번 처음부터 바꾸므로)
const voiceButton = document.getElementById("voice");
const voiceRow = document.getElementById("voice-row");
const voiceLevel = document.getElementById("voice-level");
const voiceHint = document.getElementById("voice-hint");
const voicePreview = document.getElementById("voice-preview");
let voiceMaxSec = 120;
let voiceState = "idle";                  // 'idle' | 'starting'(마이크 허락 기다림) | 'listening' | 'writing'
let voiceTake = null;                     // 지금 녹음 {stream, recorder, context, timer, chunks, previewAt, isPreviewing, isDropped}


function tellVoice(text, isBad) {
  voiceHint.textContent = text;
  voiceHint.title = text;
  voiceHint.classList.toggle("wrong", Boolean(isBad));
  voiceRow.hidden = text === "";
}

function showPreview(text) {
  voicePreview.textContent = text;
  voicePreview.hidden = text === "";
  voicePreview.scrollTop = voicePreview.scrollHeight;
}

function setVoiceState(state) {
  voiceState = state;
  const isListening = state === "listening";
  const label = isListening ? "말하기 끝내기" : "말로 입력하기";
  voiceButton.classList.toggle("listening", isListening);
  voiceButton.setAttribute("aria-pressed", String(isListening));
  voiceButton.setAttribute("aria-label", label);
  voiceButton.title = label;
  voiceButton.disabled = state === "writing";
  voiceLevel.hidden = !isListening;
}

// 켜져 있을 때만 버튼을 보임
async function loadVoice() {
  const response = await api("GET", "/api/voice");
  if (response.status !== 200 || response.data.enabled !== true) return;
  voiceMaxSec = response.data.max_sec;
  voiceButton.hidden = false;
}

function micProblem(error) {
  if (error.name === "NotAllowedError") return "마이크를 쓸 수 없습니다. 주소창의 자물쇠에서 마이크를 허용하고, 맥은 [개인정보 보호 및 보안 > 마이크]에서도 브라우저를 켜 주세요";
  if (error.name === "NotFoundError") return "마이크를 찾지 못했습니다. 마이크를 연결해 주세요";
  if (error.name === "NotReadableError") return "마이크를 열지 못했습니다. 다른 프로그램이 쓰고 있는지 봐 주세요";
  return "이 브라우저에서는 마이크를 쓸 수 없습니다";
}

//----------------------------------------------------------------------
// 말하기 시작
//----------------------------------------------------------------------
async function startVoice() {
  const take = { stream: null, recorder: null, context: null, timer: 0, chunks: [], previewAt: 0, isPreviewing: false, isDropped: false };
  voiceTake = take;
  setVoiceState("starting");
  tellVoice("마이크를 켜는 중… 브라우저가 물으면 허용해 주세요");
  try {
    // 1) 마이크 켜기 => 물음 창이 떠 있는 동안 Esc 로 그만둘 수 있음
    take.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    if (take.isDropped) {
      closeMic(take);
      return;
    }
    // 2) 녹음
    take.recorder = new MediaRecorder(take.stream);
    take.recorder.addEventListener("dataavailable", function (event) { take.chunks.push(event.data); previewVoice(take); });
    take.recorder.addEventListener("stop", function () { finishVoice(take); });       // 버튼 · 시간 끝 · 마이크가 빠짐 모두 여기로
    take.recorder.start(500);                              // 0.5초마다 조각을 받음 (미리 보기용)
    showListening(take);
  } catch (e) {
    closeMic(take);
    if (take.isDropped) return;
    voiceTake = null;
    setVoiceState("idle");
    tellVoice(micProblem(e), true);
  }
}

// 시간과 소리 크기 보이기 (0.1초마다)
function showListening(take) {
  take.context = new AudioContext();
  const meter = take.context.createAnalyser();
  take.context.createMediaStreamSource(take.stream).connect(meter);
  const wave = new Float32Array(meter.fftSize);
  const startedAt = Date.now();
  take.previewAt = startedAt;
  take.startedAt = startedAt;
  setVoiceState("listening");
  function show() {
    const seconds = Math.floor((Date.now() - startedAt) / 1000);
    if (seconds >= voiceMaxSec) {
      stopVoice();
      return;
    }
    meter.getFloatTimeDomainData(wave);
    let power = 0;
    for (const value of wave) power += value * value;
    voiceLevel.value = Math.min(1, Math.sqrt(power / wave.length) * 3);               // 평소 말소리에 절반쯤 차게
    const clock = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
    tellVoice("듣는 중 " + clock + " · 다시 누르면 글로 바꿉니다 · Esc 로 버리기");
  }
  show();
  take.timer = setInterval(show, 100);
}

// 지금까지 말한 것을 미리 보임 => 실패하면 조용히 넘어감 (끝날 때 전체를 다시 바꿈)
async function previewVoice(take) {
  const now = Date.now();
  if (voiceState !== "listening" || take !== voiceTake || take.isPreviewing) return;
  if (now - take.previewAt < PREVIEW_MS || now - take.startedAt > PREVIEW_MAX_SEC * 1000) return;
  take.previewAt = now;
  take.isPreviewing = true;
  try {
    const answer = await askText(take);
    const isStillListening = voiceState === "listening" && take === voiceTake;
    if (answer.status === 200 && isStillListening) showPreview(answer.data.text);
  } catch (e) {
    // 아직 풀 수 없는 조각 => 다음 차례에
  }
  take.isPreviewing = false;
}

// 녹음한 소리를 서버로 보내 글로 -out: {status, data}
async function askText(take) {
  const sound = await toWav(new Blob(take.chunks, { type: take.recorder.mimeType }));
  const response = await fetch("/api/voice", { method: "POST", headers: { "X-DA-Token": TOKEN, "Content-Type": "audio/wav" }, body: sound });
  return { status: response.status, data: await response.json() };
}

// 마이크 끄기 (브라우저의 녹음 표시도 꺼짐)
function closeMic(take) {
  clearInterval(take.timer);
  if (take.stream !== null) take.stream.getTracks().forEach(function (track) { track.stop(); });
  if (take.context !== null) take.context.close();
  take.stream = take.context = null;
}

function stopVoice() {
  if (voiceState === "listening" && voiceTake.recorder.state !== "inactive") voiceTake.recorder.stop();
}

// 버리기 (글로 바꾸는 중이면 나온 글을 넣지 않음)
function dropVoice() {
  const take = voiceTake;
  if (take === null) return;
  take.isDropped = true;
  voiceTake = null;
  if (take.recorder !== null && take.recorder.state !== "inactive") take.recorder.stop();
  closeMic(take);
  setVoiceState("idle");
  tellVoice("");
  showPreview("");
}

//----------------------------------------------------------------------
// 말하기 끝 → WAV → 글
//----------------------------------------------------------------------
async function finishVoice(take) {
  closeMic(take);
  if (take.isDropped) return;
  setVoiceState("writing");
  tellVoice("글로 바꾸는 중");                           // 칸을 보이게 한 뒤
  showWaiting(voiceHint, "글로 바꾸는 중");              // [bong][2027-01-01] DA-010 FR-027
  let answer = { status: 0, data: { error: "소리를 보내지 못했습니다. 다시 눌러 주세요" } };
  try {
    answer = await askText(take);
  } catch (e) {
    // 연결이 끊겼거나 소리를 풀지 못함 => 위의 까닭을 보임
  }
  if (take.isDropped) return;                              // 그사이 Esc
  voiceTake = null;
  setVoiceState("idle");
  showPreview("");
  if (answer.status !== 200) {
    tellVoice(answer.data.error || "글로 바꾸지 못했습니다", true);
    return;
  }
  putVoiceText(answer.data.text);
}

// 브라우저가 녹음한 소리(webm · mp4) → 16kHz 모노 16비트 WAV
async function toWav(blob) {
  const decoder = new OfflineAudioContext(1, 1, VOICE_RATE);          // 풀면서 16kHz 로 바꿔 줌
  const sound = await decoder.decodeAudioData(await blob.arrayBuffer());
  const samples = sound.getChannelData(0);
  const length = Math.min(samples.length, voiceMaxSec * VOICE_RATE);
  const view = new DataView(new ArrayBuffer(44 + length * 2));
  function word(at, text) {
    for (let index = 0; index < text.length; index += 1) view.setUint8(at + index, text.charCodeAt(index));
  }
  word(0, "RIFF");
  view.setUint32(4, 36 + length * 2, true);
  word(8, "WAVEfmt ");
  view.setUint32(16, 16, true);                            // 모양 칸의 크기
  view.setUint16(20, 1, true);                             // 1 = 눌러 담지 않은 소리
  view.setUint16(22, 1, true);                             // 모노
  view.setUint32(24, VOICE_RATE, true);
  view.setUint32(28, VOICE_RATE * 2, true);                // 1초의 바이트
  view.setUint16(32, 2, true);                             // 하나의 바이트
  view.setUint16(34, 16, true);                            // 하나의 비트
  word(36, "data");
  view.setUint32(40, length * 2, true);
  for (let index = 0; index < length; index += 1) {
    const value = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(44 + index * 2, Math.round(value * 32767), true);
  }
  return view.buffer;
}

// 커서 자리에 넣기 (골라 둔 글이 있으면 바꿈). 앞뒤 글과 붙지 않게 한 칸 띔
function putVoiceText(text) {
  const start = questionBox.selectionStart;
  const end = questionBox.selectionEnd;
  const before = questionBox.value.slice(0, start);
  const after = questionBox.value.slice(end);
  let added = text;
  if (before !== "" && !/\s$/.test(before)) added = " " + added;
  if (after !== "" && !/^\s/.test(after)) added = added + " ";
  const room = questionBox.maxLength - before.length - after.length;
  const isCut = added.length > room;
  if (isCut) added = added.slice(0, Math.max(0, room));
  questionBox.setRangeText(added, start, end, "end");
  questionBox.dispatchEvent(new Event("input", { bubbles: true }));
  tellVoice(isCut ? "입력창이 가득 차 뒷부분은 넣지 못했습니다" : "", isCut);
  questionBox.focus();
}

// 보내도 되는지 => 말하는 중이면 끝내고 글로 바꾸기만 함
function canSendVoice() {
  if (voiceState === "idle") {
    tellVoice("");
    return true;
  }
  stopVoice();
  return false;
}

voiceButton.addEventListener("click", function () {
  if (voiceState === "idle") startVoice();
  else if (voiceState === "listening") stopVoice();
});
document.addEventListener("keydown", function (event) {
  if (event.key !== "Escape" || voiceState === "idle") return;
  event.preventDefault();
  dropVoice();
  questionBox.focus();
});
