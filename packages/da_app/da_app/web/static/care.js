//----------------------------------------------------------------------
// deepagent 웹 화면 [알림] 탭 (DA-050 US6) — 빌드 없는 JS
// - 카드 보기 · 단추 · 지금 살펴보기 · 사람마다의 정함 · 메일 연결 · 설정 · 연습
// - 보낸 사람 · 제목 · 요약은 남이 쓴 글이므로 모두 textContent 로만 넣음 => HTML 로 해석하지 않음
// - app.js 의 make · api · sendQuestion, find.js 의 $ · button · say · showTab, progress.js 의 showWaiting 을 함께 씀
// - 흐름: 상태 묻기(GET /api/care) → 그리기 → 30초마다 다시 (살피는 중이면 1초마다)
//----------------------------------------------------------------------
"use strict";

//----------------------------------------------------------------------
// 전역 값
//----------------------------------------------------------------------
const CARE_POLL_MS = 30000;             // 새 카드가 있는지 묻는 사이
const CARE_FAST_MS = 1000;              // 살피거나 연결하는 동안
const TOAST_MS = 8000;                  // 화면 아래 알림이 떠 있는 시간
const DRAFT_RECIPE = "메일답장초안";
const MAIL_STATES = {
  off: "메일 살피기가 설정에서 꺼져 있습니다. 설정 파일의 [mail] enabled 를 켜 주세요", none: "메일이 연결되지 않았습니다", lost: "메일 연결이 풀렸습니다. 다시 연결해 주세요",
  connecting: "브라우저에서 구글 로그인과 허락을 기다리는 중", connected: "Gmail 이 연결돼 있습니다 (읽기만)", practice: "지어낸 메일함을 씁니다. 진짜 메일에는 접속하지 않습니다",
};
const CARE_GROUPS = [["notice", "먼저 볼 것"], ["remind", "알려 달라고 하신 것"], ["week", "한 주 모음"], ["reply", "답할 것"], ["work", "하던 일"], ["info", "참고"], ["later", "나중에 다시 알릴 것"]];

let careState = null;                   // 서버가 마지막으로 알려 준 것
let careTimer = null;
let carePage = "cards";                 // 'cards' | 'work' | 'mutes' | 'settings'
let drawnCards = "";                    // 지금 그려 둔 카드들 => 같으면 다시 그리지 않음 (펼친 단추가 닫히지 않게)
let drawnSettings = "";
let knownCardIds = null;                // 이미 본 새 카드 번호들 (null = 아직 한 번도 묻지 않음)
let toastTimer = null;
let careTurn = 0;                       // 늦게 온 앞 답이 새 답을 덮지 않게 세는 번호


//----------------------------------------------------------------------
// 상태 받아 오기 => 탭이 보이지 않아도 새 카드 수를 알려고 되풀이
//----------------------------------------------------------------------
async function loadCare() {
  clearTimeout(careTimer);
  careTurn += 1;
  const turn = careTurn;
  let response = null;
  try {
    response = await api("GET", "/api/care");
  } catch (e) {                                          // 서버가 꺼짐 => 다음에 다시
    response = { status: 0, data: {} };
  }
  if (turn !== careTurn) return;                         // 그사이 단추를 눌러 새 상태를 받음
  if (response.status === 200) {
    showCare(response.data);
  } else {
    careTimer = setTimeout(loadCare, CARE_POLL_MS);
  }
}

// 상태를 화면에 -in : data = GET /api/care 의 답
function showCare(data) {
  clearTimeout(careTimer);
  careState = data;
  $("care-tab").hidden = !data.enabled;
  if (!data.enabled) return;                             // 꺼져 있으면 더 묻지 않음
  showBadge(data);
  tellNewCards(data);
  drawCareHead(data);
  drawPractice(data);
  drawCards(data);
  drawMutes(data);
  drawMail(data);
  drawCompany(data);
  drawSettings(data);
  drawWork(data);                                        // [bong][2027-01-02] worklog.js (DA-052)
  const isFast = data.is_ticking || data.mail.state === "connecting";
  careTimer = setTimeout(loadCare, isFast ? CARE_FAST_MS : CARE_POLL_MS);
}

