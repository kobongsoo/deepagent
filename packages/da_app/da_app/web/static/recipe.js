//----------------------------------------------------------------------
// deepagent 웹 화면 [레시피] 탭 (DA-044) — 빌드 없는 JS
// - 말하기 → 초안과 기준 → 시험 → 저장. 상태는 서버가 들고, 여기는 읽어 와서 보이기만 함 => 새로 고쳐도 이어짐
// - 문서 · 모델 글은 모두 textContent 나 입력 칸의 value 로만 넣음 => HTML 로 해석하지 않음
// - 칸마다 '무엇을 그렸는지'를 기억해 바뀐 칸만 다시 그림 => 고치던 글이 지워지지 않게
// - app.js 의 make · api · TOKEN · evidenceBody, find.js 의 $ · button · say · views · showTab · endingIn 을 함께 씀
//----------------------------------------------------------------------
"use strict";

//----------------------------------------------------------------------
// 전역 값
//----------------------------------------------------------------------
const MAKER = "/api/recipe-maker";
const MAKER_POLL_MS = 500;              // 일하는 동안 상태를 묻는 사이
const EDIT_STAGES = ["review", "passed", "failed", "unknown"];
const STATE_WORDS = { wait: "기다림", run: "도는 중", pass: "통과", fail: "불합격", unknown: "판정 못 함" };
const ROLE_WORDS = { normal: "", final: "마지막 확인용", absent: "문서에 없는 주제" };

let makerState = null;                  // 서버가 마지막으로 알려 준 것
let makerTimer = null;
let makerTurn = 0;                      // 늦게 온 앞 답이 새 답을 덮지 않게 세는 번호
const drawnKeys = {};                   // 칸 이름 → 마지막으로 그린 내용
let templateItems = [];                 // 고치는 중인 템플릿 항목 [{name, required, columns}]
let draftItems = [];                    // 고치는 중인 초안 항목
let draftTools = [];                    // 남긴 도구 [{name, label}]
let templateWay = "none";             // 'none' · 'named' · 'upload' · 'path' · 'text'


//----------------------------------------------------------------------
// 상태 받아 오기 · 요청 보내기
//----------------------------------------------------------------------
async function loadMaker() {
  clearTimeout(makerTimer);
  const turn = ++makerTurn;
  let response = null;
  try { response = await api("GET", MAKER); } catch (e) { response = null; }
  if (turn !== makerTurn) return;
  if (response === null || response.status !== 200) {
    if (makerState !== null) {                          // 켜져 있던 탭 => 잠깐 끊긴 것일 수 있어 다시 물음
      say($("maker-error"), "서버와 연결이 끊겼습니다. 다시 확인하는 중입니다", true);
      makerTimer = setTimeout(loadMaker, 3000);
    }
    return;
  }
  say($("maker-error"), "");
  showMaker(response.data);
}

// 요청을 보내고 돌아온 상태를 보임. 안 되면 까닭을 보이고 false (고치던 글은 그대로)
async function sendMaker(path, body) {
  let response = null;
  try { response = await api("POST", MAKER + path, body === undefined ? {} : body); } catch (e) { response = { status: 500, data: {} }; }
  if (response.status >= 400) {
    say($("maker-error"), response.data.error || "하지 못했습니다. 서버가 켜져 있는지 확인해 주세요", true);
    return null;
  }
  say($("maker-error"), "");
  if (response.status === 204) loadMaker();
  else {
    makerTurn += 1;
    showMaker(response.data);
  }
  return response.data;
}

// 칸의 내용이 앞에서 그린 것과 같으면 true
function isDrawn(name, value) {
  const key = JSON.stringify(value);
  if (drawnKeys[name] === key) return true;
  drawnKeys[name] = key;
  return false;
}

//----------------------------------------------------------------------
// [bong][2026-12-31] 간단히 만들기 (US7) — 말 한 줄 → 만드는 방법 → 저장
// - wantDetail : 시작 화면을 자세히로 볼지, wantTemplate : 만들 때부터 템플릿을 붙일지, showDetail : 간단히 만든 것의 단계 글 · 시험 결과를 펼쳤는지
//----------------------------------------------------------------------
let wantDetail = false;
let wantTemplate = false;
let showDetail = false;

// 지금 화면이 간단한 화면인지
function isQuickView(data) {
  const isStart = data.stage === "idle" || data.stage === "saved";
  return isStart ? !wantDetail : data.is_quick;
}

// 시작 화면의 칸을 간단히 · 자세히에 맞춤
function drawMode(data) {
  const isQuick = isQuickView(data);
  $("maker-steps").hidden = isQuick;
  $("template-ways").hidden = isQuick && !wantTemplate;
  $("template-way-text").hidden = isQuick;
  $("quick-attach").hidden = !isQuick || wantTemplate;
  $("maker-text-title").textContent = isQuick ? "어떤 레시피를 만들까요?" : "어떤 일을 맡길까요?";
  $("maker-text").placeholder = isQuick ? "예: 교육 보고서 초안 레시피 만들어줘" : "예: 출장 결과보고 초안 쓰는 레시피 만들어줘";
  $("template-title").textContent = isQuick ? "문서 템플릿 (지난번에 쓴 비슷한 문서도 됩니다)" : "문서 템플릿 (없어도 됩니다)";
  $("maker-mode").textContent = isQuick ? "자세히 만들기" : "간단히 만들기";
}

$("maker-mode").addEventListener("click", function () {
  wantDetail = !wantDetail;
  drawnKeys.template = undefined;                          // 같은 템플릿도 모양이 다르므로 다시 그림
  resetTemplateWay();
  showMaker(makerState);
});
$("quick-attach").addEventListener("click", function () {
  wantTemplate = true;
  document.querySelector('input[name="template-way"][value="upload"]').checked = true;
  chooseWay("upload");
});

