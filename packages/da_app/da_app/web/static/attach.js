//----------------------------------------------------------------------
// deepagent 웹 화면 — 입력창의 [+] 로 파일 붙이기 (DA-010 US4 · US6)
// - 붙인 파일은 내용(자료)으로 씀 : 색인된 문서와 함께 근거로 보고, × 로 뺄 때까지 이어 묻는 말에도 씀
// - [bong][2027-01-01] 여러 개를 붙이고, 그 가운데 하나를 템플릿(모양)으로 정할 수 있음 (US6)
//   => 이름표의 [템플릿으로] 를 누르거나 '두 번째 파일을 템플릿으로' 처럼 적음. 템플릿은 run_template.js 가 따로 들고 있음
// - app.js 보다 먼저 읽힘. app.js 의 recipes · chosenRecipe 는 누를 때 씀. 글은 textContent 로만 넣음
//----------------------------------------------------------------------
"use strict";

const attachButton = document.getElementById("attach");
const attachInput = document.getElementById("attach-input");
const attachRow = document.getElementById("attach-row");
const attachChips = document.getElementById("attach-chips");
const attachHint = document.getElementById("attach-hint");
// [bong][2027-01-01] 템플릿으로 쓸 수 있는 형식은 셋뿐 (FR-036) => 서버의 recipes/run_template.py 와 같음. 다른 형식은 자료로만
const TEMPLATE_FILE = /\.(pptx|hwpx|docx)$/i;
const WRONG_TEMPLATE_FORMAT = "템플릿은 pptx · hwpx · docx 파일만 쓸 수 있습니다";
const MAX_ATTACHMENTS = 5;              // da_agent/attachment.py 의 값과 같음
const MAX_USED_CHARS = 8000;            // 파일 하나일 때 한 질문에 읽는 글자 수 (attachment.py 와 같음)
const MAX_USED_CHARS_MANY = 10000;      // 여럿일 때 모두 더한 글자 수 (attachment.py 와 같음)
let attachedFiles = [];                 // [{file, name, key, chars, state, error, chip, toTemplate}] — state 'reading' | 'ready' | 'bad' | 'moving'(템플릿으로 바꾸는 중)
let leftOutNames = [];                  // 상한을 넘어 붙이지 못한 파일 이름 => 다시 고르거나 하나를 뺄 때까지 알림에 남김
let attachQueue = Promise.resolve();    // 파일을 하나씩 차례로 읽힘 => 큰 파일 여럿을 한꺼번에 풀지 않게


function tellAttach(text, isBad) {
  attachHint.textContent = text;
  attachHint.title = text;
  attachHint.classList.toggle("wrong", Boolean(isBad));
}

// 파일 하나를 본문 그대로 보냄 -out: {status, data}
// [bong][2027-01-01] -option : findsTemplate = true 면 양식 폴더의 템플릿인지도 봄 (FR-038)
async function sendFile(path, file, findsTemplate) {
  try {
    const response = await fetch(path, { method: "POST", headers: { "X-DA-Token": TOKEN, "X-File-Name": encodeURIComponent(file.name), "X-Find-Template": findsTemplate ? "1" : "0" }, body: file });
    return { status: response.status, data: await response.json() };
  } catch (e) {
    return { status: 0, data: {} };
  }
}

// 지금 고른 레시피가 템플릿을 받지 않는지 (고르지 않았으면 false)
function cannotUseTemplate() {
  const recipe = recipes.find(function (item) { return item.name === chosenRecipe; });
  return recipe !== undefined && !recipe.can_template;
}