// 요청을 보내고 돌아온 상태를 보임 -out: 됐는지 (안 되면 까닭을 보임)
async function sendCare(method, path, body) {
  careTurn += 1;
  const turn = careTurn;
  const response = await api(method, path, body);
  if (response.status >= 400) {
    say($("care-error"), response.data.error || "하지 못했습니다", true);
    loadCare();
    return false;
  }
  say($("care-error"), "");
  if (response.status === 204) loadCare();
  else if (turn === careTurn) showCare(response.data);
  return true;
}


//----------------------------------------------------------------------
// 새 카드 수와 화면 아래 알림
//----------------------------------------------------------------------
function showBadge(data) {
  const badge = $("care-badge");
  badge.textContent = data.new_count;
  badge.hidden = data.new_count === 0;
  badge.setAttribute("aria-label", "새 카드 " + data.new_count + "장");
}

function tellNewCards(data) {
  const newIds = data.cards.filter(function (card) { return card.state === "new"; }).map(function (card) { return card.id; });
  const fresh = knownCardIds === null ? [] : newIds.filter(function (id) { return !knownCardIds.includes(id); });
  knownCardIds = newIds;
  if (fresh.length === 0 || !views.care.hidden) return;  // 챙김을 보고 있으면 카드가 바로 보임
  const toast = $("care-toast");
  toast.textContent = "새로 챙길 것 " + fresh.length + "건 — 보기";
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(function () { toast.hidden = true; }, TOAST_MS);
}

$("care-toast").addEventListener("click", function () {
  $("care-toast").hidden = true;
  showTab("care");
});


//----------------------------------------------------------------------
// 윗줄 : 켜짐 · 마지막으로 살핀 때 · 지금 살펴보기
//----------------------------------------------------------------------
function drawCareHead(data) {
  const isPractice = data.practice !== null;
  $("care-practice-mark").hidden = !isPractice;
  const parts = [];
  if (isPractice) parts.push("자동으로 살피지 않습니다");
  else parts.push(data.is_on ? "켜짐 · " + data.settings["care.every_min"] + "분마다" : "꺼짐");
  parts.push(data.last_tick === "" ? "아직 살피지 않음" : "마지막 " + data.last_tick.slice(5));
  $("care-state").textContent = parts.join(" · ");

  const power = $("care-power");
  power.hidden = isPractice;
  power.textContent = data.is_on ? "끄기" : "켜기";
  power.disabled = data.locked.includes("care.enabled") && data.is_on;
  power.title = power.disabled ? "관리자 정책으로 잠겨 있습니다" : "";

  const canTick = ["connected", "practice"].includes(data.mail.state) || data.company.state === "connected" || data.is_work_on || data.cards.some(function (card) { return card.source === "remind"; });     // [bong][2027-01-02] 회사 메일만 연결하거나 한 일만 기억해도 됨
  $("care-tick").disabled = data.is_ticking || !canTick;
  const result = $("care-tick-result");
  if (data.is_ticking) {
    if (result.querySelector(".work-line") === null) showWaiting(result, "살펴보는 중");
  } else {
    result.textContent = data.tick_text;
  }
  result.hidden = !data.is_ticking && data.tick_text === "";

  // 메일이 이어지지 않았으면 어느 칸을 보든 알림
  const needsMail = ["none", "lost", "off"].includes(data.mail.state) && data.company.state !== "connected" && !(data.mail.state === "off" && data.has_work);       // [bong][2027-01-02] 한 일만 쓰는 곳에서는 메일을 권하지 않음 (DA-052)
  say($("care-mail-note"), needsMail ? MAIL_STATES[data.mail.state] + (data.mail.state === "off" ? "" : " — [설정]에서 연결합니다") : "");
}

$("care-power").addEventListener("click", function () { sendCare("POST", "/api/care/power", { on: !careState.is_on }); });
$("care-tick").addEventListener("click", function () {
  $("care-tick").disabled = true;
  sendCare("POST", "/api/care/tick");
});


//----------------------------------------------------------------------
// 안쪽 칸 바꾸기 (카드 · 사람마다 · 설정)
//----------------------------------------------------------------------
function showCarePage(name) {
  carePage = name;
  for (const choice of document.querySelectorAll("#care-pages button")) {
    const isChosen = choice.dataset.page === name;
    choice.classList.toggle("active", isChosen);
    choice.setAttribute("aria-pressed", String(isChosen));
  }
  for (const page of ["cards", "work", "mutes", "settings"]) $("care-" + page).hidden = page !== name;
}