async function startQuick() {
  const text = $("maker-text").value.trim();
  let problem = "";
  if (text === "") problem = "어떤 레시피를 만들지 적어 주세요 (예: 교육 보고서 초안 레시피 만들어줘)";
  else if (templateWay !== "none" && makerState.template === null) problem = "템플릿으로 쓸 문서를 먼저 골라 주세요. 없으면 [없음]을 고르세요";
  if (problem !== "") {
    say($("maker-error"), problem, true);
    return;
  }
  showDetail = false;
  $("maker-make").disabled = true;                         // 양식으로 바꾸는 동안 두 번 눌리지 않게
  $("quick-note").value = "";
  $("quick-topic").value = "";
  if (await sendMaker("/quick", { text: text }) === null) loadMaker();
}

// 간단한 화면에서 고른 템플릿 한 줄 (확인 단추 없음)
function drawQuickTemplate(box, template) {
  let how = "항목 구성만 가져옵니다 (이 형식은 서식을 가져올 수 없습니다)";
  if (template.kind === "form" || template.can_be_form) how = "글꼴 · 표는 그대로 두고 내용만 새로 씁니다";
  else if (template.source === "mine") how = "저장해 둔 항목 구성대로 씁니다";
  const line = make("div", "quick-template");
  line.appendChild(make("b", "", "✓ " + (template.name === "" ? "고른 템플릿" : template.name)));
  line.appendChild(make("span", "muted", how));
  line.appendChild(button("다른 문서로", "link", function () { sendMaker("/template/drop"); }));
  box.appendChild(line);
  box.appendChild(make("p", "muted", "들어갈 항목: " + template.items.map(function (item) { return item.name; }).join(" · ")));
}

async function openOutput(file) {
  let response = null;
  try { response = await api("POST", MAKER + "/files/" + file.number + "/open", {}); } catch (e) { response = { status: 500, data: {} }; }
  if (response.status >= 400) say($("maker-error"), response.data.error || "문서를 열지 못했습니다", true);
  else say($("maker-error"), "");
}

// 결과 칸 : 만드는 방법과 저장. 만들어 보는 중에도 문서가 나오면 바로 링크를 보임 (FR-055)
function drawQuick(data) {
  const isEnd = EDIT_STAGES.includes(data.stage) && !data.is_busy;
  const main = data.round > 0 && data.samples.length > 0 ? data.samples[0] : null;
  const isShown = data.is_quick && data.draft !== null && (isEnd || data.stage === "testing" || data.stage === "fixing");
  $("quick-box").hidden = !isShown;
  if (!isShown) return;
  $("quick-save").disabled = !data.can_save || data.is_busy;
  ["quick-revise-form", "quick-try-form", "quick-detail"].forEach(function (id) { $(id).hidden = !isEnd; });
  $("quick-detail").textContent = showDetail ? "자세한 내용 접기" : "단계 글을 직접 고치기 · 시험 결과 자세히";
  if (isDrawn("quick", [data.stage, data.samples, data.kept_lines, isEnd, data.draft, data.outline])) return;

  const outline = data.outline;
  const names = outline === null ? [] : outline.items.map(function (item) { return item.name; });
  $("quick-items").textContent = (outline !== null && outline.is_ai ? "문서 구성(AI가 정함): " : "문서 구성: ") + names.join(" · ");
  $("quick-examples").textContent = data.draft.examples.length > 0 ? "채팅에서 이렇게 말하면 이 레시피를 권합니다: " + data.draft.examples.join(" · ") : "";      // [bong][2026-12-31] DA-044 US12
  $("quick-later").hidden = outline !== null && outline.kind === "form";
  const steps = $("quick-steps");
  steps.replaceChildren();
  data.draft.plain_steps.forEach(function (text) { steps.appendChild(make("li", "", text)); });
  if (document.activeElement !== $("quick-name")) $("quick-name").value = data.draft.name;

  // 만들어 본 문서
  const isJudged = isEnd && data.round > 0;
  $("quick-result").hidden = main === null || !(isJudged || main.state === "pass");
  const verdict = $("quick-verdict");
  verdict.className = "verdict " + (isEnd ? data.stage : "");
  if (data.stage === "failed") verdict.textContent = "만들어 본 문서가 기준에 맞지 않습니다. 이대로는 저장할 수 없으니 고칠 점을 적어 [고치기]를 눌러 주세요";
  else if (data.stage === "unknown") verdict.textContent = "문서를 확인하지 못했습니다. 까닭을 보고 다시 해 보거나, 그대로 저장할 수 있습니다";
  else verdict.textContent = "문서를 만들었습니다. 눌러서 열어 보세요";
  const reasons = $("quick-reasons");
  reasons.replaceChildren();
  if (isJudged && data.stage !== "passed") {
    data.samples.forEach(function (row) {
      row.reasons.forEach(function (reason) { reasons.appendChild(make("li", "", (row.role === "absent" ? "문서에 없는 주제로 해 보니: " : "") + reason)); });
    });
  }
  reasons.hidden = reasons.children.length === 0;
  const files = $("quick-files");
  files.replaceChildren();
  if (main !== null) main.files.forEach(function (file) {
    const line = make("div", "quick-file");
    line.appendChild(button(file.name, "link quick-open", function () { openOutput(file); }));
    line.appendChild(button("여기서 글만 보기", "secondary small", function () { showOutput(file); }));
    files.appendChild(line);
  });
  if (files.children.length > 0) files.appendChild(make("p", "muted", "확인용 문서라 며칠 뒤 지워집니다. 남기려면 연 다음 다른 이름으로 저장하세요"));

  $("quick-kept").hidden = data.kept_lines.length === 0;
  $("quick-kept-count").textContent = data.kept_lines.length + "줄";
  $("quick-kept-list").replaceChildren();
  data.kept_lines.forEach(function (text) { $("quick-kept-list").appendChild(make("li", "", text)); });
}