// 지금 붙은 파일에 맞게 줄 · 단추 · 알림을 다시 맞춤 => 붙일 때, 뺄 때, 다 읽었을 때, 레시피를 바꿀 때 부름
function showAttachments() {
  const shown = attachedFiles.filter(function (one) { return one.state !== "moving"; });
  attachRow.hidden = shown.length === 0;
  const cannotUse = cannotUseTemplate();                   // 템플릿을 받지 않는 레시피면 단추를 숨김
  attachedFiles.forEach(function (one) {
    one.chip.hidden = one.state === "moving";
    one.chip.classList.toggle("bad", one.state === "bad");
    one.toTemplate.hidden = cannotUse || one.state === "bad" || one.isRecording || one.isOnServer === true;                // [bong][2027-01-01] 안 되는 형식도 단추는 둠 => 누르면 까닭을 팝업으로 (FR-037)
  });
  const bad = shown.find(function (one) { return one.state === "bad"; });
  if (bad !== undefined) {
    tellAttach(bad.name + " — " + bad.error, true);
    return;
  }
  const readingCount = shown.filter(function (one) { return one.state === "reading"; }).length;
  if (readingCount > 0) {
    tellAttach("");
    const listening = shown.find(function (one) { return one.state === "reading" && one.isRecording; });      // [bong][2027-01-01] DA-047
    if (listening !== undefined) {
      showRecordingWork(attachHint, listening);            // [bong][2027-01-02] 퍼센트와 막대도 (recording.js)
      return;
    }
    showWaiting(attachHint, shown.length === 1 ? "파일을 읽는 중" : "파일을 읽는 중 (" + (shown.length - readingCount) + "/" + shown.length + ")");
    return;
  }
  if (leftOutNames.length > 0) {
    tellAttach("파일은 " + MAX_ATTACHMENTS + "개까지 붙일 수 있습니다. 붙이지 못한 파일: " + leftOutNames.join(", "), true);
    return;
  }
  const chars = shown.reduce(function (sum, one) { return sum + one.chars; }, 0);
  const isPartial = chars > (shown.length === 1 ? MAX_USED_CHARS : MAX_USED_CHARS_MANY);
  // [bong][2027-01-01] 녹음은 문서를 만들 때 끝까지 읽음 (DA-047)
  const hasRecording = shown.some(function (one) { return one.isRecording || one.isTranscript; });
  const warnings = shown.flatMap(function (one) { return one.warnings || []; });
  const partialText = hasRecording ? " · 긴 녹음은 문서를 만들 때 처음부터 끝까지 읽습니다" : " · 길어서 질문과 가까운 부분만 봅니다";
  tellAttach((shown.length === 1 ? "이 파일과" : "파일 " + shown.length + "개와") + " 색인된 문서를 함께 보고 답합니다" + (isPartial ? partialText : "") + (warnings.length > 0 ? " · " + warnings.join(" · ") : ""));
}

// 파일 하나 붙이기
// [bong][2027-01-01] -option : staysSource = true 면 양식 폴더의 파일이어도 자료로 둠 => 템플릿에서 자료로 돌려놓을 때 (FR-038)
function attachFile(file, staysSource) {
  const name = file.name.normalize("NFC");                 // 맥의 파일 이름은 낱자로 풀려 오기도 함
  const isSame = attachedFiles.some(function (one) { return one.name === name && one.file.size === file.size && one.file.lastModified === file.lastModified; });
  if (isSame) return;                                 // 같은 파일을 또 고름
  if (attachedFiles.length >= MAX_ATTACHMENTS) {
    leftOutNames.push(name);
    showAttachments();
    return;
  }
  const one = addAttachmentChip(file, name, staysSource);
  showAttachments();
  attachQueue = attachQueue.then(function () { return readAttachment(one); });
}

// [bong][2027-01-02] 서버가 이미 읽어 둔 파일 붙이기 (DA-052 [이어서 하기]) -in : ready = {key, name, chars}
function addReadyAttachment(ready) {
  if (attachedFiles.length >= MAX_ATTACHMENTS) {
    leftOutNames.push(ready.name);
    showAttachments();
    return;
  }
  const one = addAttachmentChip(new File([], ready.name), ready.name, true);
  Object.assign(one, { key: ready.key, chars: ready.chars, state: "ready", isOnServer: true });
  showAttachments();
}

// 이름표 하나 만들어 줄에 더하기 [bong][2027-01-02] attachFile 에서 나눔 (DA-052)
function addAttachmentChip(file, name, staysSource) {
  const one = { file: file, name: name, key: "", chars: 0, state: "reading", error: "", staysSource: staysSource === true, isRecording: isRecording(file), startedAt: Date.now(), status: make("span", "attach-status"), chip: make("span", "attach-chip"), toTemplate: make("button", "chip-button", "템플릿으로") };
  const label = make("span", "attach-name", name);
  label.title = name;
  one.toTemplate.type = "button";
  one.toTemplate.title = "내용이 아니라 모양(양식)으로 씁니다";
  one.toTemplate.setAttribute("aria-label", name + " 템플릿으로 쓰기");
  one.toTemplate.addEventListener("click", function () {
    moveToTemplate(one);
    questionBox.focus();
  });
  const drop = make("button", "picture-drop", "×");
  drop.type = "button";
  drop.title = "빼기";
  drop.setAttribute("aria-label", name + " 빼기");
  drop.addEventListener("click", function () {
    dropAttachment(one);
    questionBox.focus();
  });
  [label, one.status, one.toTemplate, drop].forEach(function (part) { one.chip.appendChild(part); });
  attachedFiles.push(one);
  attachChips.appendChild(one.chip);
  return one;
}

