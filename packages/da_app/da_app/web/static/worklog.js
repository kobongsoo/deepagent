//----------------------------------------------------------------------
// deepagent 웹 화면 [챙김] → [한 일] (DA-052 US2 · US6) — 빌드 없는 JS
// - 허락 · 목록 · 찾기 · 지우기 · 이어서 하기 · 이번 대화는 기억 안 함
// - [이어서 하기]는 입력창에 글을 넣고 파일을 붙일 뿐, 보내지 않음 (FR-016)
// - care.js 의 sendCare · showCarePage · loadCare, app.js 의 make · api · questionBox, attach.js 의 addReadyAttachment 를 함께 씀
//----------------------------------------------------------------------
"use strict";

let workState = null;                   // 마지막으로 받은 목록
let workTurn = 0;                       // 늦게 온 앞 답이 새 답을 덮지 않게


// 챙김 상태가 올 때마다 (care.js 가 부름) => 칸과 단추를 보일지
function drawWork(data) {
  $("work-page").hidden = !data.has_work;
  $("forget-this").hidden = !data.is_work_on;
  if (!data.has_work && carePage === "work") showCarePage("cards");
}

// 지금 고른 조건 → 주소 뒤에 붙일 글
function workQuery() {
  return "?" + new URLSearchParams({ days: $("work-days").value, kind: $("work-kind").value, state: $("work-open").checked ? "open" : "", words: $("work-words").value.trim() });
}

//----------------------------------------------------------------------
// 부탁을 보내고 돌아온 목록을 보임 -in : path = '/12/done' 처럼 /api/work 뒤에 붙는 것 -out: 됐는지
//----------------------------------------------------------------------
async function sendWork(method, path, body) {
  workTurn += 1;
  const turn = workTurn;
  const response = await api(method, "/api/work" + path + workQuery(), body);
  if (response.status >= 400) {
    say($("care-error"), response.data.error || "하지 못했습니다", true);
    return false;
  }
  say($("care-error"), "");
  if (turn === workTurn) showWorkPage(response.data);
  return true;
}

async function loadWork() {
  if (careState !== null && careState.has_work) await sendWork("GET", "");
}

// 목록 그리기 -in : data = GET /api/work 의 답
function showWorkPage(data) {
  workState = data;
  $("work-consent").hidden = data.is_on;
  $("work-consent-lines").replaceChildren(...data.consent.map(function (line) { return make("li", "", line); }));
  const hasAny = data.works.length > 0 || data.open_count > 0;
  $("work-off").hidden = !data.is_on;
  $("work-clear").hidden = !data.is_on && !hasAny;
  $("work-search").hidden = !data.is_on && !hasAny;
  const kinds = $("work-kind");
  if (kinds.options.length === 1) {
    for (const kind of data.kinds) kinds.add(new Option(kind, kind));
  }
  const hidden = data.total > data.works.length ? " (새것부터 " + data.works.length + "건만 보입니다)" : "";
  $("work-count").textContent = !data.is_on && !hasAny ? "" : data.total + "건" + hidden + " · 안 끝난 일은 모두 " + data.open_count + "건";
  $("work-week").hidden = !hasAny;
  if (!hasAny) closeWeek();
  else if (!$("work-week-box").hidden) loadWeek();       // 펼쳐 둔 모음도 함께 새로 (지운 일이 남아 보이지 않게)
  showRepeats(data.repeats);
  const list = $("work-list");
  list.replaceChildren();
  for (const work of data.works) list.appendChild(makeWorkRow(work));
}

// 한 일 한 줄 -in : work = {id, time_text, kind, title, state, is_open, files, can_resume, recipe, source}
function makeWorkRow(work) {
  const box = make("article", "care-card" + (work.is_open ? " is-new" : ""));
  const head = make("div", "care-card-head");
  head.append(make("span", "care-tag", work.kind), make("b", "", work.title));
  box.appendChild(head);
  box.appendChild(make("div", "muted", [work.time_text, work.state, work.recipe, work.source].filter(Boolean).join(" · ")));
  const buttons = make("div", "file-row");
  if (work.can_resume) buttons.appendChild(button("이어서 하기", "", function (event) { resumeWork(work.id, event.currentTarget); }));
  for (const file of work.files) {
    if (file.is_here) buttons.appendChild(button(file.name + " 열기", "secondary", function () { sendWork("POST", "/" + work.id + "/open", { index: file.index }); }));
    else buttons.appendChild(make("span", "muted", file.name + " (이 자리에 없음)"));
  }
  if (work.is_open) {
    buttons.appendChild(button("끝났어요", "secondary", async function () {
      if (await sendWork("POST", "/" + work.id + "/done", {})) loadCare();
    }));
  }
  buttons.appendChild(button("지우기", "secondary", async function () {
    if (await sendWork("DELETE", "/" + work.id)) loadCare();
  }));
  box.appendChild(buttons);
  return box;
}