// 진행 줄 => 간단한 화면에서는 무엇을 하는 중인지 쉬운 말로
function quickDoing(data) {
  if (data.stage === "fixing") return "틀린 곳을 고치는 중";
  if (data.stage !== "testing") return data.doing;
  const absent = data.samples[data.samples.length - 1];
  if (absent !== undefined && absent.state === "run") return "문서에 없는 주제를 지어내지 않는지 확인하는 중";
  return data.round > 1 ? "고친 단계로 문서를 다시 만드는 중" : "회사 문서를 찾아 문서를 만드는 중";
}

// 펼쳐서 고친 글도 함께 보냄 (접혀 있으면 서버의 글 그대로)
function quickBody(more) {
  const body = showDetail ? draftBody() : {};
  delete body.name;
  return Object.assign(body, more);
}

$("quick-save-form").addEventListener("submit", async function (event) {
  event.preventDefault();
  if ($("quick-save").disabled) return;
  if (await sendMaker("/save", quickBody({ name: $("quick-name").value.trim(), sha: makerState.draft.sha })) === null) return;
  $("maker-text").value = "";                              // 다음 것을 새로 적게 앞에 적은 것을 비움
  resetTemplateWay();
});
$("quick-revise-form").addEventListener("submit", async function (event) {
  event.preventDefault();
  if (await sendMaker("/revise", quickBody({ note: $("quick-note").value.trim() })) !== null) $("quick-note").value = "";
});
$("quick-try-form").addEventListener("submit", function (event) {
  event.preventDefault();
  const body = quickBody({ topic: $("quick-topic").value.trim() });
  delete body.topics;                                      // 주제는 위에 적은 하나만
  delete body.absent;
  sendMaker("/try-topic", body);
});
$("quick-detail").addEventListener("click", function () {
  showDetail = !showDetail;
  showMaker(makerState);
});

// 단계가 바뀌면 볼 곳을 화면에 보이게 : 시험은 진행 줄, 저장한 뒤는 맨 위의 [채팅에서 쓰기]
function showStage(stage) {
  if (stage === "testing" && !makerState.is_quick) $("maker-tests").scrollIntoView({ block: "start" });
  if (stage === "saved") $("maker-saved").scrollIntoView({ block: "start" });
}

// [bong][2027-01-01] 지금 하는 일 · 이 일을 한 시간 · 전체 시간 (DA-010 FR-027) => 0.5초마다 상태를 받으므로 같은 줄을 이어 씀
let makerWork = null;

function drawDoing(data) {
  if (!data.is_busy) {
    if (makerWork !== null) makerWork.stop();
    makerWork = null;
    return;
  }
  const doing = ((data.is_quick ? quickDoing(data) : data.doing) || "하는 중").replace(/…$/, "");
  if (makerWork === null) makerWork = startWork($("maker-doing"), doing, { hasTotal: true, isMidway: true, startedAt: Date.now() - data.elapsed_sec * 1000 });
  else makerWork.change(doing);
}

function showMaker(data) {
  const before = makerState;
  makerState = data;
  $("recipe-tab").hidden = !data.enabled;
  if (!data.enabled) return;
  const stage = data.stage;
  const isStart = stage === "idle" || stage === "saved";

  drawSteps(stage);
  say($("maker-note"), data.note);
  drawMode(data);
  const isQuick = isQuickView(data);
  $("maker-doing-row").hidden = !data.is_busy;
  drawDoing(data);
  say($("maker-problem"), data.error, true);

  $("maker-start-box").hidden = !isStart;
  $("maker-request-line").hidden = isStart || data.request === "";
  $("maker-request-line").textContent = "하고 싶은 일: " + data.request;
  if (isStart) drawTemplate(data);
  $("maker-make").disabled = data.form_plan !== null || data.is_busy;      // 칸을 확인하는 중에는 먼저 고르게
  drawQuestions(data);
  drawDraft(data);
  drawTest(data);
  drawEnd(data);
  drawQuick(data);
  if (isQuick && data.is_quick && !showDetail) {           // 간단한 화면에서는 초안 · 시험 칸을 접어 둠
    ["maker-draft", "maker-test-row", "maker-tests", "maker-end", "maker-try"].forEach(function (id) { $(id).hidden = true; });
  }
  $("maker-discard").hidden = isStart;
  if (before !== null && before.stage !== stage) showStage(stage);
  if (before !== null && before.stage !== stage && (stage === "saved" || stage === "passed" || stage === "failed" || stage === "unknown")) loadMyRecipes();

  clearTimeout(makerTimer);
  if (data.is_busy) makerTimer = setTimeout(loadMaker, MAKER_POLL_MS);
}

function secondsText(seconds) {
  const whole = Math.round(seconds);
  return whole < 60 ? whole + "초" : Math.floor(whole / 60) + "분 " + (whole % 60) + "초";
}

// 위쪽 네 단계 표시
function drawSteps(stage) {
  const order = { idle: 0, asking: 0, writing: 1, review: 1, testing: 2, fixing: 2, failed: 2, unknown: 2, passed: 3, saved: 3 };
  Array.from($("maker-steps").children).forEach(function (step, index) {
    step.classList.toggle("now", index === order[stage]);
    if (index === order[stage]) step.setAttribute("aria-current", "step");
    else step.removeAttribute("aria-current");
  });
}


//----------------------------------------------------------------------
// ① 말하기
//----------------------------------------------------------------------
async function startMaking() {
  if (!wantDetail) return startQuick();
  const text = $("maker-text").value.trim();
  if (text === "") {
    say($("maker-error"), "하고 싶은 일을 적어 주세요", true);
    $("maker-text").focus();
    return;
  }
  sendMaker("/start", { text: text });
}

$("maker-start-form").addEventListener("submit", function (event) {
  event.preventDefault();
  startMaking();
});
$("maker-text").addEventListener("keydown", function (event) {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {        // 한글 조합 중 Enter 는 무시
    event.preventDefault();
    startMaking();
  }
});