//----------------------------------------------------------------------
// 서버에 보내 글을 읽힘
// - [bong][2027-01-01] 양식 폴더([recipes].form_dirs)에 있는 템플릿이면 처음부터 템플릿으로 둠 (FR-038)
//   => 템플릿은 하나뿐이라, 이미 정한 것이 있으면 그것을 지키고 새 파일은 자료로
//----------------------------------------------------------------------
async function readAttachment(one) {
  if (!attachedFiles.includes(one)) return;                // 차례가 오기 전에 뺌
  if (one.isRecording) return readRecording(one);          // [bong][2027-01-01] recording.js (DA-047)
  const findsTemplate = !one.staysSource && uploadedTemplate === null && TEMPLATE_FILE.test(one.name) && !cannotUseTemplate();
  const response = await sendFile("/api/attachments", one.file, findsTemplate);
  const isTemplate = response.status === 200 && response.data.is_template === true;
  if (isTemplate && attachedFiles.includes(one)) {
    one.staysSource = true;                                // 템플릿이 되지 못하면 아래에서 자료로 다시 읽음
    if (one.state === "reading" && uploadedTemplate === null) {
      const notAttached = leftOutNames;
      const isMoved = await moveToTemplate(one);
      leftOutNames = notAttached;                          // 이름표가 옮겨져도 '붙이지 못한 파일' 알림은 남김
      showAttachments();
      if (isMoved) return;
    }
    return readAttachment(one);
  }
  if (!attachedFiles.includes(one)) {                      // 읽는 사이에 뺌
    if (response.status === 200 && !isTemplate) api("DELETE", "/api/attachments/" + encodeURIComponent(response.data.key));
    return;
  }
  const isMoving = one.state === "moving";                 // 템플릿으로 바꾸는 중이면 그 표시는 그대로 둠
  if (response.status === 200) {
    one.key = response.data.key;
    one.chars = response.data.chars;
    one.isTranscript = response.data.is_recording === true;      // [bong][2027-01-01] 시각이 붙은 녹취록 (DA-047)
  } else {
    one.error = response.data.error || "파일을 읽지 못했습니다";
  }
  if (!isMoving) one.state = one.error === "" ? "ready" : "bad";
  showAttachments();
}

// 빼기 (서버에 둔 글도 지움)
function dropAttachment(one) {
  attachedFiles = attachedFiles.filter(function (other) { return other !== one; });
  one.chip.remove();
  leftOutNames = [];
  if (one.key !== "") api("DELETE", "/api/attachments/" + encodeURIComponent(one.key));
  showAttachments();
}

function clearAttachments() { attachedFiles.slice().forEach(dropAttachment); }

//----------------------------------------------------------------------
// [bong][2027-01-01] 붙인 파일 하나를 템플릿으로 바꾸기 (FR-029 · US6) => 먼저 정한 템플릿이 붙인 파일이었으면 자료로 돌려놓음
// -out: true = 템플릿으로 읽음, false = 쓸 수 없음 (까닭은 팝업에 보이고, 파일은 자료로 남음. 먼저 정한 템플릿은 그대로)
//----------------------------------------------------------------------
async function moveToTemplate(one) {
  if (!TEMPLATE_FILE.test(one.name)) {                     // [bong][2027-01-01] 형식이 다르면 보내지 않음 => 먼저 정한 템플릿을 건드리지 않게 (FR-036)
    showTemplateRefusal(one.name, WRONG_TEMPLATE_FORMAT);
    return false;
  }
  const before = uploadedTemplate;
  one.state = "moving";
  showAttachments();
  const isRead = await uploadRunTemplate(one.file);
  if (!isRead) {
    one.state = one.error !== "" ? "bad" : one.key !== "" ? "ready" : "reading";
    showAttachments();
    await restoreTemplate(before);
    return false;
  }
  dropAttachment(one);
  if (before !== null && before.file !== undefined) attachFile(before.file, true);
  return true;
}