for (const choice of document.querySelectorAll("#care-pages button")) {
  choice.addEventListener("click", function () {
    showCarePage(choice.dataset.page);
    if (choice.dataset.page === "work") loadWork();      // [bong][2027-01-02] DA-052
  });
}


//----------------------------------------------------------------------
// 카드들
//----------------------------------------------------------------------
function drawCards(data) {
  const text = JSON.stringify(data.cards);
  if (text === drawnCards) return;
  drawnCards = text;
  const box = $("care-cards");
  box.replaceChildren();
  for (const [name, title] of CARE_GROUPS) {
    const cards = data.cards.filter(function (card) { return (card.state === "later" ? "later" : card.source === "remind" ? "remind" : card.week !== null ? "week" : card.work_id !== null || card.repeat_id !== null ? "work" : card.level) === name; });       // [bong][2027-01-02] 하던 일은 따로 (DA-052)
    if (cards.length === 0) continue;
    box.appendChild(make("h2", "", title + " (" + cards.length + ")"));
    for (const card of cards) box.appendChild(makeCareCard(card));
  }
  if (data.cards.length === 0) box.appendChild(make("p", "muted", "지금 챙길 것이 없습니다"));
}

// 카드 한 장 -in : card = {id, title, sender, summary, reason, level, state, due_text, tags, link, actions, …}
function makeCareCard(card) {
  const box = make("article", "care-card" + (card.state === "new" ? " is-new" : ""));
  const head = make("div", "care-card-head");
  head.appendChild(make("b", "", card.title || "(제목 없음)"));
  for (const tag of card.tags) head.appendChild(make("span", "care-tag", tag));
  if (card.due_text !== "") head.appendChild(make("span", "care-due" + (card.is_late ? " is-late" : ""), card.due_text));
  box.appendChild(head);
  const from = [card.sender, card.time_text].filter(Boolean).join(" · ");
  box.appendChild(make("div", "muted", from));
  if (card.summary !== "") box.appendChild(make("p", "care-summary", card.summary));
  const reason = card.state === "later" ? card.until_text + (card.source === "remind" ? " 에 알립니다" : " 에 다시 알립니다") : card.reason;
  if (reason !== "") box.appendChild(make("div", "muted care-reason", (card.state === "later" ? "" : "알린 까닭: ") + reason));

  if (card.week !== null) box.appendChild(makeWeek(card.week));        // [bong][2027-01-02] 한 주 모음 (DA-052 US5)

  const buttons = make("div", "file-row");
  const more = make("div", "file-row care-more");        // 고를 것을 펼치는 줄
  more.hidden = true;
  const press = function (name, body) { return sendCare("POST", "/api/care/cards/" + card.id + "/" + name, body || {}); };
  // 고를 것 펼치기 => 같은 단추를 다시 누르면 접음
  const unfold = function (opener, title, choices) {
    const isSame = more.dataset.title === title && !more.hidden;
    for (const other of buttons.querySelectorAll("[aria-expanded]")) other.setAttribute("aria-expanded", "false");
    more.hidden = isSame;
    more.dataset.title = title;
    opener.setAttribute("aria-expanded", String(!isSame));
    more.replaceChildren(make("span", "muted", title));
    for (const [text, act] of choices) more.appendChild(button(text, "secondary", act));
  };
  const addOpener = function (text, title, choices) {
    const opener = button(text, "secondary", function () { unfold(opener, title, choices); });
    opener.setAttribute("aria-expanded", "false");
    buttons.appendChild(opener);
  };

  const isRepeat = card.repeat_id !== null;              // [bong][2027-01-02] 되풀이하는 일 (DA-052 US3)
  if (isRepeat) addRepeatButtons(buttons, more, card);
  const isWork = card.work_id !== null;                  // [bong][2027-01-02] 하던 일 (DA-052)
  if (card.actions.includes("resume")) buttons.appendChild(button("이어서 하기", "", function (event) { resumeWork(card.work_id, event.currentTarget); }));
  // [bong][2027-01-02] 조사 보고 (DA-051)
  const isReport = card.source === "research";
  if (card.actions.includes("report")) {
    const isMade = card.level !== "notice";              // 못 만들었다는 카드에서는 지난 보고서가 아니라 예약을 보임
    buttons.appendChild(button(isMade ? "보고서 열기" : "예약에서 보기", "", function () { press("open"); if (isMade) openReportCard(card.report_id); else showTab("schedule"); }));
  }
  if (card.actions.includes("connect")) buttons.appendChild(button("다시 연결", "", function () { showCarePage("settings"); }));
  if (card.actions.includes("draft")) buttons.appendChild(button("답장 초안", "", function () { draftReply(card); }));
  if (card.link !== "") {
    buttons.appendChild(button("메일 열기", "secondary", function () {
      window.open(card.link, "_blank", "noopener,noreferrer");
      press("open");
    }));
  }
  // [bong][2027-01-02] 아직 알리지 않은 미리 알림 => 시각을 바꾸거나 지움 (DA-052 US7)
  const pick = ["시각 고르기", function () { showMomentPicker(more, press); }];
  if (card.source === "remind" && card.state === "later") {
    const change = button("시각 바꾸기", "secondary", function () { more.hidden = false; showMomentPicker(more, press); });
    buttons.append(change, button("지우기", "secondary", function () { sendRemindDrop(card.id); }));
    box.append(buttons, more);
    return box;
  }
  if (card.state === "later") buttons.appendChild(button("지금 보기", "secondary", function () { press("back"); }));
  else if (card.level !== "notice") {
    addOpener("나중에", "언제 다시 알릴까요?", [["1시간 뒤", function () { press("later", { until: "hour" }); }], ["내일 아침", function () { press("later", { until: "morning" }); }], pick].slice(0, card.is_remind ? 1 : 3));       // 오늘 일을 알린 카드는 내일로 미루지 않음
  }
  if (!isRepeat || card.is_remind) buttons.appendChild(button(card.week !== null ? "다 봤어요" : "끝났어요", "secondary", function () { press("done"); }));
  if (isRepeat) {
    if (!card.is_remind) addOpener("알림 바꾸기", "앞으로 되풀이하는 일은", [["권하기 모두 그만", function () { press("mute", { kind: "kind" }); }]]);
  } else if (card.week !== null) {
    addOpener("알림 바꾸기", "앞으로 한 주 모음은", [["금요일 모음 그만", function () { press("mute", { kind: "kind" }); }]]);
  } else if (isWork) {
    buttons.appendChild(button("아니에요", "secondary", function () { press("not"); }));
    addOpener("알림 바꾸기", "앞으로 이런 일은", [["이런 알림 모두 그만", function () { press("mute", { kind: "kind" }); }]]);
  } else if (isReport) {                                 // [bong][2027-01-02] DA-051 => 예약마다 끄는 것은 [예약] 에서
    if (card.level !== "notice") addOpener("알림 바꾸기", "앞으로 조사 보고는", [["조사 보고 알림 모두 그만", function () { press("mute", { kind: "kind" }); }]]);
  } else if (card.can_mute) {
    const kindText = card.level === "reply" ? "답할 일 알림 모두 그만" : "참고 소식 모두 그만";
    const choices = [["이 사람 그만", function () { press("mute", { kind: "person" }); }], [kindText, function () { press("mute", { kind: "kind" }); }]];
    if (card.can_always) choices.unshift(["이 사람은 늘 알림", function () { press("always"); }]);
    addOpener("알림 바꾸기", "앞으로 이런 메일은", choices);
  }
  box.append(buttons, more);
  return box;
}


