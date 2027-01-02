//----------------------------------------------------------------------
// deepagent 웹 화면 — 만든 그림 보기 (DA-045 US3)
// - 답 아래에 그림 + [다시 그리기] · [폴더 열기]. 서버에는 번호만 보냄
// - app.js 보다 먼저 읽힘. app.js 의 make · api · newTurn 등을 함께 씀. 글은 textContent 로만 넣음 (FR-007)
//
// 호출 예시
// showMadePicture(turn.body, { number: 1, name: "표지_AI생성.png", folder: "/…", is_picture: true });
//----------------------------------------------------------------------
"use strict";

let madePictureUrls = [];       // 만든 그림들의 임시 주소 => [새 대화] 때 메모리를 돌려줌

function showMadePicture(container, file) {
  const address = "/api/sessions/" + encodeURIComponent(sessionId) + "/files/" + file.number;
  const box = make("div", "made-picture");
  const frame = make("div", "made-picture-frame");
  const row = make("div", "saved-file");
  const name = make("span", "saved-file-name", file.name);
  name.title = file.folder + "/" + file.name;
  const againButton = make("button", "", "다시 그리기");
  const folderButton = make("button", "", "폴더 열기");
  const state = make("span", "saved-file-state");
  state.setAttribute("role", "status");
  againButton.type = "button";
  againButton.title = "같은 설명으로 한 장 더 그립니다. 승인을 다시 묻고 새 파일로 저장합니다";
  folderButton.type = "button";
  againButton.addEventListener("click", function () { drawAgain(address, state); });
  folderButton.addEventListener("click", function () { openPictureFolder(address, folderButton, state); });
  row.append(name, againButton, folderButton, state);
  box.append(frame, row);
  container.appendChild(box);
  loadMadePicture(address, frame, file.name);
}

// 그림 받기 => 토큰을 주소에 적지 않으려고 받아서 붙임
async function loadMadePicture(address, frame, name) {
  const ownSession = sessionId;
  try {
    const response = await fetch(address + "/picture", { headers: { "X-DA-Token": TOKEN } });
    if (response.status !== 200) {
      const data = await response.json();
      frame.appendChild(make("span", "muted", data.error || "그림을 열 수 없습니다"));
      return;
    }
    const picture = await response.blob();
    if (ownSession !== sessionId) return;              // 받는 사이에 [새 대화] 를 누름
    const url = URL.createObjectURL(picture);
    madePictureUrls.push(url);
    const image = make("img");
    image.alt = "AI 가 만든 그림: " + name;
    image.addEventListener("load", scrollDown);
    image.src = url;
    frame.appendChild(image);
  } catch (e) {
    frame.appendChild(make("span", "muted", "그림을 열 수 없습니다"));
  }
}

async function openPictureFolder(address, button, state) {
  button.disabled = true;
  const response = await api("POST", address + "/folder").catch(function () { return { status: 0, data: {} }; });
  button.disabled = false;
  state.textContent = response.status === 204 ? "열었습니다" : response.data.error || "폴더를 열지 못했습니다";
}

// 같은 설명으로 다시 => 새 질문처럼 아래에 이어지고, 승인 카드가 다시 나옴
async function drawAgain(address, state) {
  if (isBusy || isStartingChat) {
    state.textContent = "앞 질문이 끝난 뒤 눌러 주세요";
    return;
  }
  state.textContent = "";
  setBusy(true);
  currentTurn = newTurn("다시 그리기");
  const turn = currentTurn;
  const response = await api("POST", address + "/again").catch(function () { return { status: 0, data: {} }; });
  if (response.status === 202) {
    turn.element.querySelector(".bubble-q").textContent = response.data.question;
    return;
  }
  turn.body.appendChild(make("div", "answer error", response.data.error || "다시 그리지 못했습니다"));
  turn.summary.textContent = "보내지 못함";
  finishTurn();
}

function dropMadePictures() {
  for (const url of madePictureUrls) URL.revokeObjectURL(url);
  madePictureUrls = [];
}