//----------------------------------------------------------------------
// [bong][2027-01-01] 적은 말을 보고 붙인 파일 가운데 템플릿 고르기 (US6) => 문서를 만들 때만 부름
// -out: {file} = 그 파일을 템플릿으로 | {file: null} = 붙인 파일은 모두 자료 | {isUnclear, files} = 어느 것인지 물어야 함
// - [bong][2027-01-01] 템플릿으로 못 쓰는 파일(.pdf 등)을 콕 집어 말했으면 그 파일을 {file} 로 돌려줌 => moveToTemplate 이 까닭을 팝업으로 알림 (FR-037)
//----------------------------------------------------------------------
const FORM_WORD = /템플릿|탬플릿|템플렛|양식|서식|디자인/;
const FORM_FILE_NAME = /템플릿|양식|서식|template/i;                         // 이름부터 양식인 파일
const FORM_ATTACHED = /(이|첨부\S*|붙인|올린)\s*(파일|문서)?\s*(의|을|를)?\s*(양식|템플릿|서식|디자인)/;
const ONE_IS_FORM = /(하나|한\s*개|한\s*파일)\s*(는|은|를|을)?\s*(템플릿|양식|서식)/;
const NTH_IS_FORM = /(첫|두|세|네|다섯|[1-5])\s*번째\s*(파일|문서|것|거|건)?\s*(을|를|은|는)?\s*(템플릿|양식|서식)/;
const NTH_WORDS = { "첫": 0, "두": 1, "세": 2, "네": 3, "다섯": 4 };
const ABOUT_ATTACHED = /(이|첨부\S*|붙인|올린)\s*(파일|문서|자료|내용)/;
const SAID_AS_FORM = /^(pdf|hwp|docx?|pptx?|xlsx?|txt|md|html)?(파일|문서)?(을|를|은|는|의)?(템플릿|탬플릿|템플렛|양식|서식)/;      // 이름 바로 뒤 ('견적서.pdf 를 템플릿으로')
const MAX_GAP = 8;                      // 파일 이름과 '템플릿' 사이에 올 수 있는 글자 수 ('pptx를')