// [bong][2027-01-02] 미리 알림 지우기 (DA-052 US7)
async function sendRemindDrop(cardId) {
  const response = await api("DELETE", "/api/reminders/" + cardId);
  say($("care-error"), response.status === 200 ? "" : response.data.error || "지우지 못했습니다", true);
  loadCare();
}


//----------------------------------------------------------------------
// 답장 초안 => 채팅으로 넘어가 레시피를 부름. 제목 · 보낸 사람(남의 글)은 질문에 넣지 않고 카드 번호만 보냄
//----------------------------------------------------------------------
async function draftReply(card) {
  if (isBusy) {
    say($("care-error"), "채팅에서 답을 만드는 중입니다. 끝난 뒤 눌러 주세요", true);
    return;
  }
  await loadRecipes();
  const recipe = recipes.find(function (item) { return item.name === DRAFT_RECIPE; });
  if (recipe === undefined || recipe.error !== "") {
    say($("care-error"), "'" + DRAFT_RECIPE + "' 레시피를 쓸 수 없습니다" + (recipe === undefined ? ". 레시피 폴더에 있는지 확인해 주세요" : ": " + recipe.error), true);
    return;
  }
  if (attachedFiles.length > 0 || pictures.length > 0) {
    say($("care-error"), "채팅에 붙인 파일이 있습니다. 파일을 뺀 뒤 눌러 주세요", true);
    return;
  }
  sendCare("POST", "/api/care/cards/" + card.id + "/draft", {});
  showTab("chat");
  const typed = questionBox.value;                       // 적던 글은 지우지 않음
  questionBox.value = "메일 카드 " + card.id + "번 메일에 답장 초안을 써 줘";      // [bong][2027-01-02] 탭 이름을 [알림] 으로
  chosenRecipe = DRAFT_RECIPE;
  await sendQuestion();
  questionBox.value = typed;
}