//----------------------------------------------------------------------
// 한 주 모음 (US5) — 금요일 카드와 [이번 주 모음 보기] 가 함께 씀
//----------------------------------------------------------------------
const WEEK_LINES = 5;                   // 묶음마다 먼저 보이는 줄 수

// -in : week = {title, made, left, nexts, others} -out: 묶음들을 담은 상자
function makeWeek(week) {
  const box = make("div", "week-sheet");
  addWeekPart(box, "만든 것", week.made, function (work) {
    const line = make("li", "");
    const file = work.files.find(function (one) { return one.is_here; });
    line.append(make("span", "muted", work.time_text.split(" ")[0] + " "), make("span", "", work.files.length > 0 ? work.files[0].name : work.title));
    if (work.is_open) line.appendChild(make("span", "muted", " · " + work.state));
    if (file !== undefined) line.append(" ", button("열기", "secondary week-button", function () { sendWork("POST", "/" + work.id + "/open", { index: file.index }); }));
    return line;
  });
  addWeekPart(box, "남은 일", week.left, function (work) {
    const line = make("li", "");
    line.append(make("span", "muted", work.time_text.split(" ")[0] + " "), make("span", "", work.title), make("span", "muted", " · " + work.state));
    if (work.can_resume) line.append(" ", button("이어서 하기", "secondary week-button", function (event) { resumeWork(work.id, event.currentTarget); }));
    line.append(" ", button("끝났어요", "secondary week-button", async function () {
      if (await sendWork("POST", "/" + work.id + "/done", {})) loadCare();
    }));
    return line;
  });
  addWeekPart(box, "다음 주에 되풀이할 일", week.nexts, function (one) {
    return make("li", "", one.when + " " + one.clock + "쯤 " + one.name + (one.is_scheduled ? " (예약해 둠)" : ""));
  });
  if (week.others !== "") box.appendChild(make("p", "muted", "그 밖에: " + week.others));
  return box;
}

// 묶음 하나 => 없으면 적지 않고, 많으면 [더 보기]
function addWeekPart(box, title, rows, makeLine) {
  if (rows.length === 0) return;
  box.appendChild(make("h3", "", title + " (" + rows.length + ")"));
  const list = make("ul", "");
  list.append(...rows.slice(0, WEEK_LINES).map(makeLine));
  box.appendChild(list);
  if (rows.length <= WEEK_LINES) return;
  const more = button((rows.length - WEEK_LINES) + "건 더 보기", "secondary week-button", function () {
    list.append(...rows.slice(WEEK_LINES).map(makeLine));
    more.remove();
  });
  box.appendChild(more);
}

async function loadWeek() {
  const response = await api("GET", "/api/work/week");
  if (response.status !== 200) {
    say($("care-error"), response.data.error || "모음을 가져오지 못했습니다", true);
    return;
  }
  const week = response.data;
  const isEmpty = week.made.length + week.left.length + week.nexts.length === 0 && week.others === "";
  $("work-week-box").replaceChildren(make("b", "", week.title), isEmpty ? make("p", "muted", "이번 주에 적힌 일이 없습니다") : makeWeek(week));
  $("work-week-box").hidden = false;
  $("work-week").textContent = "이번 주 모음 접기";
  $("work-week").setAttribute("aria-expanded", "true");
}

function closeWeek() {
  $("work-week-box").hidden = true;
  $("work-week").textContent = "이번 주 모음 보기";
  $("work-week").setAttribute("aria-expanded", "false");
}

$("work-week").addEventListener("click", function () {
  if ($("work-week-box").hidden) loadWeek();
  else closeWeek();
});