function squeezeName(text) { return text.normalize("NFC").toLowerCase().replace(/[\s_\-.·'"]/g, ""); }

// '발표서식_04.pptx 템플릿으로' 처럼 이름 바로 뒤에 템플릿이라는 말이 오는 파일
function findCalledFile(question, files) {
  const text = squeezeName(question);
  let best = null;
  let bestGap = MAX_GAP + 1;
  files.forEach(function (one) {
    const stem = squeezeName(one.name.replace(/\.\w+$/, ""));
    const at = text.lastIndexOf(stem);
    if (stem === "" || at < 0) return;
    const rest = text.slice(at + stem.length);
    let gap = rest.search(FORM_WORD);
    if (FORM_FILE_NAME.test(stem) && /^(pptx|docx|hwpx)?(으로|로|에맞)/.test(rest)) gap = 0;          // '노보엠시스템플릿으로'
    if (gap >= 0 && gap < bestGap) {
      best = one;
      bestGap = gap;
    }
  });
  return best;
}

// [bong][2027-01-01] 템플릿으로 못 쓰는 파일을 '견적서.pdf 를 템플릿으로' 라고 바로 부른 것 (FR-037)
// => '견적서 내용을 일러스트 템플릿으로' 는 견적서를 템플릿으로 쓰라는 말이 아니므로 이름 바로 뒤만 봄
function findWrongFile(question, wrongFiles) {
  const text = squeezeName(question);
  const called = wrongFiles.find(function (one) {
    const stem = squeezeName(one.name.replace(/\.\w+$/, ""));
    const at = text.lastIndexOf(stem);
    if (stem === "" || at < 0) return false;
    const rest = text.slice(at + stem.length);
    const isNamedForm = FORM_FILE_NAME.test(stem) && /^(pdf|hwp|docx?|xlsx?|txt|md)?(으로|로|에맞)/.test(rest);          // '보고서양식.pdf로'
    return isNamedForm || SAID_AS_FORM.test(rest);
  });
  return called === undefined ? null : called;
}

function pickAttachedForm(question) {
  const readable = attachedFiles.filter(function (one) { return one.state !== "bad"; });
  const files = readable.filter(function (one) { return TEMPLATE_FILE.test(one.name); });
  const wrongFiles = readable.filter(function (one) { return !TEMPLATE_FILE.test(one.name); });
  const called = findCalledFile(question, files);
  if (called !== null) return { file: called };
  const wrong = findWrongFile(question, wrongFiles);
  if (wrong !== null) return { file: wrong };
  const nth = question.match(NTH_IS_FORM);
  if (nth !== null) {
    const number = nth[1] in NTH_WORDS ? NTH_WORDS[nth[1]] : Number(nth[1]) - 1;
    const one = attachedFiles[number];
    if (readable.includes(one)) return { file: one };
    return files.length > 0 ? { isUnclear: true, files: files } : { file: null };
  }
  const likely = files.filter(function (one) { return FORM_FILE_NAME.test(one.name.normalize("NFC")); });
  if (FORM_ATTACHED.test(question) || ONE_IS_FORM.test(question)) {
    if (files.length === 1) return { file: files[0] };
    if (files.length === 0) return { file: readable.length > 0 ? readable[0] : null };               // '이 양식에 맞춰' 인데 쓸 수 있는 파일이 없음
    return likely.length === 1 ? { file: likely[0] } : { isUnclear: true, files: files };
  }
  if (FORM_WORD.test(question) || likely.length === 0) return { file: null };                        // 다른 템플릿을 말했거나 모두 자료
  if (attachedFiles.length === 1 && ABOUT_ATTACHED.test(question)) return { file: null };            // '이 파일 내용으로 …'
  return likely.length === 1 ? { file: likely[0] } : { isUnclear: true, files: likely };
}

// 보내도 되는지 (읽는 중이거나 읽지 못했으면 까닭이 옆에 보임)
function canSendAttachment() {
  if (pictures.some(function (one) { return one.state === "reading"; })) {       // [bong][2026-12-31] DA-009 US8
    tellPicture("그림을 읽는 중입니다. 잠시 뒤 다시 보내 주세요", true);
    return false;
  }
  if (attachedFiles.length === 0) return true;
  const recipe = recipes.find(function (item) { return item.name === chosenRecipe; });
  if (recipe !== undefined && (recipe.is_web_form || recipe.is_app_recipe)) {
    tellAttach("이 레시피에는 파일을 붙일 수 없습니다 — × 로 뺀 뒤 보내 주세요", true);
    return false;
  }
  const bad = attachedFiles.find(function (one) { return one.state === "bad"; });
  if (bad !== undefined) {
    tellAttach(bad.name + " — " + bad.error + " — × 로 뺀 뒤 보내 주세요", true);
    return false;
  }
  if (attachedFiles.every(function (one) { return one.state === "ready"; })) return true;
  tellAttach("아직 읽는 중입니다. 잠시 뒤 다시 보내 주세요", true);
  return false;
}

attachButton.addEventListener("click", function () { attachInput.click(); });
// [bong][2026-12-31] 여러 개를 고르면 모두 붙임 (DA-009 US8). [bong][2027-01-01] 문서도 여럿 (DA-010 US6)
attachInput.addEventListener("change", function () {
  const files = Array.from(attachInput.files);
  attachInput.value = "";                                  // 같은 파일을 다시 골라도 change 가 오게
  addFiles(files);
});

// [bong][2027-01-01] 고른 파일 · 끌어다 놓은 파일을 붙이기 (DA-047 에서 나눔)
function addFiles(files) {
  leftOutNames = [];
  files.filter(isPicture).forEach(addPicture);
  files.filter(function (file) { return !isPicture(file); }).forEach(function (file) { attachFile(file); });
  questionBox.focus();
}

// [bong][2027-01-01] 채팅 화면에 끌어다 놓기 (DA-047 FR-001)
const chatView = document.getElementById("view-chat");
chatView.addEventListener("dragover", function (event) {
  if (!event.dataTransfer.types.includes("Files")) return;       // 글을 끌어 옮기는 것은 그대로
  event.preventDefault();
  chatView.classList.add("dropping");
});
chatView.addEventListener("dragleave", function (event) {
  if (!chatView.contains(event.relatedTarget)) chatView.classList.remove("dropping");
});
chatView.addEventListener("drop", function (event) {
  chatView.classList.remove("dropping");
  if (event.dataTransfer.files.length === 0) return;
  event.preventDefault();
  addFiles(Array.from(event.dataTransfer.files));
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
  tellPicture("");
  showWaiting(pictureHint, "그림을 읽는 중");            // [bong][2027-01-01] DA-010 FR-027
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