//----------------------------------------------------------------------
// 문서 템플릿 (없음 · 고르기 · 올리기 · 위치 · 직접 적기)
//----------------------------------------------------------------------
document.querySelectorAll('input[name="template-way"]').forEach(function (radio) {
  radio.addEventListener("change", function () { chooseWay(radio.value); });
});

function chooseWay(way) {
  templateWay = way;
  ["named", "upload", "path", "text"].forEach(function (name) { $("template-" + name).hidden = name !== way; });
  $("template-names").replaceChildren();
  if (makerState !== null && makerState.template !== null) sendMaker("/template/drop");       // 앞에서 고른 것은 버림
  if (way === "named") loadTemplates();
  if (makerState !== null) drawMode(makerState);
}

async function loadTemplates() {
  const response = await api("GET", MAKER + "/templates");
  const rows = response.status === 200 ? response.data.templates : [];
  const box = $("template-named");
  box.replaceChildren();
  if (rows.length === 0) {
    box.appendChild(make("span", "muted", "등록된 양식이나 내 템플릿이 없습니다. 파일을 올리거나 직접 적어 주세요"));
    return;
  }
  rows.forEach(function (row) {
    const kind = row.kind === "form" ? " (양식 그대로 채움)" : " (항목 구성)";
    box.appendChild(button(row.name + kind, "secondary", function () { sendMaker("/template/named", { id: row.id }); }));
  });
}

async function uploadTemplate(file) {
  if (makerState === null || makerState.is_busy) return;
  const limit = makerState.template_max_mb;
  if (!endingIn(file.name, makerState.template_extensions)) {
    say($("maker-error"), "템플릿으로 쓸 수 없는 형식입니다 (되는 형식: " + makerState.template_extensions.join(" ") + ")", true);
    return;
  }
  if (file.size > limit * 1024 * 1024) {
    say($("maker-error"), "파일이 너무 큽니다 (상한 " + limit + "MB)", true);
    return;
  }
  showWaiting($("template-reading"), file.name + " 을(를) 읽는 중");      // [bong][2027-01-01] DA-010 FR-027
  let response = null;
  let data = {};
  try {
    response = await fetch(MAKER + "/template/upload", { method: "POST", headers: { "X-DA-Token": TOKEN, "X-File-Name": encodeURIComponent(file.name) }, body: file });
    data = await response.json();
  } catch (e) { data = {}; }
  say($("template-reading"), "");
  if (response === null || response.status !== 200) {
    say($("maker-error"), data.error || "파일을 올리지 못했습니다", true);
    return;
  }
  say($("maker-error"), "");
  makerTurn += 1;
  showMaker(data);
}

$("template-pick").addEventListener("click", function () { $("template-input").click(); });
$("template-input").addEventListener("change", function () {
  const files = Array.from($("template-input").files);
  $("template-input").value = "";                          // 같은 파일을 다시 골라도 change 가 오게
  if (files.length > 0) uploadTemplate(files[0]);
});

async function readPath(name) {
  const path = $("template-path-text").value.trim();
  if (path === "") return;
  showWaiting($("template-reading"), "읽는 중");         // [bong][2027-01-01] DA-010 FR-027
  const data = await sendMaker("/template/path", name === "" ? { path: path } : { path: path, name: name });
  say($("template-reading"), "");
  const box = $("template-names");
  box.replaceChildren();
  if (data === null || data.names === undefined) return;
  // 폴더였음 => 안의 문서를 고르게
  if (data.names.length === 0) box.appendChild(make("span", "muted", "이 폴더에는 쓸 수 있는 문서가 없습니다"));
  data.names.forEach(function (one) { box.appendChild(button(one, "secondary", function () { readPath(one); })); });
}

$("template-path").addEventListener("submit", function (event) {
  event.preventDefault();
  readPath("");
});
$("template-text").addEventListener("submit", function (event) {
  event.preventDefault();
  sendMaker("/template/outline", { text: $("template-text-box").value });
});

function drawTemplate(data) {
  const template = data.template;
  const box = $("template-result");
  box.hidden = template === null;
  if (isDrawn("template", [template, data.form_plan])) return;
  box.replaceChildren();
  if (template === null) return;
  if (data.form_plan !== null) {
    drawFormPlan(box, template, data.form_plan);
    return;
  }
  if (!wantDetail) {
    drawQuickTemplate(box, template);
    return;
  }
  const isForm = template.kind === "form";
  templateItems = template.items.map(function (item) { return Object.assign({}, item); });

  const title = isForm ? "양식의 칸 " : "가져온 구성 ";
  box.appendChild(make("h3", "", title + (template.name === "" ? "" : "— " + template.name)));
  box.appendChild(make("p", "muted", isForm ? "이 양식(" + template.extension + ")의 글꼴 · 표는 그대로 두고 칸만 채웁니다. 꼭 채워야 할 칸을 고르세요."
    : "이 항목 순서로 초안을 만듭니다. 이름을 고치거나 빼고 더할 수 있습니다."));
  template.notes.forEach(function (note) { box.appendChild(make("p", "maker-hint", note)); });
  const rows = make("div", "item-rows");
  box.appendChild(rows);
  const confirm = button(template.is_confirmed ? "✓ 이 구성으로 확인함" : "이 구성으로", "secondary", function () {
    sendMaker("/template/outline", { items: cleanItems(templateItems) });
  });
  const keepRow = make("form", "file-row");
  function changed() {                                     // 고치면 다시 확인해야 함
    confirm.textContent = "이 구성으로";
    keepRow.hidden = true;
  }
  drawItems(rows, templateItems, { isForm: isForm, isLocked: false, onChange: changed });
  const line = make("div", "file-row");
  line.appendChild(confirm);
  if (template.can_be_form) {                              // 비슷한 문서를 양식으로 (US4)
    line.appendChild(button("서식까지 그대로 쓰기", "secondary", function () { sendMaker("/template/plan", {}); }));
  }
  box.appendChild(line);

  // 다음에 쓰게 내 템플릿으로
  const keepName = make("input");
  keepName.type = "text";
  keepName.maxLength = 64;
  keepName.placeholder = "내 템플릿 이름 (예: 출장보고)";
  keepName.setAttribute("aria-label", "내 템플릿 이름");
  keepRow.appendChild(keepName);
  const keep = make("button", "secondary", "내 템플릿으로 저장");
  keep.type = "submit";
  keepRow.appendChild(keep);
  keepRow.addEventListener("submit", async function (event) {
    event.preventDefault();
    const done = await sendMaker("/template/keep", { name: keepName.value.trim() });
    if (done !== null) keep.textContent = "저장했습니다";
  });
  keepRow.hidden = !template.is_confirmed;
  box.appendChild(keepRow);
}

