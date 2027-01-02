//----------------------------------------------------------------------
// deepagent 웹 화면 (DA-010) — 빌드 없는 JS
// - 서버 글(답 · 도구 인자 · 원문)은 모두 textContent 로 넣는다 => HTML 로 해석하지 않음 (FR-007)
// - 이 서버 말고 다른 주소는 부르지 않는다 (FR-008)
// - 흐름: 대화 만들기(POST /api/sessions) → 이벤트 받기(SSE) → 질문(POST …/ask) → 진행 · 승인 · 답 이벤트
//----------------------------------------------------------------------
"use strict";

//----------------------------------------------------------------------
// 전역 값
//----------------------------------------------------------------------
const TOKEN = new URLSearchParams(location.search).get("t") || "";    // 이번 실행의 토큰 (주소의 ?t=…)
const CITE_PATTERN = /\[((?:d|f|m)_[0-9a-f]{6,32})\]/g;              // 답 속 근거 번호 [d_…] [f_…] [m_…]
const STATUS_NAMES = { ok: "완료", degraded: "일부 기능 없이 완료", limit: "상한에 걸림", error: "오류" };

let sessionId = "";             // 이 탭의 대화 id
let currentTurn = null;         // 지금 답을 기다리는 질문 하나의 화면 조각
let isBusy = false;             // 답하는 중인지
let formTurn = null;            // [bong][2026-12-25] 화면 레시피가 쓰는 조각 (넘긴 뒤에도 창이 닫힌 알림이 여기로, DA-026)
let eventSource = null;         // 지금 대화의 이벤트 연결 (DA-019)

const logBox = document.getElementById("log");
const form = document.getElementById("ask-form");
const questionBox = document.getElementById("question");
const sendButton = document.getElementById("send");
const stopButton = document.getElementById("stop");
const recipeRow = document.getElementById("recipe-row");              // [bong][2026-12-24] 레시피 고르기 (DA-013)
const recipeName = document.getElementById("recipe-name");            // [bong][2027-01-01] 고르는 칸 대신 이름표 (DA-044 US15)
const recipeChip = document.getElementById("recipe-chip");
let chosenRecipe = "";          // [레시피] 탭에서 골라 온 레시피 이름 ('' = 적은 말로 찾음)
const recipeHint = document.getElementById("recipe-hint");
const newChatButton = document.getElementById("new-chat");
const linkState = document.getElementById("link-state");
const evidenceBody = document.getElementById("evidence-body");
const evidenceClose = document.getElementById("evidence-close");


//----------------------------------------------------------------------
// 작은 도우미들
//----------------------------------------------------------------------
// 요소 만들기 (글은 늘 textContent)
function make(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined && text !== null) element.textContent = String(text);
  return element;
}

// 이 서버의 API 부르기 (토큰은 머리로)
async function api(method, path, body) {
  const options = { method: method, headers: { "X-DA-Token": TOKEN } };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  let data = {};
  if (response.status !== 204) {
    try { data = await response.json(); } catch (e) { data = {}; }
  }
  return { status: response.status, data: data };
}

// 대화 칸 맨 아래로
function scrollDown() {
  logBox.scrollTop = logBox.scrollHeight;
}

// 답하는 중 표시 (보내기 · 멈춤 버튼)
function setBusy(busy) {
  isBusy = busy;
  sendButton.disabled = busy;
  stopButton.disabled = !busy;
  newChatButton.disabled = busy;      // 답하는 중에 잘못 눌러 대화를 잃지 않게 (먼저 [멈춤])
}

function setLink(text, kind) {
  linkState.textContent = text;
  linkState.className = "link-state " + (kind || "");
}


//----------------------------------------------------------------------
// 질문 하나의 화면 조각 만들기 (질문 말풍선 + 진행 알림 + 답 자리)
//----------------------------------------------------------------------
function newTurn(question) {
  for (const line of logBox.querySelectorAll(".read-rest")) line.remove();      // [bong][2027-01-02] 이어 읽기는 바로 앞 결과에만 됨 (DA-053 US8)
  const welcome = logBox.querySelector(".welcome");
  if (welcome) welcome.remove();

  const turn = make("div", "turn");
  turn.appendChild(make("div", "bubble-q", question));

  const progress = make("details", "progress");
  const summary = make("summary", "", "진행 기록 (눌러서 보기)");      // [bong][2027-01-01] FR-027 : 지금 하는 일은 맨 아래 진행 줄에
  const list = make("ul");
  progress.appendChild(summary);
  progress.appendChild(list);
  turn.appendChild(progress);

  const body = make("div", "turn-body");
  turn.appendChild(body);
  const workBox = make("div", "turn-work");            // [bong][2027-01-01] 늘 맨 아래에서 지금 하는 일 · 시간을 보임 (FR-027)
  turn.appendChild(workBox);
  logBox.appendChild(turn);
  const work = startWork(workBox, "생각하는 중", { hasTotal: true });
  scrollDown();
  return { work: work, element: turn, summary: summary, list: list, body: body, notices: [], toolCount: 0, runningTools: 0, live: null, liveText: "" };
}

// 질문 없이 온 이벤트(연결 바뀜 안내 등)를 담을 조각
function ensureTurn() {
  if (currentTurn === null) {
    currentTurn = newTurn("(알림)");
    currentTurn.work.stop();                           // [bong][2027-01-01] 답을 기다리는 것이 아님
  }
  return currentTurn;
}


//----------------------------------------------------------------------
// 진행 알림 (도구 시작 · 끝 · 그 밖)
//----------------------------------------------------------------------
// [bong][2027-01-01] 지금 하는 일 바꾸기 (FR-027) => 승인 카드가 열려 있으면 '승인을 기다리는 중' 을 그대로 둠 (다른 도구가 함께 돌 때)
function showWork(turn, text, note) {
  if (turn.body.querySelector(".approval:not(.closed)") === null) turn.work.change(text, note);
}

function addProgress(kind, text) {
  const turn = ensureTurn();
  // [bong][2027-01-01] FR-027 => 도구 여럿이 함께 돌면 모두 끝나야 다음으로
  if (kind === "tool_start") {
    turn.runningTools += 1;
    showWork(turn, toolWork(text));
  }
  if (kind === "tool_end") {
    turn.runningTools = Math.max(0, turn.runningTools - 1);
    if (turn.runningTools === 0) showWork(turn, "결과를 읽고 다음 할 일을 생각하는 중");
  }
  const notice = kind === "progress" ? noticeWork(text) : null;
  if (notice !== null) showWork(turn, notice.text, notice.note);
  //--------------------------------------------------------------------
  // [bong][2027-01-02] 몇 초마다 오는 진행은 막대로 보이고, 목록에는 한 줄만 고쳐 씀 (DA-053)
  //--------------------------------------------------------------------
  if (notice !== null && notice.percent !== undefined) {
    turn.work.percent(notice.percent, 100);
    if (turn.percentItem) {
      turn.percentItem.textContent = text.trim();
      return;
    }
  }
  const item = make("li", "", text.trim());
  turn.percentItem = notice !== null && notice.percent !== undefined ? item : null;
  if (kind === "tool_end") {
    item.className = text.includes(" 실패 · ") ? "fail" : "end";
  }
  if (kind === "tool_start") {
    turn.toolCount += 1;
    turn.summary.textContent = "도구 " + turn.toolCount + "번 (눌러서 보기)";
  }
  turn.list.appendChild(item);
  scrollDown();
}