//----------------------------------------------------------------------
// 되풀이하는 일 (US3) — [한 일] 위쪽 목록과 카드의 단추
//----------------------------------------------------------------------
function showRepeats(repeats) {
  $("work-repeats").hidden = repeats.length === 0;
  $("work-repeat-list").replaceChildren(...repeats.map(function (repeat) {
    const line = make("li", "");
    line.append(make("b", "", repeat.name), make("span", "muted", " " + [repeat.when, "요즘 " + repeat.days, "다음 " + repeat.next, repeat.answer_text].join(" · ")));
    const row = make("div", "file-row");
    const more = make("div", "file-row care-more");
    more.hidden = true;
    if (repeat.answer === "") {
      if (repeat.can_schedule) row.appendChild(button("예약으로 만들기", "", function () { showRepeatPlan(more, repeat.id, ""); }));
      row.append(button("알려만 주기", "secondary", function () { answerRepeat(repeat.id, "remind"); }), button("아니에요", "secondary", function () { answerRepeat(repeat.id, "no"); }));
    }
    if (repeat.answer === "remind") row.appendChild(button("그만 알리기", "secondary", function () { answerRepeat(repeat.id, "no"); }));
    if (repeat.answer === "no") row.appendChild(button("다시 권하기", "secondary", function () { answerRepeat(repeat.id, ""); }));
    line.append(row, more);
    return line;
  }));
}

// 답하기 -in : answer = 'remind' | 'no' | ''(다시 권하기)
async function answerRepeat(repeatId, answer) {
  const response = await api("POST", "/api/work/repeats/" + repeatId + "/answer", { answer: answer });
  const isDone = response.status === 200;
  say($("care-error"), isDone ? "" : response.data.error || "하지 못했습니다", !isDone);
  if (isDone && answer === "remind") say($("repeat-note"), "하시는 날 오후까지 안 하셨으면 한 번 알립니다. [한 일]에서 그만둘 수 있습니다");
  else say($("repeat-note"), "");
  if (isDone) showRepeats(response.data.repeats);
  loadCare();
}

// 카드의 단추들 -in : buttons = 단추 줄, more = 펼치는 줄, card = 챙김 카드
function addRepeatButtons(buttons, more, card) {
  const id = card.repeat_id;
  if (card.actions.includes("start")) {
    buttons.appendChild(button("지금 하기", "", async function (event) {
      if (await canFill(event.currentTarget)) fillFrom("/api/work/repeats/" + id + "/start");
    }));
    buttons.appendChild(button("앞으로 알리지 않기", "secondary", function () { answerRepeat(id, "no"); }));
    return;
  }
  if (card.actions.includes("schedule")) buttons.appendChild(button("예약으로 만들기", "", function () { showRepeatPlan(more, id, ""); }));
  if (card.actions.includes("remind")) buttons.appendChild(button("알려만 주기", card.actions.includes("schedule") ? "secondary" : "", function () { answerRepeat(id, "remind"); }));
  if (card.actions.includes("recipe")) buttons.appendChild(button("레시피로 만들기", "secondary", function () { repeatToRecipe(id); }));
  buttons.appendChild(button("아니에요", "secondary", function () { answerRepeat(id, "no"); }));
}

// 예약하기 전에 보임 => 질문 · 시각 · 저장할 곳. 시각은 바꿀 수 있음
async function showRepeatPlan(more, repeatId, clock) {
  const response = await api("POST", "/api/work/repeats/" + repeatId + "/plan", { clock: clock });
  if (response.status !== 200) {
    say($("care-error"), response.data.error || "예약할 수 없습니다", true);
    return;
  }
  const plan = response.data;
  const box = make("div", "maker-box");
  const recipe = plan.recipe === "" ? "" : " (" + plan.recipe + " 레시피)";
  box.append(make("p", "", "질문: " + plan.question + recipe), make("p", "", plan.every + " · 처음은 " + plan.next), make("p", "muted", "저장할 곳: " + plan.folder), make("p", "muted", plan.notes.join(". ")));
  const row = make("div", "file-row");
  const time = make("input", "");
  time.type = "time";
  time.value = plan.clock;
  time.setAttribute("aria-label", "시각");
  time.addEventListener("change", function () { if (time.value !== "") showRepeatPlan(more, repeatId, time.value); });
  row.append(time, button("이대로 허락하고 예약", "", async function () {
    const made = await api("POST", "/api/work/repeats/" + repeatId + "/schedule", { clock: plan.clock, question: plan.question, every: plan.every, folder: plan.folder });
    say($("care-error"), made.status === 200 ? "" : made.data.error || "예약하지 못했습니다", made.status !== 200);
    if (made.status !== 200) return;
    say($("repeat-note"), made.data.text);
    loadWork();
    loadCare();
    loadPlans();                                           // 첫 예약이면 [예약] 탭이 새로 보임
  }), button("취소", "secondary", function () { more.hidden = true; }));
  box.appendChild(row);
  more.replaceChildren(box);
  more.hidden = false;
}