//----------------------------------------------------------------------
// 비슷한 문서를 양식으로 : 칸이 될 글과 그대로 남을 글 확인 (US4)
// -in : plan = {rows: [{number, state, text, name, place, warning}], notes}
// => 줄마다 [칸으로] · [그대로 두기] 로 바꿀 수 있고, 바꾼 줄만 서버에 보냄
//----------------------------------------------------------------------
function drawFormPlan(box, template, plan) {
  const picks = {};                                        // 줄 번호 → 칸 이름 ('' = 그대로 남김)
  box.appendChild(make("h3", "", "서식까지 그대로 쓰기 — " + template.name));
  plan.notes.forEach(function (note) { box.appendChild(make("p", "maker-hint", note)); });
  const rows = make("div", "plan-rows");
  box.appendChild(rows);

  function drawRow(row) {
    const line = make("div", "plan-row");
    function redraw() {
      const isPicked = row.number in picks;
      const name = isPicked ? picks[row.number] : row.name;
      const isBlank = isPicked ? name !== null : row.state === "blank";
      line.className = "plan-row " + (row.state === "heading" ? "heading" : (isBlank ? "blank" : "keep"));
      line.replaceChildren();
      line.appendChild(make("span", "plan-state", row.state === "heading" ? "제목" : (isBlank ? "칸이 됨" : "그대로 남음")));
      const text = make("span", "plan-text");
      if (row.place !== "") text.appendChild(make("span", "plan-place", row.place));
      if (row.before !== "") text.appendChild(document.createTextNode(row.before));
      text.appendChild(isBlank ? make("del", "", row.text) : document.createTextNode(row.text));
      if (row.after !== "") text.appendChild(document.createTextNode(row.after));
      line.appendChild(text);
      if (row.state === "heading") return;
      if (isBlank) {
        const input = make("input");
        input.type = "text";
        input.maxLength = 30;
        input.value = name;
        input.setAttribute("aria-label", "칸 이름");
        input.addEventListener("input", function () { picks[row.number] = input.value; });
        line.appendChild(input);
      }
      line.appendChild(button(isBlank ? "그대로 두기" : "칸으로", "secondary small", function () {
        if (isBlank) picks[row.number] = null;
        else picks[row.number] = row.state === "blank" ? row.name : (row.number === 1 ? "제목" : "글 " + row.number);
        redraw();
      }));
      if (!isBlank && row.warning !== "") line.appendChild(make("span", "plan-warning", row.warning + " — 옛 내용이면 칸으로 바꾸세요"));
    }
    redraw();
    return line;
  }
  plan.rows.forEach(function (row) { rows.appendChild(drawRow(row)); });

  const line = make("div", "file-row");
  line.appendChild(button("이대로 양식 만들기", "", function () {
    const sent = {};
    let isEmptyName = false;
    Object.keys(picks).forEach(function (number) {
      if (picks[number] !== null && picks[number].trim() === "") isEmptyName = true;
      sent[number] = picks[number] === null ? "" : picks[number].trim();
    });
    if (isEmptyName) say($("maker-error"), "칸 이름을 적거나 [그대로 두기] 를 눌러 주세요", true);
    else sendMaker("/template/make", { picks: sent });
  }));
  line.appendChild(button("항목 구성만 쓰기", "secondary", function () { sendMaker("/template/plan-cancel", {}); }));
  box.appendChild(line);
}

// 이름이 빈 줄은 빼고 보냄
function cleanItems(items) {
  return items.filter(function (item) { return item.name.trim() !== ""; }).map(function (item) {
    return { name: item.name.trim(), required: item.required, columns: item.columns || [] };
  });
}

//----------------------------------------------------------------------
// 항목 고치기 줄들 (템플릿과 초안이 함께 씀)
// -in : items = 고칠 배열 (그 자리에서 바꿈), options = {isForm, isLocked, onChange}
//----------------------------------------------------------------------
function drawItems(box, items, options) {
  box.replaceChildren();
  function redraw() {
    drawItems(box, items, options);
    options.onChange();
  }
  items.forEach(function (item, index) {
    const row = make("div", "item-row");
    const name = make("input");
    name.type = "text";
    name.value = item.name;
    name.maxLength = 60;
    name.disabled = options.isForm || options.isLocked;
    name.setAttribute("aria-label", (index + 1) + "번째 항목 이름");
    name.addEventListener("input", function () { item.name = name.value; options.onChange(); });
    row.appendChild(name);
    const label = make("label", "item-required");
    const check = make("input");
    check.type = "checkbox";
    check.checked = item.required;
    check.disabled = options.isLocked;
    check.addEventListener("change", function () { item.required = check.checked; options.onChange(); });
    label.appendChild(check);
    label.appendChild(make("span", "", "필수"));
    row.appendChild(label);
    if (!options.isForm && !options.isLocked) {
      const up = button("↑", "secondary small", function () { items.splice(index - 1, 0, items.splice(index, 1)[0]); redraw(); });
      up.disabled = index === 0;
      up.setAttribute("aria-label", item.name + " 위로");
      const down = button("↓", "secondary small", function () { items.splice(index + 1, 0, items.splice(index, 1)[0]); redraw(); });
      down.disabled = index === items.length - 1;
      down.setAttribute("aria-label", item.name + " 아래로");
      const remove = button("빼기", "secondary small", function () { items.splice(index, 1); redraw(); });
      row.appendChild(up);
      row.appendChild(down);
      row.appendChild(remove);
    }
    if (item.columns && item.columns.length > 0) row.appendChild(make("span", "muted item-columns", "표: " + item.columns.join(" | ")));
    box.appendChild(row);
  });
  if (!options.isForm && !options.isLocked) {
    box.appendChild(button("＋ 항목 더하기", "secondary small", function () {
      items.push({ name: "", required: true, columns: [] });
      redraw();
      const inputs = box.querySelectorAll('input[type="text"]');
      inputs[inputs.length - 1].focus();
    }));
  }
}


