//----------------------------------------------------------------------
// deepagent 웹 화면 — 만든 음성 듣기 (DA-049 US4)
// - 답 아래에 재생 줄 + [내려받기] · [폴더 열기]. 서버에는 번호만 보냄
// - app.js 보다 먼저 읽힘. app.js 의 make · api 등을 함께 씀. 글은 textContent 로만 넣음
//
// 호출 예시
// showMadeAudio(turn.body, { number: 1, name: "안전점검_AI음성.m4a", folder: "/…", audio_sec: 165.2 });
//----------------------------------------------------------------------
"use strict";

let madeAudioUrls = [];       // 만든 음성들의 임시 주소 => [새 대화] 때 메모리를 돌려줌

function showMadeAudio(container, file) {
  const address = "/api/sessions/" + encodeURIComponent(sessionId) + "/files/" + file.number;
  const box = make("div", "made-audio");
  const frame = make("div", "made-audio-frame");
  const row = make("div", "saved-file");
  const name = make("span", "saved-file-name", file.name);
  name.title = file.folder + "/" + file.name;
  const length = make("span", "muted", workTime(Math.round(file.audio_sec)) + " · AI 가 만든 음성");
  const folderButton = make("button", "", "폴더 열기");
  const state = make("span", "saved-file-state");
  state.setAttribute("role", "status");
  folderButton.type = "button";
  folderButton.addEventListener("click", function () { openAudioFolder(address, folderButton, state); });
  row.append(name, length, folderButton, state);
  box.append(frame, row);
  container.appendChild(box);
  loadMadeAudio(address, frame, row, file.name);
}

// 음성 받기 => 토큰을 주소에 적지 않으려고 받아서 붙임
async function loadMadeAudio(address, frame, row, name) {
  const ownSession = sessionId;
  try {
    const response = await fetch(address + "/audio", { headers: { "X-DA-Token": TOKEN } });
    if (response.status !== 200) {
      const data = await response.json();
      frame.appendChild(make("span", "muted", data.error || "음성을 열 수 없습니다"));
      return;
    }
    const sound = await response.blob();
    if (ownSession !== sessionId) return;              // 받는 사이에 [새 대화] 를 누름
    const url = URL.createObjectURL(sound);
    madeAudioUrls.push(url);
    const player = make("audio");
    player.controls = true;
    player.preload = "metadata";
    player.setAttribute("aria-label", "만든 음성: " + name);
    player.src = url;
    frame.appendChild(player);
    const link = make("a", "made-audio-link", "내려받기");
    link.href = url;
    link.download = name;
    row.insertBefore(link, row.querySelector("button"));
    scrollDown();
  } catch (e) {
    frame.appendChild(make("span", "muted", "음성을 열 수 없습니다"));
  }
}

async function openAudioFolder(address, button, state) {
  button.disabled = true;
  const response = await api("POST", address + "/audio-folder").catch(function () { return { status: 0, data: {} }; });
  button.disabled = false;
  state.textContent = response.status === 204 ? "열었습니다" : response.data.error || "폴더를 열지 못했습니다";
}

function dropMadeAudios() {
  for (const url of madeAudioUrls) URL.revokeObjectURL(url);
  madeAudioUrls = [];
}