// 메일 답 아래의 단추들 (app.js 가 부름) -in : mail = {recipe, link, is_draft}, answer = 답 글
function showMailButtons(container, mail, answer) {
  if (!mail.is_draft || mail.recipe !== DRAFT_RECIPE) return;
  const row = make("div", "suggest-buttons mail-buttons");
  const state = make("span", "muted");
  state.setAttribute("role", "status");
  row.appendChild(button("초안 복사", "secondary", async function () {
    try {
      await navigator.clipboard.writeText(draftOnly(answer));
      state.textContent = "복사했습니다";
    } catch (e) {
      state.textContent = "복사하지 못했습니다. 글을 끌어 직접 복사해 주세요";
    }
  }));
  if (mail.link !== "") row.appendChild(button("메일 열기", "secondary", function () { window.open(mail.link, "_blank", "noopener,noreferrer"); }));
  row.appendChild(button("초안 고치기", "secondary", function () {
    chosenRecipe = DRAFT_RECIPE;
    showRecipeChoice();
    questionBox.placeholder = "어떻게 고칠까요? (예: 4시에 된다고 써 줘, 더 짧게)";
    questionBox.focus();
  }));
  row.appendChild(state);
  container.appendChild(row);
}

// 답에서 초안만 => '---' 두 줄 사이. 없으면 답 전체
function draftOnly(answer) {
  const lines = answer.split("\n");
  const first = lines.findIndex(function (line) { return /^\s*-{3,}\s*$/.test(line); });
  const last = lines.findLastIndex(function (line) { return /^\s*-{3,}\s*$/.test(line); });
  if (first === -1 || last === first) return answer.trim();
  return lines.slice(first + 1, last).join("\n").trim();
}


//----------------------------------------------------------------------
// 정한 것 (그만 · 늘 알림)
//----------------------------------------------------------------------
function drawMutes(data) {
  const box = $("care-mutes");
  box.replaceChildren();
  if (data.mutes.length === 0) {
    box.appendChild(make("p", "muted", "정한 것이 없습니다. 카드의 [알림 바꾸기]에서 그만 받거나 늘 알리게 할 수 있습니다"));
    return;
  }
  for (const mute of data.mutes) {
    const row = make("div", "care-rule");
    row.append(make("span", "care-tag", mute.is_always ? "늘 알림" : "그만"), make("span", "care-rule-name", mute.label));
    row.appendChild(button("되돌리기", "secondary", function () { sendCare("DELETE", "/api/care/mutes/" + mute.id); }));
    box.appendChild(row);
  }
}


//----------------------------------------------------------------------
// 메일 연결
//----------------------------------------------------------------------
function drawMail(data) {
  const state = data.mail.state;
  $("mail-state").textContent = MAIL_STATES[state];
  const needsFile = ["none", "lost"].includes(state) && !data.mail.has_client;
  say($("mail-text"), needsFile ? "구글에서 받은 등록 파일이 아직 없습니다. 설정 파일의 [mail] client_file 에 위치를 적어 주세요 (사용설명서 2장)" : data.mail.text);
  $("mail-connect").hidden = !["none", "lost"].includes(state);
  $("mail-connect").disabled = needsFile;
  $("mail-cancel").hidden = state !== "connecting";
  $("mail-disconnect").hidden = !["connected", "lost"].includes(state);
}