//----------------------------------------------------------------------
// 물음
//----------------------------------------------------------------------
function drawQuestions(data) {
  const isAsking = data.stage === "asking";
  $("maker-questions").hidden = !isAsking;
  if (!isAsking || isDrawn("questions", [data.questions, data.is_retest])) return;
  const box = $("maker-question-list");
  box.replaceChildren();
  data.questions.forEach(function (question, index) {
    const row = make("label", "maker-field");
    row.appendChild(make("span", "", (index + 1) + ". " + question.text));
    if (question.id === "confirm") {
      const line = make("span", "item-required");
      const check = make("input");
      check.type = "checkbox";
      check.dataset.question = question.id;
      line.appendChild(check);
      line.appendChild(make("span", "", "그래도 만들기"));
      row.appendChild(line);
    } else {
      const input = make("input");
      input.type = "text";
      input.maxLength = 1000;
      input.value = question.value;
      input.dataset.question = question.id;
      if (question.id === "topics") input.placeholder = "예: 부산 지사 점검, 대전 협력사 교육";
      row.appendChild(input);
    }
    box.appendChild(row);
  });
}

$("maker-questions").addEventListener("submit", function (event) {
  event.preventDefault();
  const answers = {};
  $("maker-question-list").querySelectorAll("[data-question]").forEach(function (input) {
    answers[input.dataset.question] = input.type === "checkbox" ? (input.checked ? "y" : "") : input.value;
  });
  sendMaker("/answers", answers);
});


//----------------------------------------------------------------------
// ② 초안과 기준
//----------------------------------------------------------------------
function drawDraft(data) {
  const box = $("maker-draft");
  const draft = data.draft;
  box.hidden = draft === null || data.stage === "asking" || data.stage === "idle";
  if (box.hidden) return;
  const canEdit = EDIT_STAGES.includes(data.stage) && !data.is_busy && !data.is_retest;
  const canEditTopics = EDIT_STAGES.includes(data.stage) && !data.is_busy;

  // 써지는 동안에는 단계 글만 바꿈 (칸을 새로 만들지 않아 끊기지 않게)
  const shape = [draft.name, draft.description, draft.examples, draft.tools, data.outline, data.topics, data.absent, data.criteria, canEdit, canEditTopics, data.stage === "writing"];
  const steps = $("draft-steps");
  if (steps.value !== draft.steps && (!canEdit || drawnKeys.steps !== draft.steps)) {
    steps.value = draft.steps;
    steps.scrollTop = steps.scrollHeight;
    fitSteps();
  }
  drawnKeys.steps = draft.steps;
  steps.readOnly = !canEdit;
  if (isDrawn("draft", shape)) { checkEdited(); return; }

  $("draft-name").value = draft.name;
  $("draft-name").disabled = !canEdit;
  $("draft-description").textContent = draft.description + (draft.examples.length > 0 ? " · 채팅에서 부르는 말: " + draft.examples.join(", ") : "");
  draftTools = draft.tools.slice();
  drawTools(canEdit);

  // 항목 (초안의 필수 제목이나 양식의 칸)
  const outline = data.outline;
  $("draft-items-field").hidden = outline === null || data.stage === "writing";
  if (outline !== null) {
    draftItems = outline.items.map(function (item) { return Object.assign({}, item); });
    $("draft-items-title").textContent = outline.kind === "form" ? "양식의 칸" : "초안 항목" + (outline.is_ai ? " (AI가 제안한 구성)" : "");
    drawItems($("draft-items"), draftItems, { isForm: outline.kind === "form", isLocked: !canEdit || outline.kind === "form", onChange: checkEdited });
  }

  // 시험 주제 · 기준
  const isReady = data.topics.length > 0 && data.stage !== "writing";
  $("draft-topics-field").hidden = !isReady;
  $("draft-topics").value = data.topics.join("\n");
  $("draft-topics").disabled = !canEditTopics;
  $("draft-topics").rows = Math.max(2, data.topics.length);
  $("draft-absent").value = data.absent;
  $("draft-absent").disabled = !canEditTopics;
  const list = $("draft-criteria");
  list.replaceChildren();
  $("draft-criteria-field").hidden = data.criteria.length === 0 || data.stage === "writing";
  data.criteria.forEach(function (row) { list.appendChild(make("li", "", row.text)); });
  checkEdited();
}

function drawTools(canEdit) {
  const box = $("draft-tools");
  box.replaceChildren();
  draftTools.forEach(function (tool, index) {
    const chip = make("span", "tool-chip", tool.label);
    chip.title = tool.name;
    if (canEdit && draftTools.length > 1) {
      const remove = button("×", "chip-remove", function () { draftTools.splice(index, 1); drawTools(true); checkEdited(); });
      remove.setAttribute("aria-label", tool.label + " 빼기");
      chip.appendChild(remove);
    }
    box.appendChild(chip);
  });
}

// 단계 칸을 글 길이에 맞춤 (너무 길면 안에서 밀어 봄)
function fitSteps() {
  const steps = $("draft-steps");
  if (steps.offsetParent === null) return;                 // 다른 탭이 열려 있으면 길이를 잴 수 없음 (탭을 열 때 다시 맞춤)
  steps.style.height = "auto";
  steps.style.height = Math.min(steps.scrollHeight + 4, 420) + "px";
}