//----------------------------------------------------------------------
// 답 글 → 글 조각과 근거 버튼 (HTML 문자열을 조립하지 않음)
// - 마크다운은 자주 쓰는 것만 요소로 바꿈: '# 제목' 줄, '* · - 목록' 줄, '**굵게**', 표
//   => 모두 createElement · textContent 로 만들어 글 속 <script> 같은 것이 해석되지 않음 (FR-007)
//----------------------------------------------------------------------
const HEADING_PATTERN = /^#{1,6}\s+/;           // '## 제목'
const BULLET_PATTERN = /^(\s*)[*-]\s+/;          // '* 항목' · '- 항목' (앞 빈칸은 들여쓰기)
const TABLE_ROW_PATTERN = /^\s*\|.*\|\s*$/;                    // '| 가 | 나 |'
const TABLE_RULE_PATTERN = /^\s*\|(\s*:?-+:?\s*\|)+\s*$/;     // '| --- | :-: |'
const BOLD_PATTERN = /\*\*([^*\n]+)\*\*|`([^`\n]+)`/g;       // '**굵게**' · [bong][2027-01-01] '`경로`'

// 한 줄 안의 근거 번호 → 버튼, 그 밖은 글
// [bong][2027-01-01] -option : open = 눌렀을 때 부를 함수 (docId, button) (없으면 답의 근거 보기, FR-039)
function appendCites(container, text, open) {
  let last = 0;
  CITE_PATTERN.lastIndex = 0;
  let match = CITE_PATTERN.exec(text);
  while (match !== null) {
    if (match.index > last) {
      container.appendChild(document.createTextNode(text.slice(last, match.index)));
    }
    const docId = match[1];
    const button = make("button", "cite", "[" + docId + "]");
    button.type = "button";
    button.title = "근거 원문 보기";
    button.addEventListener("click", function () { (open || showEvidence)(docId, button); });
    container.appendChild(button);
    last = match.index + match[0].length;
    match = CITE_PATTERN.exec(text);
  }
  if (last < text.length) {
    container.appendChild(document.createTextNode(text.slice(last)));
  }
}

// 한 줄 안의 **굵게** → <strong>, 나머지는 근거 번호 처리
function appendInline(container, text) {
  let last = 0;
  BOLD_PATTERN.lastIndex = 0;
  let match = BOLD_PATTERN.exec(text);
  while (match !== null) {
    appendCites(container, text.slice(last, match.index));
    const isCode = match[2] !== undefined;           // [bong][2027-01-01] `경로` 는 기호 없이 글자 모양만 다르게
    const strong = make(isCode ? "code" : "strong");
    appendCites(strong, isCode ? match[2] : match[1]);
    container.appendChild(strong);
    last = match.index + match[0].length;
    match = BOLD_PATTERN.exec(text);
  }
  appendCites(container, text.slice(last));
}

// [bong][2026-12-28] 표 한 줄 → 칸들 (DA-031) -in : '| 가\\|나 | 1 |' -out: ['가|나', '1']
function splitTableRow(line) {
  const inside = line.trim().replace(/^\|/, "").replace(/(^|[^\\])\|$/, "$1");
  const cells = [];
  let cell = "";
  for (let index = 0; index < inside.length; index += 1) {
    if (inside[index] === "\\" && inside[index + 1] === "|") {      // 값 안의 | 는 \| 로 적혀 있음
      cell += "|";
      index += 1;
    } else if (inside[index] === "|") {
      cells.push(cell.trim());
      cell = "";
    } else {
      cell += inside[index];
    }
  }
  cells.push(cell.trim());
  return cells;
}

// [bong][2026-12-28] 표 → <table>. 첫 줄은 머리 줄, 둘째 줄('| --- |')은 버림
function makeTable(lines) {
  const box = make("div", "table-box");                         // 칸이 많으면 이 상자 안에서 옆으로 밀어 봄
  const table = make("table", "answer-table");
  box.appendChild(table);
  lines.forEach(function (line, index) {
    if (index === 1) return;
    const row = make("tr");
    for (const cell of splitTableRow(line)) {
      const cellBox = make(index === 0 ? "th" : "td");
      appendInline(cellBox, cell);
      row.appendChild(cellBox);
    }
    table.appendChild(row);
  });
  return box;
}

function renderAnswerText(container, text) {
  const lines = text.split("\n");
  for (let index = 0; index < lines.length; index += 1) {
    let line = lines[index];
    // [bong][2026-12-28] '| 가 | 나 |' 다음 줄이 '| --- | --- |' 이면 표
    if (TABLE_ROW_PATTERN.test(line) && TABLE_RULE_PATTERN.test(lines[index + 1] || "")) {
      let end = index + 2;
      while (end < lines.length && TABLE_ROW_PATTERN.test(lines[end])) end += 1;
      container.appendChild(makeTable(lines.slice(index, end)));
      index = end - 1;
      continue;
    }
    let lineBox = container;
    if (HEADING_PATTERN.test(line)) {                // 제목 줄 => 굵게
      lineBox = make("span", "line-heading");
      line = line.replace(HEADING_PATTERN, "");
      container.appendChild(lineBox);
    } else if (BULLET_PATTERN.test(line)) {          // 목록 줄 => '• ' 로 (들여쓰기는 그대로)
      const indent = line.match(BULLET_PATTERN)[1];
      lineBox = make("span", "line-bullet", indent + "• ");
      line = line.replace(BULLET_PATTERN, "");
      container.appendChild(lineBox);
    }
    appendInline(lineBox, line);
    const isLast = index === lines.length - 1;
    const isBlockLine = lineBox !== container && lineBox.className === "line-bullet";   // 목록 줄은 block 이라 줄바꿈 글이 필요 없음
    if (!isLast && !isBlockLine) {
      container.appendChild(document.createTextNode("\n"));
    }
  }
}

//----------------------------------------------------------------------
// [bong][2026-12-23] 만들어지는 답 (DA-019)
// - 아직 인용 검사 전이라 근거 번호는 누를 수 없게 둔다. 다 끝나면 이 칸을 지우고 showAnswer 가 최종 답을 넣는다
//----------------------------------------------------------------------
function growAnswer(text) {
  const turn = ensureTurn();
  const wasAtBottom = logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight < 40;   // 위로 올려 읽는 중이면 끌어내리지 않음
  if (turn.live === null) {
    turn.work.change("답을 쓰는 중");                    // [bong][2027-01-01] FR-027
    turn.live = make("div", "answer live");
    turn.live.setAttribute("aria-live", "off");        // 화면 읽기 프로그램이 글자마다 읽지 않게 (최종 답은 읽음)
    turn.body.appendChild(turn.live);
  }
  turn.liveText += text;
  turn.live.replaceChildren();
  renderAnswerText(turn.live, turn.liveText);
  for (const button of turn.live.querySelectorAll(".cite")) {
    button.disabled = true;
    button.title = "답이 끝나면 누를 수 있습니다";
  }
  if (wasAtBottom) scrollDown();
}

// 보이던 글이 답이 아니게 됨 · 최종 답으로 바뀜 => 칸을 지움
function dropLiveAnswer() {
  const turn = ensureTurn();
  if (turn.live !== null) {
    turn.live.remove();
    turn.work.change("생각하는 중");                     // [bong][2027-01-01] FR-027
  }
  turn.live = null;
  turn.liveText = "";
}

function showAnswer(data, isError) {
  const turn = ensureTurn();
  dropLiveAnswer();
  turn.element.dataset.run = data.run || "";          // [bong][2027-01-01] 근거를 누르면 이 답이 본 조각을 보임 (DA-010 FR-024)
  const answer = make("div", isError ? "answer error" : "answer");
  if (isError) {
    answer.textContent = data.is_connection_error ? "생성 모델 서버에 연결할 수 없습니다. 모델 서버가 켜져 있는지 확인해 주세요.\n" + data.error
                                                 : "오류: " + (data.error || "답을 만들지 못했습니다");
  } else {
    renderAnswerText(answer, data.answer || "");
  }
  turn.body.appendChild(answer);
  if (data.read_rest) offerRest(turn.body, data.read_rest);      // [bong][2027-01-02] [나머지도 읽기 · 약 17분] (DA-053 US8)
  if (data.mail) showMailButtons(turn.body, data.mail, data.answer || "");      // [bong][2027-01-02] 답장 초안의 [초안 복사] · [메일 열기] (DA-050, care.js)
  showSavedFiles(turn.body, data.saved_files || []);   // [bong][2027-01-01] 저장한 문서의 [열기] · [미리보기] (DA-010 FR-026)
  // [bong][2026-12-29] 근거로 쓴 도면 · 사진의 미리보기 (DA-024 FR-025)
  if (data.picture_docs && data.picture_docs.length > 0) {
    const pictures = make("div", "answer-pictures");
    turn.body.appendChild(pictures);
    showPictures(pictures, data.picture_docs, true, data.picture_times);
  }

  // 상태 · 걸린 시간
  const statusName = STATUS_NAMES[data.status] || data.status;
  const meta = make("div", "answer-meta");
  function addMeta(text, title) {                      // [bong][2027-01-01] 마우스를 올리면 뜻이 보임 (DA-019 FR-011)
    if (meta.childNodes.length > 0) meta.appendChild(document.createTextNode(" · "));
    const part = make("span", "", text);
    if (title) part.title = title;
    meta.appendChild(part);
  }
  addMeta(statusName);
  addMeta(data.elapsed_sec + "초", "질문부터 답이 끝날 때까지");
  if (typeof data.first_text_sec === "number") addMeta("TTFS " + data.first_text_sec + "초", "질문부터 답의 첫 글자가 보일 때까지 (문서를 찾는 시간 포함)");
  if (typeof data.tokens_per_sec === "number") addMeta("TPS 약 " + Math.round(data.tokens_per_sec), "답을 쓰는 동안 1초에 만든 토큰 수");
  addMeta("도구 " + (data.tool_calls || []).length + "번");
  if (data.model) addMeta(data.model, "이 답을 쓴 생성 모델");
  turn.body.appendChild(meta);

  // 알릴 것들 (CLI 와 같은 내용)
  if (data.bad_citations && data.bad_citations.length > 0) {
    turn.body.appendChild(make("div", "notice", "[주의] 도구 결과에 없는 근거를 인용했습니다: " + data.bad_citations.join(", ")));
  }
  // [bong][2026-12-25] 인용 내용 검사 (DA-022)
  if (data.content_mismatches && data.content_mismatches.length > 0) {
    turn.body.appendChild(make("div", "notice", "[주의] 인용한 근거에서 찾지 못한 값: " + data.content_mismatches.join(", ") + " — 계산한 값이 아니라면 원문을 확인하세요"));
  }
  if (data.status === "limit") {
    turn.body.appendChild(make("div", "notice", "[주의] " + data.error + "에 걸려 답이 부족할 수 있습니다"));
  }
  if (data.degraded && data.degraded.length > 0) {
    // [bong][2026-12-25] 찾는 동안 이미 알린 것은 다시 적지 않음
    for (const text of data.degraded) {
      if (!turn.notices.includes("[주의] " + text)) turn.body.appendChild(make("div", "notice", "[주의] " + text));
    }
  }
  // 거절한 도구는 실제로 돌지 않아 진행 알림이 없음 => 개수는 답 결과의 도구 기록으로
  const toolCount = (data.tool_calls || []).length;
  turn.summary.textContent = toolCount > 0 ? "도구 " + toolCount + "번 (눌러서 보기)" : "도구 없이 답함";
  scrollDown();
}


//----------------------------------------------------------------------
// 승인 카드 (도구 · 이유 · 인자 — 저장할 문서는 문서 모양, 그 밖의 긴 글은 줄바꿈 그대로 <pre>)
//----------------------------------------------------------------------
function showApproval(data) {
  const turn = ensureTurn();
  turn.work.change("승인을 기다리는 중", "위의 내용을 보고 눌러 주세요");      // [bong][2027-01-01] FR-027
  const card = make("div", "approval");
  card.id = "approval-" + data.id;
  const isSurvey = data.tool === "survey_documents";      // [bong][2027-01-02] 저장이 아니라 오래 걸리는 읽기를 시작할지 물음 (DA-053)
  const title = make("div", "approval-title", isSurvey ? "문서 전체 훑기 — 시작할까요?" : "승인 필요 — " + data.tool);
  card.appendChild(title);
  // [bong][2027-01-02] 까닭에 긴 글(음성으로 읽을 글)이 딸려 있으면 빈 줄 뒤를 굴려 보는 칸에 (DA-049 FR-004)
  const [reasonText, ...readingParts] = (data.reason || "").split("\n\n");
  if (reasonText) card.appendChild(make("div", "approval-reason", reasonText));
  if (readingParts.length > 0) {
    const [readingName, ...readingLines] = readingParts.join("\n\n").split("\n");
    card.appendChild(make("div", "approval-arg-name original-text", readingName));      // [bong][2027-01-02] original-text = 가린 글로 승인하면 지우는 원래 글 (DA-048)
    card.appendChild(make("pre", "original-text", readingLines.join("\n")));
  }

  // 짧은 인자는 한 줄, 줄바꿈이 든 긴 글은 따로
  const shortArgs = {};
  const longTexts = [];
  for (const name of isSurvey ? [] : Object.keys(data.args || {})) {      // 훑기는 까닭 칸에 모두 적혀 있음
    const value = data.args[name];
    const isDocument = name === "content" && DOCUMENT_TOOLS.includes(data.tool);      // [bong][2027-01-01] 한 줄짜리 문서도 미리보기로 (FR-025)
    if (typeof value === "string" && (value.includes("\n") || isDocument)) {
      longTexts.push([name, value]);
    } else {
      shortArgs[name] = value;
    }
  }
  if (Object.keys(shortArgs).length > 0) {
    card.appendChild(make("div", "approval-arg-name original-text", "인자"));
    card.appendChild(make("pre", "original-text", JSON.stringify(shortArgs, null, 1)));
  }
  for (const [name, text] of longTexts) {
    if (name === "content" && DOCUMENT_TOOLS.includes(data.tool)) {                    // [bong][2027-01-01] FR-025
      card.appendChild(makeDocumentPreview(text, String(data.args.file_name || ""), data.id));
      continue;
    }
    card.appendChild(make("div", "approval-arg-name original-text", name + " (" + text.length + "자) — 끝까지 읽고 눌러 주세요"));
    card.appendChild(make("pre", "original-text", text));
  }

  // [bong][2026-12-23] 저장할 글의 예상 등급 (DA-015) : 제목 옆 배지 + 버튼 바로 위 설명. 경고할 등급이면 승인 버튼을 강조하지 않음
  if (data.grade) {
    const names = { unknown: "등급 확인 못 함", skipped: "등급 검사 안 함" };
    title.appendChild(make("span", "grade-badge grade-" + data.grade.grade, names[data.grade.grade] || "예상 등급 " + data.grade.grade));
    for (const line of data.grade.lines) card.appendChild(make("div", "grade-line", line));
    if (data.grade.warn) card.classList.add("grade-warn");
  }

  // [bong][2026-12-25] 저장할 이름이 사용자 말이 아니라 문서 글에서 왔을 때 (DA-023) : 버튼 바로 위에 보이고 승인 버튼을 강조하지 않음
  if (data.provenance) {
    for (const line of data.provenance.lines) card.appendChild(make("div", "provenance-line", line));
    card.classList.add("grade-warn");
  }

  const buttons = make("div", "approval-buttons");
  const approveButton = make("button", data.mask ? "plain" : "", data.mask ? "그대로 승인" : isSurvey ? "시작" : "승인");      // [bong][2027-01-01] DA-048
  const rejectButton = make("button", "reject", isSurvey ? "그만두기" : "거절");
  const result = make("span", "approval-result", Math.round(data.timeout_sec / 60) + "분 안에 누르지 않으면 " + (isSurvey ? "시작하지 않습니다" : "거절합니다"));
  approveButton.type = "button";
  rejectButton.type = "button";
  approveButton.addEventListener("click", function () { sendDecision(data.id, "approve", card); });
  rejectButton.addEventListener("click", function () { sendDecision(data.id, "reject", card); });
  if (data.mask) addMaskOffer(card, buttons, data);      // [bong][2027-01-01] [개인정보 가리고 승인] 을 맨 앞에 (DA-048)
  buttons.appendChild(approveButton);
  buttons.appendChild(rejectButton);
  buttons.appendChild(result);
  card.appendChild(buttons);
  turn.body.appendChild(card);
  scrollDown();
  if (data.popup) showNotice(data.popup.title, data.popup.text);      // [bong][2027-01-02] 부탁한 형식으로 저장하지 못할 때 (DA-009 US19)
}

// [bong][2027-01-02] 알림 팝업 => [확인] 을 누르면 승인 카드로 돌아감 (승인은 따로 누름)
const noticePopup = document.getElementById("notice-popup");
document.getElementById("notice-popup-close").addEventListener("click", function () { noticePopup.close(); });

function showNotice(title, text) {
  document.getElementById("notice-popup-title").textContent = title;
  document.getElementById("notice-popup-text").textContent = text;
  if (!noticePopup.open) noticePopup.showModal();
}

// [bong][2027-01-01] -option : maskId = 가린 글로 승인할 때 그 초안의 번호 (DA-048)
async function sendDecision(approvalId, decision, card, maskId) {
  for (const button of card.querySelectorAll(".approval-buttons button")) button.disabled = true;      // [bong][2027-01-01] 원문 보기 단추는 그대로 둠
  const response = await api("POST", "/api/approvals/" + encodeURIComponent(approvalId), { decision: decision, mask_id: maskId || "" });
  if (response.status === 410) {
    closeApproval({ id: approvalId, decision: "reject", text: "이미 끝난 승인 요청입니다" });
  } else if (response.status !== 204) {                  // [bong][2027-01-01] 눌러도 아무 일이 없는 것처럼 보이지 않게 (DA-048)
    for (const button of card.querySelectorAll(".approval-buttons button")) button.disabled = false;
    const places = card.querySelectorAll(".approval-result");      // 가린 글을 보는 중이면 그 칸의 것이 마지막
    places[places.length - 1].textContent = "승인하지 못했습니다. 다시 눌러 주세요";
  }
}

function closeApproval(data) {
  const card = document.getElementById("approval-" + data.id);
  if (!card) return;
  card.classList.add("closed");
  closeMaskPanel(card, data.decision);                   // [bong][2027-01-01] DA-048
  for (const button of card.querySelectorAll(".approval-buttons button")) button.disabled = true;
  const result = card.querySelector(".approval-result");
  let text = data.text || "";
  if (text === "") {
    const texts = { approve: "승인했습니다", approve_masked: "개인정보를 가린 글로 승인했습니다" };      // [bong][2027-01-01] DA-048
    text = texts[data.decision] || "거절했습니다";
  }
  result.textContent = text;
  // [bong][2027-01-01] 누른 뒤에 멈춘 것처럼 보이지 않게 (FR-027)
  if (currentTurn !== null) showWork(currentTurn, data.decision.startsWith("approve") ? "승인한 일을 시작하는 중" : "거절한 것을 알리고 이어서 하는 중");
}


//----------------------------------------------------------------------
// [bong][2026-12-25] 화면 레시피 (DA-026 3단계) — 진행 줄 · 물음 · 확인 카드. 채우는 크롬 창은 따로 열림
//----------------------------------------------------------------------
function startForm() {
  formTurn = ensureTurn();
  formTurn.work.change("화면을 여는 중");               // [bong][2027-01-01] FR-027
  formTurn.element.querySelector(".progress").hidden = true;      // 도구를 부르지 않으므로 줄을 바로 보임
}

function formBody() {
  return (formTurn || ensureTurn()).body;
}

function addFormLine(data) {
  // [bong][2027-01-01] '[2/5] 제목 칸 채우기' 는 지금 하는 단계 (FR-027)
  const step = /^\[(\d+)\/(\d+)\]\s*(.+)$/.exec(data.text.trim());
  if (step !== null && formTurn !== null) formTurn.work.change(step[3] + " — 하는 중", step[2] + "단계 가운데 " + step[1] + "번째");
  formBody().appendChild(make("div", "form-line " + data.level, data.text));
  scrollDown();
}

function showFormQuestion(data) {
  if (formTurn !== null) formTurn.work.change("답을 기다리는 중");               // [bong][2027-01-01] FR-027
  const isConfirm = data.kind === "confirm";
  const card = make("form", "approval form-question");
  card.id = "form-" + data.id;
  card.appendChild(make("div", "approval-title", data.prompt));
  if (data.lines.length > 0) card.appendChild(make("pre", "", data.lines.join("\n")));

  const buttons = make("div", "approval-buttons");
  let input = null;
  function addButton(text, className, answer) {
    const button = make("button", className, text);
    button.type = "button";
    button.addEventListener("click", function () { sendFormAnswer(data.id, answer === null ? input.value : answer, card); });
    buttons.appendChild(button);
    return button;
  }
  if (isConfirm || data.kind === "yesno") {
    addButton(isConfirm ? data.yes : "예", "", "y");
    addButton(isConfirm ? "그만두기" : "아니오", "reject", "n");
  } else {
    input = make("input");
    input.type = "text";
    input.maxLength = 500;
    input.autocomplete = "off";
    input.setAttribute("aria-label", data.prompt);
    if (data.kind === "choice") input.inputMode = "numeric";
    buttons.appendChild(input);
    addButton("답하기", "", null);
  }
  card.addEventListener("submit", function (event) {               // 글 칸에서 Enter
    event.preventDefault();
    if (input !== null) sendFormAnswer(data.id, input.value, card);
  });
  buttons.appendChild(make("span", "approval-result", Math.round(data.timeout_sec / 60) + "분 안에 답하지 않으면 그만둡니다"));
  card.appendChild(buttons);
  formBody().appendChild(card);
  scrollDown();
  if (input !== null) input.focus();
}

async function sendFormAnswer(questionId, answer, card) {
  const parts = card.querySelectorAll("button, input");
  if (parts[0].disabled) return;                                   // 두 번 누름
  for (const part of parts) part.disabled = true;
  const response = await api("POST", "/api/sessions/" + encodeURIComponent(sessionId) + "/form/" + encodeURIComponent(questionId), { answer: answer });
  if (response.status !== 204) closeFormQuestion({ id: questionId, text: response.data.error || "답을 보내지 못했습니다" });
}

function closeFormQuestion(data) {
  if (formTurn !== null) formTurn.work.change("이어서 하는 중");                 // [bong][2027-01-01] FR-027
  const card = document.getElementById("form-" + data.id);
  if (!card) return;
  card.classList.add("closed");
  for (const part of card.querySelectorAll("button, input")) part.disabled = true;
  card.querySelector(".approval-result").textContent = data.text || "답했습니다";
}


//----------------------------------------------------------------------
// 근거 원문 보기 (오른쪽 칸)
//----------------------------------------------------------------------
// [bong][2027-01-01] -option : draft = {approvalId, near} 이면 저장할 글의 근거 => near(번호 앞 문장)와 가까운 조각 (FR-039)
async function showEvidence(docId, button, draft) {
  stopPlayer();                                        // [bong][2026-12-27] 재생 중이면 멈춤 (DA-030) => 화면에서 사라진 재생기가 소리만 내지 않게
  for (const other of document.querySelectorAll(".cite.active")) other.classList.remove("active");
  button.classList.add("active");
  leaveFormLook();                                     // [bong][2027-01-01] 양식 미리보기였으면 제목 · 너비를 되돌림 (DA-044 US13)
  showWaiting(evidenceBody, "원문을 여는 중");          // [bong][2027-01-01] FR-027
  evidenceClose.hidden = false;

  const turnBox = button.closest(".turn");
  const run = turnBox ? turnBox.dataset.run || "" : "";
  const base = "/api/sessions/" + encodeURIComponent(sessionId);
  const response = draft
    ? await api("POST", base + "/drafts/" + encodeURIComponent(draft.approvalId) + "/evidence", { doc_id: docId, near: draft.near })
    : await api("GET", base + "/evidence/" + encodeURIComponent(docId) + "?run=" + encodeURIComponent(run));
  if (!button.classList.contains("active")) return;    // [bong][2027-01-01] 기다리는 동안 다른 번호를 눌렀거나 칸을 닫음
  evidenceBody.replaceChildren();
  if (response.status !== 200) {
    evidenceBody.appendChild(make("p", "ev-note", response.data.error || "근거를 열 수 없습니다"));
    return;
  }
  const shown = response.data;
  evidenceBody.appendChild(make("div", "ev-id", "[" + shown.doc_id + "]"));
  evidenceBody.appendChild(make("div", "ev-title", shown.title || "(제목 없음)"));
  let place = shown.section_path || "";
  if (shown.page !== null && shown.page !== undefined) {
    place = (shown.page + "쪽 " + place).trim();
  }
  if (place) evidenceBody.appendChild(make("div", "ev-place", place));
  if (shown.note) evidenceBody.appendChild(make("div", "ev-note", shown.note));
  // [bong][2026-12-29] 도면 · 사진 · 동영상이면 글 위에 미리보기 (DA-024 FR-025 · FR-027)
  if (shown.kind === "d") {                            // 글을 못 열어도 그림은 보임 (볼 수 있는 문서인지는 서버가 다시 확인)
    const pictures = make("div", "ev-pictures");
    evidenceBody.appendChild(pictures);
    showPictures(pictures, [shown.doc_id], false, { [shown.doc_id]: shown.found_ms }, shown);
  }
  if (shown.pieces) {                                  // [bong][2027-01-01] 답이 본 조각들, 표는 표로 (FR-024)
    for (const piece of shown.pieces) {
      const piecePlace = ((piece.page ? piece.page + "쪽 " : "") + piece.section_path).trim();
      if (piecePlace) evidenceBody.appendChild(make("div", "ev-place ev-piece-place", piecePlace));
      const pieceText = make("div", "ev-text");
      renderAnswerText(pieceText, piece.text);
      evidenceBody.appendChild(pieceText);
    }
  } else if (shown.text) evidenceBody.appendChild(make("div", "ev-text", shown.text));
  if (shown.looked_ms) showLooked({ kind: "video", doc_id: shown.doc_id, title: shown.title, text: shown.text, looked_ms: shown.looked_ms });      // [bong][2026-12-27] DA-030
}

function closeEvidence() {
  leaveFormLook();                                     // [bong][2027-01-01] DA-044 US13
  evidenceBody.replaceChildren(make("p", "muted", "답이나 저장할 글의 근거 번호를 누르면 여기에 제목 · 절 · 원문 조각이 보입니다."));
  evidenceClose.hidden = true;
  for (const other of document.querySelectorAll(".cite.active")) other.classList.remove("active");
}

evidenceClose.addEventListener("click", closeEvidence);


//----------------------------------------------------------------------
// 이벤트 받기 (SSE)
//----------------------------------------------------------------------
function listen() {
  if (eventSource !== null) eventSource.close();       // [새 대화] => 앞 대화의 이벤트는 더 받지 않음
  const source = new EventSource("/api/sessions/" + encodeURIComponent(sessionId) + "/events?t=" + encodeURIComponent(TOKEN));
  eventSource = source;
  // [bong][2027-01-01] 연결이 끊겼는데 시간만 늘어 답이 오는 것처럼 보이지 않게 (FR-027)
  let isCut = false;
  source.onopen = function () {
    setLink("연결됨", "ok");
    if (isCut && currentTurn !== null) currentTurn.work.change("이어서 하는 중");
    isCut = false;
  };
  source.onerror = function () {
    setLink("연결 끊김 — 다시 붙는 중 (서버를 다시 켰으면 새로 고침)", "bad");
    isCut = true;
    if (currentTurn === null) return;
    currentTurn.work.change("서버와 연결이 끊겨 다시 잇는 중");
    if (source.readyState === EventSource.CLOSED) {      // 서버가 이 대화를 모름 => 더 기다려도 오지 않음
      currentTurn.work.stop();
      currentTurn.body.appendChild(make("div", "notice", "[중단] 서버와 연결이 끊겨 답을 받을 수 없습니다. 화면을 새로 고쳐 주세요"));
    }
  };

  function on(kind, handler) {
    source.addEventListener(kind, function (event) { handler(JSON.parse(event.data)); });
  }
  on("start", function (data) {
    setBusy(true);
    if (data.is_web_form || data.is_app_recipe) startForm();
  });
  on("form_line", addFormLine);                        // [bong][2026-12-25] 화면 레시피 (DA-026)
  on("form_question", showFormQuestion);
  on("form_closed", closeFormQuestion);
  on("form_done", finishTurn);
  on("tool_start", function (data) { addProgress("tool_start", data.text); });
  on("tool_end", function (data) { addProgress("tool_end", data.text); });
  on("progress", function (data) { addProgress("progress", data.text); });
  // [bong][2026-12-23] 문서중앙화 저장은 여기에 승인 카드가 없음 => 등급을 접지 않고 바로 보임 (DA-015)
  on("grade", function (data) {
    ensureTurn().body.appendChild(make("div", "notice", data.text.trim()));
    scrollDown();
  });
  // [bong][2026-12-25] 검색 서버에 연결되지 않음 => 답을 기다리는 동안 바로 보임
  on("notice", function (data) {
    const turn = ensureTurn();
    turn.notices.push(data.text.trim());
    turn.body.appendChild(make("div", "notice", data.text.trim()));
    scrollDown();
  });
  // [bong][2027-01-01] 모델이 도구에 넘길 글을 쓰는 중 (FR-027) => 짧은 인자(찾을 말 등)는 글자 수를 적지 않음
  on("writing", function (data) {
    if (currentTurn === null) return;
    const text = WRITING_WORK[data.tool];
    if (text === undefined) return;
    showWork(currentTurn, text, data.chars >= 100 ? "약 " + data.chars.toLocaleString("ko-KR") + "자" : "");
  });
  on("answer_delta", function (data) { growAnswer(data.text); });
  on("answer_reset", dropLiveAnswer);
  on("approval", showApproval);
  on("approval_closed", closeApproval);
  on("answer", function (data) { showAnswer(data, false); finishTurn(); });
  on("failed", function (data) { showAnswer(data, true); finishTurn(); });     // 'error' 는 연결 오류 이름이라 서버는 failed 로 보냄
  on("stopped", function (data) {
    const turn = ensureTurn();
    let note = "[중단] " + data.text;
    if (turn.live !== null) {                          // 쓰다 만 글은 남기되 답이 아님을 알림
      turn.live.classList.add("stopped");
      note += " — 위 글은 쓰다 만 것이라 답으로 남지 않습니다";
    }
    turn.summary.textContent = "멈춤";
    turn.body.appendChild(make("div", "notice", note));
    finishTurn();
  });
}

function finishTurn() {
  if (currentTurn !== null) currentTurn.work.stop();   // [bong][2027-01-01] FR-027
  currentTurn = null;
  setBusy(false);
  loadRecipes();                                       // [bong][2026-12-24] 그사이 더한 · 고친 레시피를 보이게 (DA-013)
  questionBox.focus();
}


//----------------------------------------------------------------------
// [bong][2026-12-24] 레시피 고르기 (DA-013) => 화면을 열 때 · [새 대화] · 답이 끝날 때마다 다시 읽음
//----------------------------------------------------------------------
const PLAIN_PLACEHOLDER = questionBox.placeholder;
let recipes = [];               // [{name, description, tools, writes, error}]

async function loadRecipes() {
  const response = await api("GET", "/api/recipes");
  if (response.status !== 200) return;
  recipes = response.data.recipes || [];
  if (!recipes.some(function (recipe) { return recipe.name === chosenRecipe; })) chosenRecipe = "";
  showRecipeChoice(response.data.error);
}

// 고른 레시피가 무엇을 하는지 · 어떤 도구를 쓰는지 한 줄로
function showRecipeHint(error) {
  const recipe = recipes.find(function (item) { return item.name === chosenRecipe; });
  // [bong][2027-01-01] 골라 온 레시피가 있거나 레시피를 읽지 못했을 때만 보임 (DA-044 US15)
  recipeRow.hidden = recipe === undefined && !error;
  recipeChip.hidden = recipe === undefined;
  recipeName.textContent = chosenRecipe;
  recipeHint.classList.toggle("wrong", recipe !== undefined && recipe.error !== "");
  if (recipe === undefined) {
    recipeHint.textContent = error || "";
    questionBox.placeholder = PLAIN_PLACEHOLDER;
  } else {
    if (recipe.error !== "") {                          // [bong][2026-12-27]
      recipeHint.textContent = "쓸 수 없음 — " + recipe.error;
      recipeHint.title = recipeHint.textContent;
      questionBox.placeholder = PLAIN_PLACEHOLDER;
      return;
    }
    if (recipe.is_research) {                           // [bong][2027-01-02] DA-051
      recipeHint.textContent = recipe.description + " · 내용을 확인한 뒤 [예약] 에서 만듦";
      recipeHint.title = recipeHint.textContent;
      questionBox.placeholder = "언제 · 무엇을 찾을지 적고 Enter (예: 매일 아침 6시에 경제 뉴스)";
      return;
    }
    if (recipe.is_app_recipe) {                         // [bong][2026-12-27] DA-029
      recipeHint.textContent = recipe.description + " · 이 컴퓨터의 프로그램을 직접 움직임 · 보내기는 누르지 않음";
      recipeHint.title = recipeHint.textContent;
      questionBox.placeholder = "받는 사람 · 글처럼 넣을 내용을 적고 Enter";
      return;
    }
    if (recipe.is_web_form) {                          // [bong][2026-12-25] DA-026
      recipeHint.textContent = recipe.description + (recipe.is_shop ? " · 크롬 창을 열어 찾고, 고른 것만 장바구니에 담음(결제 안 함) · 로그인 " : " · 크롬 창을 열어 칸만 채움(올리지 않음) · 로그인 ") + (recipe.has_login ? "저장된 계정" : "직접");
      recipeHint.title = recipeHint.textContent;
      questionBox.placeholder = recipe.is_shop ? "하고 싶은 말을 적고 Enter (예: 사과 사 줘)" : "하고 싶은 말을 적고 Enter (예: 1월 11일부터 이틀간 가사일로 휴가신청)";
      return;
    }
    const saves = recipe.writes.length === 0 ? "읽기만" : "저장함(승인 필요): " + recipe.writes.join(", ");
    recipeHint.textContent = recipe.description + " · " + saves;
    questionBox.placeholder = "덧붙일 말을 적고 Enter (예: 의료비 지원). 없으면 그대로 보내기";
  }
  recipeHint.title = recipeHint.textContent;
}

// [bong][2026-12-31] 고른 레시피가 문서를 만드는 것이면 템플릿 칸을 보임 (DA-044 US8, run_template.js)
async function showRecipeChoice(error) {
  showRecipeHint(error);
  await showRunTemplate(recipes.find(function (item) { return item.name === chosenRecipe; }));
  showAttachments();                                   // [bong][2026-12-31] 붙인 파일의 쓰임도 레시피에 맞춤 (attach.js, DA-010 US4)
}

document.getElementById("recipe-drop").addEventListener("click", function () {
  chosenRecipe = "";
  showRecipeChoice();
  questionBox.focus();
});


//----------------------------------------------------------------------
// 질문 보내기 · 멈추기
//----------------------------------------------------------------------
// [bong][2026-12-31] -option : isPlain = '…레시피 만들어줘' 라는 말이어도 그냥 질문으로 보냄 (DA-044)
async function sendQuestion(isPlain) {
  if (!canSendVoice()) return;                         // [bong][2027-01-01] 말하는 중이면 먼저 글로 (DA-010 US5)
  const question = questionBox.value.trim();
  let templateLine = "";
  let recipe = chosenRecipe;                        // [bong][2026-12-24] '' = 보통 질문 (DA-013)
  if ((question === "" && recipe === "") || isBusy || isStartingChat || sessionId === "") return;
  let chosen = recipes.find(function (item) { return item.name === recipe; });
  if (chosen !== undefined && chosen.error !== "") {    // [bong][2026-12-27] 까닭은 목록 옆에 이미 보임. 적은 글은 지우지 않음
    showRecipeHint();
    return;
  }
  if (!canSendAttachment()) return;                    // [bong][2026-12-31] DA-010 US4
  // [bong][2026-12-31] 템플릿을 고르지 않았으면 맞는 것이 있는지 찾아 먼저 물음 (DA-044 US8)
  let template = "";
  const isAuto = recipe === "" && isPlain !== true;    // [bong][2026-12-31] 고르지 않았으면 비슷한 레시피가 있는지 봄 (US11)
  if (isAuto || (chosen !== undefined && chosen.can_template)) {
    setBusy(true);
    stopButton.disabled = true;                        // 아직 멈출 것이 없음 (카드의 [취소] 로 그만둠)
    let picked = NO_TEMPLATE;
    if (isAuto && await checkRemind(question)) return;   // [bong][2027-01-02] '내일 3시에 알려줘' => 확인 카드 (remind.js, DA-052 US7)
    if (isAuto) {
      const routed = await routeQuestion(question);
      picked = routed.picked;
      chosen = routed.recipe;
      if (chosen !== undefined) recipe = chosen.name;
    } else {
      picked = await pickRunTemplate(chosen, question);
    }
    setBusy(false);
    if (picked === null) return;                       // 읽지 못했거나 그만둠 => 적은 글은 그대로
    template = picked.key;
    if (picked.name !== "") templateLine = "\n템플릿: " + picked.name;
  }
  // [bong][2027-01-02] 조사 보고는 에이전트가 아니라 [예약] 의 확인 카드로 (DA-051, schedule.js)
  if (chosen !== undefined && chosen.is_research) {
    setBusy(true);
    currentTurn = newTurn("[레시피] " + recipe + (question === "" ? "" : "\n" + question));
    questionBox.value = "";
    chosenRecipe = "";
    showRecipeChoice();
    suggestPlan(recipe, question);
    return;
  }
  uploadedTemplate = null;                             // [bong][2027-01-01] 올린 템플릿은 한 번으로 끝 (DA-010 FR-029)
  // [bong][2026-12-31] 붙인 파일의 내용은 × 로 뺄 때까지 이어 씀 (DA-010 US4)
  const fileKeys = attachedFiles.map(function (one) { return one.key; });       // [bong][2027-01-01] 여럿 (US6)
  if (fileKeys.length > 0) templateLine += "\n첨부: " + attachedFiles.map(function (one) { return one.name; }).join(", ");
  const pictureKeys = pictures.map(function (one) { return one.key; });         // [bong][2026-12-31] DA-009 US8
  if (pictures.length > 0) templateLine += "\n그림: " + pictures.map(function (one) { return one.name; }).join(", ");
  setBusy(true);
  currentTurn = newTurn(recipe === "" ? question + templateLine : "[레시피] " + recipe + (question === "" ? "" : "\n" + question) + templateLine);
  questionBox.value = "";
  chosenRecipe = "";                                   // 이번 한 번만 => 다음 질문은 보통 질문 (터미널 chat 과 같음)
  showRecipeChoice();
  const response = await api("POST", "/api/sessions/" + encodeURIComponent(sessionId) + "/ask", { question: question, recipe: recipe, plain: isPlain === true, template: template, attachments: fileKeys, pictures: pictureKeys });
  if (response.status === 200 && response.data.suggest === "recipe") {      // [bong][2026-12-31] DA-044
    suggestRecipe(question);
    return;
  }
  if (response.status !== 202) {
    currentTurn.body.appendChild(make("div", "answer error", response.data.error || "질문을 보내지 못했습니다"));
    currentTurn.summary.textContent = "보내지 못함";
    finishTurn();
  }
}

//----------------------------------------------------------------------
// [bong][2027-01-02] 낱말로 먼저 찾은 답 아래의 [나머지도 읽기 · 약 17분] (DA-053 US8)
// - 누르면 정해진 말을 질문으로 보냄 => 시간을 보고 골랐으므로 시작을 다시 묻지 않음
// -in : rest = {count: 256, time: "약 17분", question: "나머지도 읽어줘"}
//----------------------------------------------------------------------
function offerRest(body, rest) {
  const line = make("div", "suggest-buttons read-rest");
  const button = make("button", "", "나머지도 읽기 · " + rest.time);
  button.type = "button";
  button.title = "아직 읽지 않은 문서 " + rest.count + "건을 끝까지 읽습니다";
  button.addEventListener("click", function () {
    if (isBusy) return;
    const draft = questionBox.value;                    // 그사이 적던 글은 지우지 않음
    questionBox.value = rest.question;
    chosenRecipe = "";
    sendQuestion(true);
    questionBox.value = draft;
  });
  line.appendChild(button);
  body.appendChild(line);
}

// [bong][2026-12-31] 레시피를 만들어 달라는 말로 보임 => [레시피] 탭으로 갈지 물음 (DA-044 FR-006)
function suggestRecipe(question) {
  const turn = currentTurn;
  turn.summary.textContent = "묻기";
  const card = make("div", "answer");
  card.appendChild(make("p", "", "[레시피] 탭에서 만들어 드릴까요?"));
  const line = make("div", "suggest-buttons");
  const go = make("button", "", "레시피 탭에서 만들기");
  const plain = make("button", "secondary", "그냥 질문으로 보내기");
  go.type = plain.type = "button";
  go.addEventListener("click", function () {
    startFromChat(question);                            // recipe.js => 적은 말로 바로 만들기 시작
    showTab("recipe");
  });
  plain.addEventListener("click", function () {
    if (isBusy) return;
    line.remove();
    const draft = questionBox.value;                    // 그사이 적던 글은 지우지 않음
    questionBox.value = question;
    chosenRecipe = "";
    sendQuestion(true);
    questionBox.value = draft;
  });
  line.appendChild(go);
  line.appendChild(plain);
  card.appendChild(line);
  turn.body.appendChild(card);
  finishTurn();
  scrollDown();
}

form.addEventListener("submit", function (event) {
  event.preventDefault();
  sendQuestion();
});

questionBox.addEventListener("keydown", function (event) {
  const isPlainEnter = event.key === "Enter" && !event.shiftKey && !event.isComposing;   // 한글 조합 중 Enter 는 무시
  if (isPlainEnter) {
    event.preventDefault();
    sendQuestion();
  }
});

stopButton.addEventListener("click", function () {
  if (!isBusy) return;
  if (currentTurn !== null) currentTurn.work.change("멈추는 중");                 // [bong][2027-01-01] FR-027
  api("POST", "/api/sessions/" + encodeURIComponent(sessionId) + "/stop");
});


//----------------------------------------------------------------------
// 시작 — 대화 만들기 → 이벤트 받기
//----------------------------------------------------------------------
async function start() {
  if (TOKEN === "") {
    setLink("주소에 토큰이 없습니다 — 터미널에 나온 주소를 그대로 열어 주세요", "bad");
    return;
  }
  const response = await api("POST", "/api/sessions");
  if (response.status !== 200) {
    setLink("서버가 받아 주지 않았습니다 (" + response.status + ") — 터미널에 나온 주소를 다시 열어 주세요", "bad");
    return;
  }
  sessionId = response.data.session;
  document.getElementById("forget-this").disabled = false;      // [bong][2027-01-02] 새 대화는 다시 기억함 (DA-052)
  listen();
  loadRecipes();                                       // [bong][2026-12-24] DA-013
  loadRecording();                                     // [bong][2027-01-01] 회의 녹음 붙이기 (DA-047)
  loadVoice();                                         // [bong][2027-01-01] 마이크 버튼 (DA-010 US5)
  questionBox.focus();
}

//----------------------------------------------------------------------
// [bong][2026-12-23] [새 대화] (DA-019) — 새 대화를 먼저 만들고, 되면 앞 대화를 지움
//----------------------------------------------------------------------
const welcomeBox = logBox.querySelector(".welcome");   // 첫 안내 => 새 대화에서 다시 보임

let isStartingChat = false;                            // [bong][2026-12-29] 새 대화를 만드는 중 => 이때 보낸 질문은 곧 지울 옛 대화로 가서 사라졌음

async function startNewChat() {
  if (isBusy || isStartingChat || sessionId === "") return;
  const oldSessionId = sessionId;
  newChatButton.disabled = true;
  isStartingChat = true;
  await start();
  isStartingChat = false;
  newChatButton.disabled = false;
  if (sessionId === oldSessionId) return;              // 만들지 못함 => 앞 대화를 그대로 둠 (이유는 위쪽에 보임)
  currentTurn = null;
  formTurn = null;
  clearAttachments();                                  // [bong][2026-12-31] DA-010 US4
  dropVoice();                                         // [bong][2027-01-01] DA-010 US5
  declinedRecipes.clear();                             // [bong][2026-12-31] DA-044 US11
  logBox.replaceChildren(welcomeBox);
  dropMadeAudios();                                    // [bong][2027-01-02] DA-049 US4
  dropMadePictures();                                  // [bong][2027-01-01] DA-045 US3
  closeEvidence();
  api("DELETE", "/api/sessions/" + encodeURIComponent(oldSessionId));
}

newChatButton.addEventListener("click", startNewChat);

start();