$("mail-connect").addEventListener("click", function () { sendCare("POST", "/api/mail/connect"); });
$("mail-cancel").addEventListener("click", function () { sendCare("POST", "/api/mail/cancel"); });
$("mail-disconnect").addEventListener("click", async function () {
  if (await askFirst($("mail-disconnect"), "메일 연결을 끊을까요? 이 컴퓨터에 둔 열쇠를 지웁니다.", "끊기")) sendCare("POST", "/api/mail/disconnect");
});


//----------------------------------------------------------------------
// [bong][2027-01-02] 회사 메일 연결 (DA-050 US4) => 비밀번호 칸은 보낸 뒤 곧바로 비움
//----------------------------------------------------------------------
const COMPANY_STATES = { none: "연결하지 않았습니다", connected: "회사 메일이 연결돼 있습니다 (읽기만)", lost: "연결이 풀렸습니다. 비밀번호를 다시 넣어 주세요" };

function drawCompany(data) {
  const company = data.company;
  $("company-box").hidden = company.state === "off";
  if (company.state === "off") return;
  $("company-state").textContent = COMPANY_STATES[company.state];
  $("company-form").hidden = company.state === "connected";
  $("company-disconnect").hidden = company.state === "none";
  if (!$("company-form").contains(document.activeElement)) {            // 적는 동안에는 건드리지 않음
    if ($("company-host").value === "") $("company-host").value = company.host;
    if ($("company-port").value === "") $("company-port").value = company.port;
  }
  $("company-host").disabled = $("company-port").disabled = company.is_locked;
}

$("company-form").addEventListener("submit", async function (event) {
  event.preventDefault();
  const body = { user: $("company-user").value.trim(), password: $("company-password").value, host: $("company-host").value.trim(), port: Number($("company-port").value) };
  $("company-password").value = "";
  $("company-connect").disabled = true;
  showWaiting($("company-note"), "회사 메일 서버에 연결하는 중");
  const isConnected = await sendCare("POST", "/api/mail/company/connect", body);
  $("company-connect").disabled = false;
  $("company-note").textContent = isConnected ? "" : "연결하지 못했습니다. 위의 까닭을 봐 주세요";
});
$("company-disconnect").addEventListener("click", async function () {
  if (await askFirst($("company-disconnect"), "회사 메일 연결을 끊을까요? 이 컴퓨터에 둔 주소와 비밀번호를 지웁니다.", "끊기")) sendCare("POST", "/api/mail/company/disconnect");
});


//----------------------------------------------------------------------
// 설정 => 적던 값이 지워지지 않게, 서버의 값이 바뀌었을 때만 다시 채움
//----------------------------------------------------------------------
function drawSettings(data) {
  const text = JSON.stringify([data.settings, data.locked]);
  if (text === drawnSettings) return;
  drawnSettings = text;
  const steps = $("set-every");
  steps.replaceChildren();
  for (const step of data.steps) {
    const option = make("option", "", step + "분");
    option.value = step;
    steps.appendChild(option);
  }
  const [quietStart, quietEnd] = data.settings["care.quiet"] === "" ? ["", ""] : data.settings["care.quiet"].split("-");
  steps.value = data.settings["care.every_min"];
  $("set-daily").value = data.settings["care.daily_alerts"];
  $("set-quiet-start").value = quietStart;
  $("set-quiet-end").value = quietEnd;
  $("set-digest").value = data.settings["care.digest_at"];
  $("set-title").checked = data.settings["care.show_title"];
  $("set-company").value = data.settings["mail.company_addresses"].join(", ");
  for (const field of document.querySelectorAll("#care-settings-form [data-key]")) {
    field.disabled = data.locked.includes(field.dataset.key);
    field.title = field.disabled ? "관리자 정책으로 잠겨 있습니다" : "";
  }
  say($("set-locked"), data.locked.length > 0 ? "관리자 정책으로 잠긴 값은 바꿀 수 없습니다" : "");
}