function draftTopics() {
  return $("draft-topics").value.split("\n").map(function (line) { return line.trim(); }).filter(function (line) { return line !== ""; });
}

// 화면에 있는 초안 그대로 (서버가 바뀐 것만 골라 씀)
function draftBody() {
  const body = { topics: draftTopics(), absent: $("draft-absent").value.trim() };
  if (makerState.is_retest) return body;
  body.name = $("draft-name").value.trim();
  body.steps = $("draft-steps").value.trim();
  body.tools = draftTools.map(function (tool) { return tool.name; });
  if (makerState.outline !== null && makerState.outline.kind === "outline") body.items = cleanItems(draftItems);
  return body;
}

// 시험한 글과 달라졌는지 (이름은 빼고 봄)
function isDraftEdited() {
  const state = makerState;
  if (state === null || state.draft === null) return false;
  const body = draftBody();
  if (body.topics.join("\n") !== state.topics.join("\n") || body.absent !== state.absent) return true;
  if (state.is_retest) return false;
  if (body.steps !== state.draft.steps || body.tools.length !== state.draft.tools.length) return true;
  if (body.items === undefined) return false;
  const shape = function (item) { return [item.name, item.required]; };
  return JSON.stringify(body.items.map(shape)) !== JSON.stringify(state.outline.items.map(shape));
}

// [저장] 은 지금 화면의 글이 합격한 글과 같을 때만 (서버도 다시 봄)
function checkEdited() {
  if (makerState === null) return;
  const isEdited = isDraftEdited();
  $("maker-save").disabled = !makerState.can_save || isEdited || makerState.is_busy;
  $("maker-edited").hidden = !(isEdited && makerState.stage === "passed");
}

$("maker-draft").addEventListener("input", checkEdited);
$("draft-steps").addEventListener("input", fitSteps);
$("maker-test").addEventListener("click", function () { sendMaker("/test", draftBody()); });


//----------------------------------------------------------------------
// ③ 시험
//----------------------------------------------------------------------
function drawTest(data) {
  const isTesting = ["testing", "fixing", "passed", "failed", "unknown", "saved"].includes(data.stage) && data.round > 0;
  const box = $("maker-tests");
  box.hidden = !isTesting && data.tries.length === 0;
  $("maker-test-row").hidden = !EDIT_STAGES.includes(data.stage) || data.is_busy;
  $("maker-test").textContent = data.round > 0 ? "다시 시험하기" : "시험하기";
  if (box.hidden || isDrawn("tests", [data.samples, data.tries, data.round, data.changes, data.stage])) return;
  $("test-title").hidden = !isTesting;
  $("test-title").textContent = "시험 " + data.round + "번째" + (data.is_retest ? "" : " (최대 " + data.max_trials + "번)");
  $("test-rows").replaceChildren();
  if (isTesting) data.samples.forEach(function (row) { $("test-rows").appendChild(sampleRow(row)); });

  const changes = $("test-changes");
  changes.replaceChildren();
  changes.hidden = data.changes.length === 0;
  if (data.changes.length > 0) changes.appendChild(make("h3", "", "떨어진 까닭을 보고 AI가 고친 단계"));
  data.changes.forEach(function (line) { changes.appendChild(make("div", line.startsWith("+") ? "line-added" : "line-removed", line)); });

  const tries = $("try-rows");
  tries.replaceChildren();
  if (data.tries.length > 0) tries.appendChild(make("h3", "", "직접 해 본 것 (합격 여부와 따로)"));
  data.tries.forEach(function (row) { tries.appendChild(sampleRow(row)); });
}

// 표본 한 줄 : 상태 · 주제 · 걸린 시간 · 결과물 · 까닭
function sampleRow(row) {
  const box = make("div", "sample-row " + row.state);
  const line = make("div", "sample-line");
  line.appendChild(make("span", "sample-state", STATE_WORDS[row.state]));
  line.appendChild(make("span", "sample-text", row.text));
  if (ROLE_WORDS[row.role] !== "") line.appendChild(make("span", "hit-kind", ROLE_WORDS[row.role]));
  if (row.elapsed_sec > 0) line.appendChild(make("span", "muted", secondsText(row.elapsed_sec)));
  row.files.forEach(function (file) {
    line.appendChild(button("결과물 보기", "secondary small", function () { showOutput(file); }));
  });
  if (row.answer !== "") line.appendChild(button("답 보기", "secondary small", function () { showSide(row.text, "모델이 한 말", row.answer); }));
  box.appendChild(line);
  row.reasons.forEach(function (reason) { box.appendChild(make("div", "sample-reason", reason)); });
  return box;
}

async function showOutput(file) {
  const response = await api("GET", MAKER + "/files/" + file.number);
  if (response.status !== 200) {
    say($("maker-error"), response.data.error || "결과물을 열지 못했습니다", true);
    return;
  }
  const note = "글만 보입니다. 모양은 아래 폴더의 파일을 열어 보세요" + (response.data.is_cut ? " · 길어서 앞부분만" : "");
  showSide(response.data.name, note, response.data.text);
}

// 오른쪽 칸에 글 보이기
function showSide(title, note, text) {
  evidenceBody.replaceChildren(make("div", "ev-title", title), make("div", "ev-place", note), make("div", "ev-text", text));
  if (makerState.folder !== "") evidenceBody.appendChild(make("div", "ev-note", "파일이 있는 곳: " + makerState.folder));
  evidenceBody.scrollTop = 0;
}


