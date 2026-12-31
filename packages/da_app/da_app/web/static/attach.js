//----------------------------------------------------------------------
// deepagent 웹 화면 — 입력창의 [+] 로 파일 붙이기 (DA-010 US4)
// - 보통 질문 · 찾는 레시피 : 파일의 내용과 색인된 문서를 함께 근거로 씀. × 로 뺄 때까지 이어 묻는 말에도 씀
// - 문서를 만드는 레시피 : 그 파일을 템플릿으로 씀 (한 번 쓰면 빠짐)
// - 파일을 붙인 뒤 레시피를 바꾸면 쓰임에 맞게 다시 보냄
// - app.js 보다 먼저 읽힘. app.js 의 recipes · recipeBox 는 누를 때 씀. 글은 textContent 로만 넣음
//----------------------------------------------------------------------
"use strict";

const attachButton = document.getElementById("attach");
const attachInput = document.getElementById("attach-input");
const attachRow = document.getElementById("attach-row");
const attachName = document.getElementById("attach-name");
const attachDrop = document.getElementById("attach-drop");
const attachHint = document.getElementById("attach-hint");
let attached = null;                    // {file, place, state, key, name} — place 'document' | 'template' | 'none', state 'reading' | 'ready' | 'bad'


function tellAttach(text, isBad) {
  attachHint.textContent = text;
  attachHint.title = text;
  attachHint.classList.toggle("wrong", Boolean(isBad));
}

// 파일 하나를 본문 그대로 보냄 -out: {status, data}
async function sendFile(path, file) {
  try {
    const response = await fetch(path, { method: "POST", headers: { "X-DA-Token": TOKEN, "X-File-Name": encodeURIComponent(file.name) }, body: file });
    return { status: response.status, data: await response.json() };
  } catch (e) {
    return { status: 0, data: {} };
  }
}

// 지금 고른 레시피에서 붙인 파일을 무엇으로 쓰는지
function placeFor(recipe) {
  if (recipe === undefined) return "document";
  if (recipe.is_web_form || recipe.is_app_recipe) return "none";
  return recipe.can_template ? "template" : "document";
}

function attachFile(file) {
  clearAttachment();
  attached = { file: file, place: "", state: "", key: "", name: file.name };
  attachName.textContent = file.name;
  attachName.title = file.name;
  attachRow.hidden = false;
  placeAttachment();
}

// 빼기 (서버에 둔 글도 지움)
function clearAttachment() {
  const old = attached;
  attached = null;
  attachRow.hidden = true;
  tellAttach("");
  if (old === null) return;
  if (old.place === "document" && old.key !== "") api("DELETE", "/api/attachments/" + encodeURIComponent(old.key));
  if (old.place === "template") forgetUploadedTemplate();
}

// 쓰임에 맞는 곳으로 보내기 => 레시피를 바꿀 때마다 불림 (이미 보냈으면 다시 보내지 않음)
async function placeAttachment() {
  if (attached === null) return;
  const target = attached;
  const place = placeFor(recipes.find(function (item) { return item.name === recipeBox.value; }));
  if (place === target.place && target.state !== "") {
    if (place === "template" && target.state === "ready") useUploadedTemplate(target.template);
    return;
  }
  target.place = place;
  target.key = "";
  if (place === "none") {
    target.state = "bad";
    tellAttach("이 레시피에는 파일을 붙일 수 없습니다", true);
    return;
  }
  target.state = "reading";
  tellAttach("읽는 중…");
  const response = await sendFile(place === "template" ? RUN_TEMPLATE + "/upload" : "/api/attachments", target.file);
  if (attached !== target || target.place !== place) return;       // 그사이 뺐거나 쓰임이 바뀜
  if (response.status !== 200) {
    target.state = "bad";
    tellAttach(response.data.error || "파일을 읽지 못했습니다", true);
    return;
  }
  target.state = "ready";
  if (place === "template") {
    target.template = response.data.template;
    target.key = target.template.key;
    useUploadedTemplate(target.template);
    tellAttach("템플릿으로 씁니다");
    return;
  }
  target.key = response.data.key;
  tellAttach("이 파일과 색인된 문서를 함께 보고 답합니다" + (response.data.is_partial ? " · 길어서 질문과 가까운 부분만 봅니다" : ""));
}