$("care-settings-form").addEventListener("input", function () { $("set-state").textContent = ""; });
$("care-settings-form").addEventListener("submit", async function (event) {
  event.preventDefault();
  const quiet = [$("set-quiet-start").value, $("set-quiet-end").value];
  if ((quiet[0] === "") !== (quiet[1] === "")) {
    $("set-state").textContent = "밤 시간은 두 칸을 모두 적거나 모두 비워 주세요";
    return;
  }
  const addresses = $("set-company").value.split(/[\s,]+/).filter(Boolean);
  const values = {
    "care.every_min": Number($("set-every").value), "care.daily_alerts": Number($("set-daily").value), "care.quiet": quiet[0] === "" ? "" : quiet.join("-"),
    "care.digest_at": $("set-digest").value, "care.show_title": $("set-title").checked, "mail.company_addresses": addresses,
  };
  for (const key of careState.locked) delete values[key];
  const isSaved = await sendCare("PUT", "/api/care/settings", values);
  $("set-state").textContent = isSaved ? "저장했습니다" : "저장하지 못했습니다. 위의 까닭을 봐 주세요";
});


//----------------------------------------------------------------------
// 연습 (연습 폴더에서 띄웠을 때만)
//----------------------------------------------------------------------
function drawPractice(data) {
  const isPractice = data.practice !== null;
  $("care-practice").hidden = !isPractice;
  $("practice-monday").hidden = !isPractice || !data.has_work;
  $("practice-friday").hidden = !isPractice || !data.has_work;      // [bong][2027-01-02] DA-052 US5
  $("practice-work").hidden = !isPractice || !data.has_work;        // [bong][2027-01-02] DA-052
  if (!isPractice) return;
  const list = $("practice-mail");
  if (list.childNodes.length === 0) {
    const all = make("option", "", "모두 (" + data.practice.mails.length + "통)");
    all.value = "모두";
    for (const mail of data.practice.mails) {
      const option = make("option", "", mail.name + " — " + mail.group);
      option.value = mail.name;
      list.appendChild(option);
    }
    list.appendChild(all);
  }
  $("practice-clock").textContent = "연습 시계 " + data.practice.now + (data.practice.is_moved ? " (옮김)" : "");
}

$("practice-add").addEventListener("click", async function () {
  const name = $("practice-mail").value;
  const isAdded = await sendCare("POST", "/api/care/practice/mail", { name: name });
  $("practice-state").textContent = isAdded ? "'" + name + "' 메일이 왔습니다. [지금 살펴보기]를 누르세요" : "";
});
$("practice-evening").addEventListener("click", function () { sendCare("POST", "/api/care/practice/clock", { to: "evening" }); });
$("practice-morning").addEventListener("click", function () { sendCare("POST", "/api/care/practice/clock", { to: "morning" }); });
// [bong][2027-01-02] 지어낸 한 일 석 달치 (DA-052)
// [bong][2027-01-02] 되풀이하는 일의 제날 알림을 보는 시각 (DA-052 US3)
$("practice-remind").addEventListener("click", function () { sendCare("POST", "/api/care/practice/clock", { to: "remind" }); });        // [bong][2027-01-02] DA-052 US7
$("practice-monday").addEventListener("click", function () { sendCare("POST", "/api/care/practice/clock", { to: "monday" }); });
$("practice-friday").addEventListener("click", function () { sendCare("POST", "/api/care/practice/clock", { to: "friday" }); });
$("practice-work").addEventListener("click", async function () {
  if (!await sendCare("POST", "/api/care/practice/work")) return;
  $("practice-state").textContent = "지어낸 한 일을 넣었습니다. [지금 살펴보기]를 누르면 안 끝난 일과 되풀이하는 일이 카드로 나옵니다";
  loadWork();
});
$("practice-reset").addEventListener("click", async function () {
  if (await sendCare("POST", "/api/care/practice/reset")) $("practice-state").textContent = "연습 메일 · 카드 · 시계를 처음으로 돌렸습니다";
});

showCarePage("cards");
// [bong][2027-01-02] loadCare 는 worklog.js 까지 읽은 뒤 거기서 시작함 (DA-052)