//----------------------------------------------------------------------
// ④ 결과 · 저장
//----------------------------------------------------------------------
function drawEnd(data) {
  const isEnd = ["passed", "failed", "unknown"].includes(data.stage) && data.round > 0 && !data.is_trying;
  $("maker-end").hidden = !(isEnd || data.is_trying && data.round > 0);
  $("maker-saved").hidden = data.stage !== "saved";
  if (data.stage === "saved") $("maker-saved-name").textContent = data.draft.name;
  $("maker-try").hidden = !EDIT_STAGES.includes(data.stage) || data.is_busy;
  if ($("maker-end").hidden) return;
  const verdict = $("maker-verdict");
  verdict.className = "verdict " + data.stage;
  if (data.stage === "passed") verdict.textContent = "합격 — 시험한 주제에서만 확인한 것입니다. 문장 내용이 맞는지는 결과물을 직접 보세요";
  if (data.stage === "failed") verdict.textContent = data.is_retest ? "불합격 — 레시피는 고치지 않았습니다" : "불합격 — 저장할 수 없습니다. 글을 고쳐 다시 시험하거나, 단계 글을 복사해 쓰세요";
  if (data.stage === "unknown") verdict.textContent = "판정하지 못했습니다 — 까닭을 보고 다시 시험해 주세요";
  $("maker-opinion").hidden = data.opinion === "";
  $("maker-opinion").textContent = "참고(AI 의견, 합격 여부와 상관없음): " + data.opinion;
  $("maker-save").hidden = data.stage !== "passed" || data.is_retest;
  checkEdited();
}

$("maker-try").addEventListener("submit", async function (event) {
  event.preventDefault();
  const text = $("try-text").value.trim();
  if (text === "") return;
  const done = await sendMaker("/try", Object.assign(draftBody(), { text: text }));
  if (done !== null) $("try-text").value = "";
});
$("maker-save").addEventListener("click", function () {
  sendMaker("/save", { name: $("draft-name").value.trim(), sha: makerState.draft.sha });
});
$("maker-stop").addEventListener("click", function () { sendMaker("/stop"); });
$("maker-discard").addEventListener("click", async function () {
  if (await sendMaker("/clear") === null) return;
  evidenceBody.replaceChildren(make("p", "muted", "만든 문서의 글이 여기에 보입니다."));
  resetTemplateWay();
});
$("maker-again").addEventListener("click", async function () {
  if (await sendMaker("/clear") === null) return;
  $("maker-text").value = "";
  resetTemplateWay();
});
$("maker-use").addEventListener("click", async function () {              // 채팅에서 방금 저장한 레시피가 골라진 채로
  const name = makerState.draft.name;
  showTab("chat");
  await loadRecipes();
  chosenRecipe = name;
  showRecipeChoice();
  questionBox.focus();
});

// 채팅에서 넘어옴 => 적은 말로 바로 만들기 시작 (만들던 것이 있으면 그대로 둠)
async function startFromChat(question) {
  if (makerState === null || $("maker-start-box").hidden || makerState.is_busy) return;
  wantDetail = false;
  resetTemplateWay();
  $("maker-text").value = question;
  startQuick();
}

function resetTemplateWay() {
  wantTemplate = false;
  document.querySelector('input[name="template-way"][value="none"]').checked = true;
  chooseWay("none");
}


//----------------------------------------------------------------------
// 내 레시피 (다시 시험)
//----------------------------------------------------------------------
async function loadMyRecipes() {
  const response = await api("GET", MAKER + "/recipes");
  const box = $("my-recipes");
  box.replaceChildren();
  const rows = response.status === 200 ? response.data.recipes : [];
  if (rows.length === 0) box.appendChild(make("p", "muted", response.data.error || "아직 레시피가 없습니다"));
  rows.forEach(function (recipe) {
    const row = make("div", "folder-row");
    const main = make("div", "folder-name");
    main.appendChild(make("b", "", recipe.name));
    main.appendChild(make("span", "hit-place", recipe.reason !== "" ? recipe.reason : recipe.test_state));
    row.appendChild(main);
    const test = button("시험", "secondary", function () { openRetest(recipe.name); });
    test.disabled = recipe.reason !== "";
    row.appendChild(test);
    box.appendChild(row);
  });
}

async function openRetest(name) {
  const isUnsaved = makerState !== null && !["idle", "saved"].includes(makerState.stage) && !makerState.is_retest;
  if (isUnsaved) {                                        // 만들던 것을 모르게 지우지 않음
    say($("maker-error"), "만들던 레시피가 있습니다. 저장하거나 [버리기] 를 누른 뒤에 시험해 주세요", true);
    views.recipe.scrollTop = 0;
    return;
  }
  if (await sendMaker("/retest", { name: name }) !== null) views.recipe.scrollTop = 0;
}


//----------------------------------------------------------------------
// 탭 열기 · 끌어다 놓기
//----------------------------------------------------------------------
function openRecipeTab() {
  evidenceBody.replaceChildren(make("p", "muted", "만든 문서의 글이 여기에 보입니다."));
  fitSteps();                                              // 탭이 닫힌 채 그려졌으면 여기서 길이를 맞춤
  loadMaker();
  loadMyRecipes();
}

function canDrop() {
  return makerState !== null && !$("maker-start-box").hidden && !makerState.is_busy;
}
views.recipe.addEventListener("dragover", function (event) {
  event.preventDefault();
  if (canDrop()) views.recipe.classList.add("dropping");
});
views.recipe.addEventListener("dragleave", function (event) {
  if (event.target === views.recipe) views.recipe.classList.remove("dropping");
});
views.recipe.addEventListener("drop", async function (event) {
  event.preventDefault();
  views.recipe.classList.remove("dropping");
  const files = Array.from(event.dataTransfer.files);
  if (!canDrop() || files.length === 0) return;
  wantTemplate = true;
  document.querySelector('input[name="template-way"][value="upload"]').checked = true;
  if (templateWay !== "upload") {
    templateWay = "upload";
    ["named", "upload", "path", "text"].forEach(function (name) { $("template-" + name).hidden = name !== "upload"; });
  }
  uploadTemplate(files[0]);
});

loadMaker();                                              // 켜져 있으면 탭을 보임