// 보내도 되는지 (읽는 중이거나 읽지 못했으면 까닭이 옆에 보임)
function canSendAttachment() {
  if (pictures.some(function (one) { return one.state === "reading"; })) {       // [bong][2026-12-31] DA-009 US8
    tellPicture("그림을 읽는 중입니다. 잠시 뒤 다시 보내 주세요", true);
    return false;
  }
  if (attached === null || attached.state === "ready") return true;
  if (attached.state === "reading") tellAttach("아직 읽는 중입니다. 잠시 뒤 다시 보내 주세요", true);
  else tellAttach((attachHint.textContent + " — × 로 뺀 뒤 보내 주세요").replace(/( — × 로 뺀 뒤 보내 주세요)+/, "$1"), true);
  return false;
}

attachButton.addEventListener("click", function () { attachInput.click(); });
attachDrop.addEventListener("click", function () {
  clearAttachment();
  questionBox.focus();
});
// [bong][2026-12-31] 여러 개를 고르면 그림은 모두, 문서는 첫 번째만 (DA-009 US8)
attachInput.addEventListener("change", function () {
  const files = Array.from(attachInput.files);
  attachInput.value = "";                                  // 같은 파일을 다시 골라도 change 가 오게
  if (files.length === 0) return;
  files.filter(isPicture).forEach(addPicture);
  const documents = files.filter(function (file) { return !isPicture(file); });
  if (documents.length > 0) attachFile(documents[0]);
  if (documents.length > 1) tellAttach("문서는 한 번에 하나만 붙일 수 있어 첫 번째만 붙였습니다", true);
  questionBox.focus();
});

//----------------------------------------------------------------------
// [bong][2026-12-31] 붙인 그림 (DA-009 US8) — 파워포인트로 저장할 때 넣음. × 로 뺄 때까지 이어 씀
//----------------------------------------------------------------------
const MAX_PICTURES = 10;                 // attachments.py 의 MAX_PICTURES 와 같음
const pictureRow = document.getElementById("picture-row");
const pictureChips = document.getElementById("picture-chips");
const pictureHint = document.getElementById("picture-hint");
let pictures = [];                       // [{name, key, state, chip}] — state 'reading' | 'ready' | 'bad'

function isPicture(file) { return /\.(png|jpe?g)$/i.test(file.name); }

function tellPicture(text, isBad) {
  pictureHint.textContent = text;
  pictureHint.title = text;
  pictureHint.classList.toggle("wrong", Boolean(isBad));
}

async function addPicture(file) {
  pictureRow.hidden = false;
  if (pictures.some(function (one) { return one.name.toLowerCase() === file.name.toLowerCase(); })) {
    tellPicture("같은 이름의 그림이 이미 있습니다: " + file.name, true);
    return;
  }
  if (pictures.length >= MAX_PICTURES) {
    tellPicture("그림은 " + MAX_PICTURES + "개까지 붙일 수 있습니다", true);
    return;
  }
  const picture = { name: file.name, key: "", state: "reading", chip: make("span", "attach-chip") };
  picture.chip.appendChild(make("span", "picture-name", file.name));
  const drop = make("button", "picture-drop", "×");
  drop.type = "button";
  drop.setAttribute("aria-label", file.name + " 빼기");
  drop.addEventListener("click", function () { dropPicture(picture); });
  picture.chip.appendChild(drop);
  pictures.push(picture);
  pictureChips.appendChild(picture.chip);
  tellPicture("읽는 중…");
  const response = await sendFile("/api/attachments", file);
  if (!pictures.includes(picture)) {                       // 그사이 뺌
    if (response.status === 200) api("DELETE", "/api/attachments/" + encodeURIComponent(response.data.key));
    return;
  }
  if (response.status !== 200) {
    dropPicture(picture);
    pictureRow.hidden = false;
    tellPicture(file.name + " — " + (response.data.error || "그림을 읽지 못했습니다"), true);
    return;
  }
  picture.state = "ready";
  picture.key = response.data.key;
  picture.name = response.data.name;
  if (pictures.every(function (one) { return one.state === "ready"; })) tellPicture("파워포인트로 저장할 때 넣습니다 (그림 속 내용은 읽지 않음)");
}

function dropPicture(picture) {
  pictures = pictures.filter(function (one) { return one !== picture; });
  picture.chip.remove();
  if (picture.key !== "") api("DELETE", "/api/attachments/" + encodeURIComponent(picture.key));
  if (pictures.length === 0) {
    pictureRow.hidden = true;
    tellPicture("");
  }
}

function clearPictures() { pictures.slice().forEach(dropPicture); }