// [레시피] 탭에 글만 넣음 => 만들기는 사용자가 누름
async function repeatToRecipe(repeatId) {
  const response = await api("POST", "/api/work/repeats/" + repeatId + "/recipe", {});
  const isReady = response.status === 200 && makerState !== null && !$("maker-start-box").hidden && !makerState.is_busy;
  if (!isReady) {
    say($("care-error"), response.data.error || "지금은 레시피를 만들 수 없습니다. [레시피] 탭에서 만들던 것이 있는지 확인해 주세요", true);
    return;
  }
  resetTemplateWay();
  $("maker-text").value = response.data.text;
  showTab("recipe");
  $("maker-text").focus();
}


//----------------------------------------------------------------------
// 이어서 하기 => 채팅 입력창에 넣기만 함. 적던 글이 있으면 덮지 않고 물음
//----------------------------------------------------------------------
// -in : workId = 12, near = 누른 단추 (그 아래에서 물음)
async function resumeWork(workId, near) {
  if (await canFill(near)) fillFrom("/api/work/" + workId + "/resume");
}

// 채팅 입력창을 바꿔도 되는지 (답을 만드는 중이거나, 적던 글을 두겠다고 하면 false)
// -option : errorBox = 까닭을 보일 곳 (기본은 [챙김] 탭, [예약] 탭은 제 것을 줌)
async function canFill(near, errorBox = $("care-error")) {
  if (isBusy) {
    say(errorBox, "채팅에서 답을 만드는 중입니다. 끝난 뒤 눌러 주세요", true);
    return false;
  }
  return questionBox.value.trim() === "" || await askFirst(near, "채팅 입력창에 적던 글이 있습니다. 바꿀까요?", "바꾸기");
}

// 서버가 준 글을 채팅 입력창에 넣음 -in : path = 글을 주는 길 -option : body = 함께 보낼 값, errorBox = 까닭을 보일 곳
async function fillFrom(path, body = {}, errorBox = $("care-error")) {
  const response = await api("POST", path, body);
  if (response.status !== 200) {
    say(errorBox, response.data.error || "이어서 하지 못했습니다", true);
    return;
  }
  const found = response.data;
  for (const file of found.files) addReadyAttachment(file);
  showTab("chat");
  questionBox.value = found.text;
  questionBox.dispatchEvent(new Event("input"));
  questionBox.focus();
  questionBox.setSelectionRange(found.text.length, found.text.length);
  say($("resume-note"), ["입력창에 넣었습니다. 고친 뒤 [보내기]를 눌러 주세요", found.note].filter(Boolean).join(" · "));
  loadCare();
}

questionBox.addEventListener("input", function (event) {
  if (event.isTrusted) say($("resume-note"), "");        // 사용자가 고치기 시작하면 안내를 지움
});
document.getElementById("send").addEventListener("click", function () { say($("resume-note"), ""); });


//----------------------------------------------------------------------
// 단추들
//----------------------------------------------------------------------
$("work-search").addEventListener("submit", function (event) {
  event.preventDefault();
  loadWork();
});
for (const id of ["work-days", "work-kind", "work-open"]) $(id).addEventListener("change", loadWork);

$("work-on").addEventListener("click", async function () {
  if (await sendWork("POST", "/on", {})) loadCare();
});
$("work-off").addEventListener("click", async function () {
  if (await askFirst($("work-off"), "더 적지 않을까요? 이미 적은 것은 남습니다.", "끄기") && await sendWork("POST", "/off", {})) loadCare();
});
$("work-clear").addEventListener("click", async function () {
  if (await askFirst($("work-clear"), "기억한 일을 모두 지울까요? 되돌릴 수 없습니다.", "모두 지우기") && await sendWork("DELETE", "")) loadCare();
});

// 이번 대화는 기억 안 함 (채팅 머리) => 알림은 서버가 대화에 적음
$("forget-this").addEventListener("click", async function () {
  const response = await api("POST", "/api/sessions/" + encodeURIComponent(sessionId) + "/forget-this", {});
  $("forget-this").disabled = response.status === 200;
});

loadCare();                                               // 켜져 있으면 [챙김] 탭을 보임
