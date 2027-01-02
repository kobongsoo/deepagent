//----------------------------------------------------------------------
// deepagent 웹 화면 — 회의 녹음 붙이기 (DA-047 US1)
// - 녹음을 올리면 서버가 뒤에서 글로 바꿈. 이름표에 받아쓴 시각이 보이고, 끝나면 문서처럼 자료가 됨
// - attach.js 의 readAttachment 가 부름. api · TOKEN · sendFile · showAttachments 는 누를 때 씀
//----------------------------------------------------------------------
"use strict";

const RECORDING_TICK_MS = 1000;          // 어디까지 했는지 묻는 간격
const MAX_RECORDING_MISSES = 5;          // 서버가 이만큼 이어서 답하지 않으면 그만둠
const RECORDING_OFF = "녹음 붙이기가 꺼져 있습니다. 설정 파일(config.local.toml)의 [web.recording] 에서 enabled = true 로 켜 주세요";
let recordingWork = null;                // [bong][2027-01-02] 지금 보이는 진행 줄 {one, work} => 1초마다 막대만 고침
let recordingRule = { enabled: false, extensions: [], max_mb: 0 };


// 켜져 있으면 파일 고르는 창에서 녹음도 고를 수 있게
async function loadRecording() {
  const response = await api("GET", "/api/recordings");
  if (response.status !== 200) return;
  recordingRule = response.data;
  if (recordingRule.enabled) attachInput.accept += "," + recordingRule.extensions.join(",");
}

function isRecording(file) {
  const name = file.name.toLowerCase();
  return recordingRule.extensions.some(function (extension) { return name.endsWith(extension); });
}

// 84 → '01:24', 3784 → '1:03:04' (서버의 clock_text 와 같은 모양)
function clockText(seconds) {
  const two = function (number) { return String(number).padStart(2, "0"); };
  const hours = Math.floor(seconds / 3600);
  const rest = two(Math.floor(seconds / 60) % 60) + ":" + two(Math.floor(seconds) % 60);
  return hours > 0 ? hours + ":" + rest : rest;
}

//----------------------------------------------------------------------
// [bong][2027-01-02] 받아쓰는 진행 줄 (FR-004) => attach.js 가 줄을 새로 그릴 때 부름
// -in : box = 줄을 넣을 칸, one = 받아쓰는 녹음 (doneSec · totalSec 은 watchRecording 이 적음)
//----------------------------------------------------------------------
function showRecordingWork(box, one) {
  recordingWork = { one: one, work: showWaiting(box, "녹음을 글로 바꾸는 중", one.startedAt) };
  drawRecordingWork(one);
}

// 막대 고치기 => 다른 녹음의 줄이 보이는 중이면 그대로 둠
function drawRecordingWork(one) {
  if (recordingWork === null || recordingWork.one !== one) return;
  recordingWork.work.percent(one.doneSec || 0, one.totalSec || 0);
}

function failRecording(one, reason) {
  one.error = reason;
  one.state = "bad";
  one.status.textContent = "";
  showAttachments();
}

//----------------------------------------------------------------------
// 녹음 하나 올리기 => 다 올리면 돌아오고, 받아쓰기는 뒤에서 지켜봄 (다음 파일을 바로 올릴 수 있게)
//----------------------------------------------------------------------
async function readRecording(one) {
  if (!recordingRule.enabled) return failRecording(one, RECORDING_OFF);
  if (one.file.size > recordingRule.max_mb * 1024 * 1024) return failRecording(one, "파일이 너무 큽니다 (상한 " + recordingRule.max_mb + "MB)");
  one.status.textContent = "올리는 중";
  const response = await sendFile("/api/recordings", one.file);
  if (response.status !== 200) {
    if (attachedFiles.includes(one)) failRecording(one, response.data.error || "녹음을 올리지 못했습니다");
    return;
  }
  if (!attachedFiles.includes(one)) {                      // 올리는 사이에 뺌
    api("DELETE", "/api/attachments/" + encodeURIComponent(response.data.key));
    return;
  }
  one.key = response.data.key;                             // 이제 × 를 누르면 서버의 받아쓰기도 멈춤
  watchRecording(one);
}

async function watchRecording(one) {
  let missCount = 0;
  while (attachedFiles.includes(one)) {
    const response = await api("GET", "/api/recordings/" + encodeURIComponent(one.key));
    if (!attachedFiles.includes(one)) return;
    if (response.status === 404) return failRecording(one, response.data.error);
    missCount = response.status === 200 ? 0 : missCount + 1;
    if (missCount >= MAX_RECORDING_MISSES) return failRecording(one, "서버가 답하지 않습니다. 다시 붙여 주세요");
    if (response.status === 200) {
      const data = response.data;
      if (data.state === "failed") return failRecording(one, data.reason);
      if (data.state === "ready") {
        one.chars = data.chars;
        one.warnings = data.warnings;
        one.status.textContent = clockText(data.total_sec);
        one.state = "ready";
        showAttachments();
        return;
      }
      one.doneSec = data.done_sec;                         // [bong][2027-01-02] 막대에 씀
      one.totalSec = data.total_sec;
      drawRecordingWork(one);
      one.status.textContent = data.state === "waiting" ? "앞 녹음을 기다리는 중" : data.total_sec === 0 ? "녹음을 여는 중" : clockText(data.done_sec) + " / " + clockText(data.total_sec);
    }
    await new Promise(function (done) { setTimeout(done, RECORDING_TICK_MS); });
  }
}
