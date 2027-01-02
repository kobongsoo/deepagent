//----------------------------------------------------------------------
// deepagent 웹 화면의 [찾기] · [색인] 탭 (DA-024) — app.js 다음에 읽음 (make · api · TOKEN · evidenceBody 를 같이 씀)
// - 서버 글(제목 · 원문 · 파일 이름)은 모두 textContent 로 넣는다 => HTML 로 해석하지 않음
// - 이 서버 말고 다른 주소는 부르지 않는다
// - 흐름: 상태 묻기 → 글로 찾기 / 파일 올리기 → (동영상 · 녹음이면) 그 안에서 찾기 · 비슷한 것 찾기 고르기 → 결과 → 재생
//----------------------------------------------------------------------
"use strict";

//----------------------------------------------------------------------
// 전역 값
//----------------------------------------------------------------------
const POLL_MS = 1000;                   // 색인 · 받기 진행을 묻는 간격
const COLUMN_NAMES = { document: "문서", picture: "이미지 · 도면", model: "3D", av: "동영상 · 녹음" };
const KIND_NAMES = { document: "문서", image: "이미지", cad: "도면", cad3d: "3D", audio: "녹음", video: "동영상" };
const STATUS_TEXTS = { ok: "됨", failed: "실패" };

let searchStatus = null;                // GET /api/search/status 의 답
let scopeDoc = null;                    // 이 파일 안에서만 찾을 때 {doc_id, title}
let pendingFile = null;                 // 올렸지만 아직 무엇을 할지 고르지 않은 동영상 · 녹음
let uploadRequest = null;               // 올리는 중인 요청 (멈출 수 있게)
let searchTurn = 0;                     // 늦게 온 앞 결과가 새 결과를 덮지 않게 세는 번호
let isPolling = false;                  // 색인 진행을 묻는 중인지
let player = null;                      // 지금 재생기 {doc_id, element}
let folderPath = "";                    // [색인] 탭에서 지금 열어 본 폴더
let previewUrls = [];                   // 만든 그림 주소 (다음 결과 때 놓아 줌)

const $ = function (id) { return document.getElementById(id); };
const tabButtons = Array.from(document.querySelectorAll(".tab"));
const views = { chat: $("view-chat"), find: $("view-find"), index: $("view-index"), compare: $("view-compare"),      // [bong][2026-12-25] 비교 (DA-027)
                care: $("view-care"),                             // [bong][2027-01-02] 챙김 (DA-050)
                schedule: $("view-schedule"),                     // [bong][2027-01-02] 예약 (DA-051)
                recipe: $("view-recipe") };                       // [bong][2026-12-31] 레시피 (DA-044)


//----------------------------------------------------------------------
// 작은 도우미들
//----------------------------------------------------------------------
// 1:02:03 · 2:05 모양 -in : ms = 125000
function clock(ms) {
  const total = Math.floor(ms / 1000);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  const seconds = String(total % 60).padStart(2, "0");
  return hours > 0 ? hours + ":" + String(minutes).padStart(2, "0") + ":" + seconds : minutes + ":" + seconds;
}

function sizeText(bytes) {
  if (bytes >= 1024 * 1024 * 1024) return (bytes / 1024 / 1024 / 1024).toFixed(1) + "GB";
  if (bytes >= 1024 * 1024) return Math.round(bytes / 1024 / 1024) + "MB";
  return Math.max(1, Math.round(bytes / 1024)) + "KB";
}

function button(text, className, onClick) {
  const element = make("button", className, text);
  element.type = "button";
  element.addEventListener("click", onClick);
  return element;
}

// 안내 줄 (비우면 숨김)
function say(box, text, isBad) {
  box.textContent = text || "";
  box.hidden = !text;
  box.classList.toggle("bad", Boolean(isBad));
}

function endingIn(name, extensions) {
  const lower = name.toLowerCase();
  return extensions.some(function (extension) { return lower.endsWith(extension); });
}


//----------------------------------------------------------------------
// 탭 바꾸기
//----------------------------------------------------------------------
function showTab(name) {
  tabButtons.forEach(function (tab) {
    const isChosen = tab.dataset.tab === name;
    tab.classList.toggle("active", isChosen);
    tab.setAttribute("aria-selected", String(isChosen));
  });
  Object.keys(views).forEach(function (key) { views[key].hidden = key !== name; });
  $("new-chat").hidden = name !== "chat";
  $("forget-this").classList.toggle("off-chat", name !== "chat");       // [bong][2027-01-02] 대화를 볼 때만 (DA-052)
  stopPlayer();
  closeEvidence();
  const isWide = name === "compare" || name === "care" || name === "schedule";    // [bong][2027-01-02] 챙김 · 예약도 (DA-050 · 051)
  $("evidence").hidden = isWide;                          // [bong][2026-12-25] 비교는 근거 칸을 쓰지 않아 넓게 (DA-027)
  document.querySelector(".layout").classList.toggle("wide", isWide);
  $("evidence-title").textContent = name === "recipe" ? "결과물" : "근거";       // [bong][2026-12-31] DA-044
  if (name === "chat") return;
  if (name === "recipe") { openRecipeTab(); return; }    // [bong][2026-12-31] DA-044
  if (name === "compare") { loadCompare(); return; }
  if (name === "care") { loadCare(); return; }           // [bong][2027-01-02] DA-050
  if (name === "schedule") { loadPlans(); return; }      // [bong][2027-01-02] DA-051
  evidenceBody.replaceChildren(make("p", "muted", "결과를 누르면 여기에 원문 조각이나 재생 화면이 보입니다."));
  loadStatus();
  if (name === "find") $("find-query").focus();
  if (name === "index") { loadDocuments(); pollJob(); }
}

tabButtons.forEach(function (tab) {
  tab.addEventListener("click", function () { showTab(tab.dataset.tab); });
});


//----------------------------------------------------------------------
// 상태 (켜짐 · 쓸 수 있는 형식 · 서버)
//----------------------------------------------------------------------
async function loadStatus() {
  const response = await api("GET", "/api/search/status");
  searchStatus = response.status === 200 ? response.data : { enabled: false, reason: response.data.error || "상태를 알 수 없습니다" };
  const isOn = searchStatus.enabled;
  ["find", "index"].forEach(function (name) {
    say($(name + "-off"), isOn ? "" : searchStatus.reason);
    $(name + "-body").hidden = !isOn;
  });
  if (!isOn) return;
  showServers($("find-servers"));
  showServers($("index-servers"));
  const canUpload = searchStatus.picture_extensions.length + searchStatus.av_extensions.length > 0;
  $("file-row").hidden = !canUpload;
  $("file-input").accept = searchStatus.picture_extensions.concat(searchStatus.av_extensions).join(",");
  $("url-row").hidden = !(canUpload && searchStatus.can_url);
  $("url-input").placeholder = "파일 주소 (받을 수 있는 서버: " + searchStatus.url_hosts.join(", ") + ")";
  showRoots();
}

// 꺼진 서버만 알림 (모두 켜졌으면 아무 말 없음)
function showServers(box) {
  const off = searchStatus.servers.filter(function (server) { return !server.ok; });
  const texts = off.map(function (server) { return server.name + " 서버가 꺼져 있음 — " + server.effect; });
  say(box, texts.join("\n"));
}


//----------------------------------------------------------------------
// 글로 찾기
//----------------------------------------------------------------------
$("find-form").addEventListener("submit", function (event) {
  event.preventDefault();
  searchText();
});

$("find-query").addEventListener("keydown", function (event) {
  if (event.key === "Enter" && event.isComposing) event.preventDefault();      // 한글 조합 중 Enter 는 무시
});

async function searchText() {
  const query = $("find-query").value.trim();
  if (query === "") return;
  const body = { query: query, doc_id: scopeDoc === null ? "" : scopeDoc.doc_id };
  await runSearch("/api/search", body, "'" + query + "'" + (scopeDoc === null ? "" : " · " + scopeDoc.title + " 안에서"));
}

// 비슷한 것 찾기 => 늘 전체에서 찾으므로 '이 파일 안에서만' 표시와 적어 둔 말을 치움 -in : target = {file_id} 또는 {doc_id}
async function searchSimilar(target, title) {
  setScope(null);
  $("find-query").value = "";
  await runSearch("/api/search/file", target, "'" + title + "' 비슷한 것");
}

// 찾기 부르고 결과 보이기 -in : label = 결과 위에 적을 말
async function runSearch(path, body, label) {
  searchTurn += 1;
  const turn = searchTurn;
  const box = $("find-results");
  showWaiting(box, "찾는 중");                                                  // [bong][2027-01-01] DA-010 FR-027
  const response = await api("POST", path, body);
  if (turn !== searchTurn) return;                                             // 그사이 새로 찾음
  previewUrls.forEach(function (url) { URL.revokeObjectURL(url); });
  previewUrls = [];
  box.replaceChildren();
  if (response.status !== 200) {
    box.appendChild(make("p", "find-note bad", response.data.error || "찾지 못했습니다"));
    return;
  }
  const found = response.data;
  box.appendChild(make("div", "find-label", label + " · " + (found.elapsed_ms / 1000).toFixed(1) + "초"));
  found.notes.forEach(function (note) { box.appendChild(make("p", "find-note", note)); });
  if (found.mode === "av") {
    showSimilar(box, found);
  } else {
    const jumps = make("div", "span-list");                                    // 칸이 길어도 아래 칸으로 바로 가게
    box.appendChild(jumps);
    Object.keys(COLUMN_NAMES).forEach(function (name) {
      const column = found.columns[name];
      if (!column) return;
      const section = resultColumn(name, column);
      const count = column.text.length + column.looks.length;
      jumps.appendChild(button(COLUMN_NAMES[name] + " " + count, "secondary", function () { section.scrollIntoView({ behavior: "smooth" }); }));
      box.appendChild(section);
    });
    jumps.after(make("p", "muted", percentHint(found)));
  }
}

//----------------------------------------------------------------------
// [bong][2026-12-27] 관련도 · 유사도 % — 맞을 확률이 아니므로 '정확도'라고 적지 않음
//----------------------------------------------------------------------
// 결과 위에 적을 % 의 뜻 -in : found.mode = 'picture' 면 파일로 찾은 것
function percentHint(found) {
  if (found.mode === "picture") return "유사도는 생김새가 닮은 정도이고 맞을 확률이 아닙니다. 관련 없는 그림도 80% 안팎이 나올 수 있으니 직접 확인해 주세요.";
  return "관련도는 글이 찾는 말과 맞는 정도, 유사도는 생김새가 가까운 정도이고 맞을 확률이 아닙니다. 둘은 재는 법이 달라 서로 견줄 수 없습니다. " +
    "생김새는 관련 없는 것도 60~70%가 나옵니다.";
}

// 막대와 글 -in : name = '관련도' | '유사도', percent = 73.5 (null 이면 매기지 못한 것이라 아무것도 보이지 않음)
function percentMark(name, percent) {
  const mark = make("span", "hit-percent");
  if (percent === null || percent === undefined) return mark;
  const bar = make("meter");
  bar.max = 100;
  bar.value = percent;
  bar.setAttribute("aria-hidden", "true");                                     // 옆의 글과 같은 내용이라 두 번 읽지 않게
  mark.appendChild(bar);
  mark.appendChild(make("span", "", name + " " + (percent < 1 ? "1% 미만" : Math.round(percent) + "%")));
  return mark;
}

// 칸 하나 (문서 / 이미지 · 도면 / 3D / 동영상 · 녹음)
function resultColumn(name, column) {
  const section = make("section", "find-column");
  section.appendChild(make("h2", "", COLUMN_NAMES[name]));
  if (column.text.length + column.looks.length === 0) section.appendChild(make("p", "muted", "찾은 것이 없습니다"));
  if (column.text.length > 0) {
    if (name !== "document") section.appendChild(make("h3", "", name === "av" ? "말 · 화면 글자로 찾음 (순서는 뜻도 함께 보아 관련도와 다를 수 있음)" : "적힌 글로 찾음"));
    column.text.forEach(function (hit) { section.appendChild(textCard(hit)); });
  }
  if (column.looks.length > 0) {
    section.appendChild(make("h3", "", "생김새로 찾음"));
    const grid = make("div", "look-grid");
    column.looks.forEach(function (hit) { grid.appendChild(lookCard(hit)); });
    section.appendChild(grid);
  }
  return section;
}

// 줄 하나에 적을 자리 글 (시간 · 쪽 · 절)
function placeText(hit) {
  if (hit.start_ms !== null && hit.start_ms !== undefined) return clock(hit.start_ms) + " ~ " + clock(hit.end_ms || hit.start_ms);
  const parts = [];
  if (hit.page) parts.push(hit.page + "쪽");
  if (hit.section) parts.push(hit.section);
  if (hit.label) parts.push(hit.label);
  return parts.join(" · ");
}

function hasTime(hit) {
  return hit.start_ms !== null && hit.start_ms !== undefined;
}

// 누르면 할 일 => 시간이 있으면 재생, 아니면 원문 조각
function openHit(hit) {
  if (hasTime(hit)) playAt(hit, hit.start_ms);
  else showText(hit);
}

// 카드에 보일 글 => '[제목 > 절]' 줄은 위에 이미 있으므로 빼고, 제목 표시(#)와 빈 줄을 줄임
function shortText(text) {
  const lines = text.split("\n").map(function (line) { return line.replace(/^#+ /, "").trim(); }).filter(function (line) { return line !== ""; });
  const body = lines.filter(function (line) { return !(line.startsWith("[") && line.endsWith("]")); });
  return (body.length > 0 ? body : lines).join(" ");
}

function textCard(hit) {
  const card = button("", "hit", function () { openHit(hit); });
  const head = make("span", "hit-head");
  head.appendChild(make("span", "hit-kind", KIND_NAMES[hit.kind] || hit.kind));
  head.appendChild(make("span", "hit-title", hit.title));
  head.appendChild(percentMark("관련도", hit.percent));
  card.appendChild(head);
  card.appendChild(make("span", "hit-place", (hasTime(hit) ? "▶ " : "") + placeText(hit)));
  card.appendChild(make("span", "hit-text", shortText(hit.text)));
  return card;
}

function lookCard(hit) {
  const card = button("", "look", function () { openHit(hit); });
  const frame = make("span", "look-frame");
  if (hit.media_id === null) frame.appendChild(make("span", "muted", "그림 없음"));
  else loadPreview(frame, hit.media_id, hit.title);
  card.appendChild(frame);
  card.appendChild(make("span", "hit-title", hit.title));
  card.appendChild(percentMark("유사도", hit.percent));
  card.appendChild(make("span", "hit-place", (hasTime(hit) ? "▶ " : (KIND_NAMES[hit.kind] || "") + " ") + placeText(hit)));
  return card;
}

// 미리보기 그림 => 토큰을 주소에 적지 않으려고 받아서 붙임
async function loadPreview(frame, mediaId, title) {
  const response = await fetch("/api/search/preview/" + mediaId, { headers: { "X-DA-Token": TOKEN } });
  if (response.status !== 200) {
    frame.appendChild(make("span", "muted", "그림을 열 수 없음"));
    return;
  }
  const url = URL.createObjectURL(await response.blob());
  previewUrls.push(url);
  const image = make("img");
  image.alt = title + " 미리보기";
  image.src = url;
  frame.appendChild(image);
}

// [bong][2026-12-29] 채팅의 답 · 근거 칸에 도면 · 사진 미리보기 (FR-025)
// -in : box = 그림을 넣을 칸, docIds = 문서 번호들, isAnswer = 답 아래면 true (제목이 보이고, 누르면 근거 칸이 열림)
// [bong][2026-12-29] -option : times = {문서 번호: 찾은 시간}, shown = 근거 칸의 글 · 본 시간 (동영상을 재생해도 남게) (FR-027)
async function showPictures(box, docIds, isAnswer, times, shown) {
  const query = docIds.map(function (docId) {
    const at = times ? times[docId] : null;
    return "doc_id=" + encodeURIComponent(docId) + "&at=" + (at === null || at === undefined ? "" : at);
  }).join("&");
  const response = await api("GET", "/api/search/pictures?" + query).catch(function () { return { status: 0, data: {} }; });
  const documents = response.status === 200 ? response.data.documents : [];
  if (documents.length === 0) {                                                // 글 문서뿐이거나 찾기가 꺼짐
    box.remove();
    return;
  }
  const wasAtBottom = logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight < 40;      // 위로 올려 읽는 중이면 끌어내리지 않음
  for (const doc of documents) {
    const card = make("figure", "picture-card");
    const frames = make("div", "picture-frames");
    if (doc.pictures.length > 1) frames.classList.add("many");
    card.appendChild(frames);
    if (isAnswer) {
      const caption = button(doc.title + " (" + (KIND_NAMES[doc.kind] || "") + ")", "picture-title", function () { showEvidence(doc.doc_id, caption); });
      caption.title = "근거 원문 보기";
      card.appendChild(caption);
    }
    box.appendChild(card);
    // [bong][2026-12-29] 동영상 => 장면을 누르면 근거 칸에서 그 시간부터 재생
    const isVideo = doc.kind === "video";
    const hit = { doc_id: doc.doc_id, title: doc.title, kind: doc.kind, start_ms: doc.is_found ? doc.start_ms : null, end_ms: doc.is_found ? doc.end_ms : null,
                  text: shown ? shown.text : "", looked_ms: shown ? shown.looked_ms : undefined };
    if (isVideo) {
      const label = (doc.is_found ? "찾은 장면 " : "첫 장면 ") + clock(doc.start_ms) + " ~ " + clock(doc.end_ms) + " — 누르면 여기부터 재생";
      card.insertBefore(make("div", "ev-place", label), frames);
    }
    for (const mediaId of doc.pictures) {
      const frame = isVideo ? button("", "picture-frame", function () { playAt(hit, doc.start_ms); }) : make("div", "picture-frame");
      frames.appendChild(frame);
      await loadPreview(frame, mediaId, doc.title);
    }
  }
  box.appendChild(make("div", "picture-note", "색인할 때 저장한 작은 미리보기입니다. 자세한 것은 원본 파일을 열어 보세요."));
  if (isAnswer && wasAtBottom) scrollDown();
}

// 오른쪽 칸에 원문 조각
function showText(hit) {
  stopPlayer();
  evidenceBody.replaceChildren(make("div", "ev-title", hit.title));
  const place = placeText(hit);
  if (place) evidenceBody.appendChild(make("div", "ev-place", place));
  // [bong][2026-12-29] 도면 · 3D · 이미지면 글 위에 미리보기 (FR-026)
  if (["cad", "cad3d", "image"].includes(hit.kind)) {
    const pictures = make("div", "ev-pictures");
    evidenceBody.appendChild(pictures);
    showPictures(pictures, [hit.doc_id], false);
  }
  showScene(hit, 0);                                                           // 이름으로 찾은 동영상은 시간이 없음 => 첫 장면
  if (hit.text) evidenceBody.appendChild(make("div", "ev-text", hit.text));
  else evidenceBody.appendChild(make("p", "muted", "생김새로 찾은 것이라 보일 글이 없습니다. 원본은 [색인] 탭의 경로에서 열 수 있습니다."));
  evidenceClose.hidden = false;
}


//----------------------------------------------------------------------
// 비슷한 동영상 · 녹음 결과
//----------------------------------------------------------------------
function showSimilar(box, found) {
  [["화면이 비슷한 것", found.scene_hits, found.question.scenes], ["말한 내용이 비슷한 것", found.speech_hits, found.question.speech]].forEach(function (part) {
    if (part[2] === 0) return;                                                 // 견줄 것이 없음 (까닭은 위 안내에)
    const section = make("section", "find-column");
    section.appendChild(make("h2", "", part[0]));
    if (part[1].length === 0) section.appendChild(make("p", "muted", "찾은 것이 없습니다"));
    part[1].forEach(function (hit) { section.appendChild(similarCard(hit)); });
    box.appendChild(section);
  });
  box.appendChild(make("p", "muted", "비슷한 것이 없어도 가장 가까운 것을 보여 줍니다. 유사도는 맞을 확률이 아니니 눌러서 직접 확인해 주세요."));
}

function similarCard(hit) {
  const card = make("div", "hit similar");
  const head = make("span", "hit-head");
  head.appendChild(make("span", "hit-kind", KIND_NAMES[hit.kind] || hit.kind));
  head.appendChild(make("span", "hit-title", hit.title));
  const matchText = hit.matched > 0 ? "물은 파일의 " + hit.asked + "곳 가운데 " + hit.matched + "곳에서 가장 비슷함" : "가장 비슷한 곳은 없음";
  head.appendChild(percentMark("유사도", hit.percent));
  head.appendChild(make("span", "hit-place", matchText));
  card.appendChild(head);
  const spans = make("div", "span-list");
  hit.spans.forEach(function (span) {
    const text = "▶ " + clock(span.start_ms) + "  (물은 파일의 " + clock(span.asked_start_ms) + ")";
    spans.appendChild(button(text, "secondary", function () { playAt(hit, span.start_ms); }));
  });
  card.appendChild(spans);
  return card;
}


//----------------------------------------------------------------------
// 재생 (오른쪽 칸)
//----------------------------------------------------------------------
function stopPlayer() {
  if (player === null) return;
  player.element.pause();
  player.element.removeAttribute("src");                                       // 받던 것도 멈춤
  player.element.load();
  player = null;
}

evidenceClose.addEventListener("click", stopPlayer);

async function playAt(hit, startMs) {
  // 1) 같은 파일이면 자리만 옮김
  if (player !== null && player.doc_id === hit.doc_id) {
    player.place.textContent = clock(startMs) + "부터";
    showHitText(hit, startMs);
    seekAndPlay(player, startMs);
    return;
  }

  // 2) 재생 표 받기
  stopPlayer();
  evidenceBody.replaceChildren(make("div", "ev-title", hit.title));
  evidenceClose.hidden = false;
  const work = startWork(evidenceBody, "재생을 준비하는 중");                      // [bong][2027-01-01] DA-010 FR-027
  const response = await api("POST", "/api/play", { doc_id: hit.doc_id });
  work.stop();
  if (response.status !== 200) {
    evidenceBody.appendChild(make("div", "ev-note", (response.data.error || "재생할 수 없습니다") + "\n찾은 자리: " + clock(startMs)));
    showHitText(hit, startMs);
    return;
  }

  // 3) 재생기 만들기
  const isVideo = response.data.media_type.startsWith("video/");
  const element = make(isVideo ? "video" : "audio", "player");
  element.controls = true;
  element.preload = "metadata";
  const place = make("div", "ev-place", clock(startMs) + "부터");
  const mine = { doc_id: hit.doc_id, element: element, place: place };
  player = mine;
  element.addEventListener("error", function () {
    if (player !== mine) return;                                               // 멈추며 난 오류
    evidenceBody.appendChild(make("div", "ev-note", "이 브라우저가 재생하지 못하는 파일입니다. 원본을 다른 프로그램으로 " + clock(startMs) + "부터 열어 주세요."));
  });
  evidenceBody.replaceChildren(make("div", "ev-title", hit.title), place, element);
  if (response.data.is_rough) {
    evidenceBody.appendChild(make("div", "ev-note", "이 mp3는 길이 정보가 없어 브라우저가 다른 곳(몇 분까지)을 들려줄 수 있습니다. 아래 글과 다르면 다른 프로그램으로 " + clock(startMs) + "부터 들어 주세요."));
  }
  showHitText(hit, startMs);
  element.src = response.data.url;
  seekAndPlay(mine, startMs);
}

// 그 자리로 옮기고 재생 (길이를 알기 전이면 안 뒤에)
function seekAndPlay(target, startMs) {
  const element = target.element;
  function move() {
    element.currentTime = startMs / 1000;
    element.play().catch(function () { });                                     // 브라우저가 저절로 재생을 막으면 사용자가 누름
  }
  if (element.readyState >= 1) move();
  else element.addEventListener("loadedmetadata", move, { once: true });
}

function showHitText(hit, startMs) {
  showScene(hit, startMs);
  const old = evidenceBody.querySelector(".ev-text");
  if (old) old.remove();
  if (hit.text) evidenceBody.appendChild(make("div", "ev-text", hit.text));
  if (hit.looked_ms) showLooked(hit);
}

//----------------------------------------------------------------------
// [bong][2026-12-29] 동영상이면 찾은 시간의 장면 그림 (FR-026) => 재생이 안 되거나 원본이 없어도 보임. 누르면 그 장면부터 재생
// -in : hit = 찾은 결과 (장면으로 찾은 것은 media_id 가 있음), startMs = 누른 시간
//----------------------------------------------------------------------
async function showScene(hit, startMs) {
  const old = evidenceBody.querySelector(".ev-scene");
  if (old) old.remove();
  if (hit.kind !== "video") return;
  const box = make("div", "ev-scene");
  evidenceBody.appendChild(box);
  let scene = { media_id: hit.media_id, start_ms: hit.start_ms, end_ms: hit.end_ms };
  const isMine = hit.media_id && startMs >= hit.start_ms && startMs < hit.end_ms;      // 다른 시간을 누르면 그 시간의 장면으로
  if (!isMine) {
    const path = "/api/search/scene?doc_id=" + encodeURIComponent(hit.doc_id) + "&at_ms=" + Math.max(Math.floor(startMs), 0);
    const response = await api("GET", path).catch(function () { return { status: 0, data: {} }; });
    scene = response.status === 200 ? response.data : {};
  }
  if (!box.isConnected) return;                                                // 그사이 다른 것을 누름
  if (!scene.media_id) {
    box.remove();
    return;
  }
  box.appendChild(make("div", "ev-place", (hasTime(hit) || startMs > 0 ? "찾은 장면 " : "첫 장면 ") + clock(scene.start_ms) + " ~ " + clock(scene.end_ms) + " — 누르면 여기부터 재생"));
  const frame = button("", "picture-frame", function () { playAt(hit, scene.start_ms); });
  box.appendChild(frame);
  await loadPreview(frame, scene.media_id, hit.title);
}

//----------------------------------------------------------------------
// [bong][2026-12-27] 답을 쓰려고 모델이 본 장면의 시간들 (DA-030 FR-015) => 누르면 그 시간부터 재생. 재생하는 동안에도 남아 있음
// -in : hit = {doc_id, title, text, looked_ms: [1577, 4732, …]}
//----------------------------------------------------------------------
function showLooked(hit) {
  const old = evidenceBody.querySelector(".ev-looked");
  if (old) old.remove();
  const box = make("div", "ev-looked");
  box.appendChild(make("div", "ev-place", "모델이 본 장면 " + hit.looked_ms.length + "장 — 눌러서 직접 확인해 주세요"));
  const list = make("div", "span-list");
  hit.looked_ms.forEach(function (ms) {
    list.appendChild(button("▶ " + clock(ms), "secondary", function () { playAt(hit, ms); }));
  });
  box.appendChild(list);
  const text = evidenceBody.querySelector(".ev-text");                         // 긴 글 아래로 밀리지 않게 글 앞에
  evidenceBody.insertBefore(box, text);
}


//----------------------------------------------------------------------
// 이 파일 안에서만 찾기
//----------------------------------------------------------------------
function setScope(doc) {
  scopeDoc = doc;
  $("scope-row").hidden = doc === null;
  $("scope-name").textContent = doc === null ? "" : doc.title;
  $("find-query").placeholder = doc === null ? "찾을 말 (예: 배관 누수)" : "이 파일 안에서 찾을 말";
}

$("scope-clear").addEventListener("click", function () {
  setScope(null);
  $("find-query").focus();
});


//----------------------------------------------------------------------
// 파일 올리기
//----------------------------------------------------------------------
$("file-pick").addEventListener("click", function () { $("file-input").click(); });
$("file-input").addEventListener("change", function () {
  const file = $("file-input").files[0];
  $("file-input").value = "";                                                  // 같은 파일을 다시 골라도 되게
  if (file) uploadFile(file);
});

// 끌어다 놓기
views.find.addEventListener("dragover", function (event) {
  event.preventDefault();
  views.find.classList.add("dropping");
});
views.find.addEventListener("dragleave", function (event) {
  if (event.target === views.find) views.find.classList.remove("dropping");
});
views.find.addEventListener("drop", function (event) {
  event.preventDefault();
  views.find.classList.remove("dropping");
  const file = event.dataTransfer.files[0];
  const canUpload = searchStatus !== null && searchStatus.enabled && !$("file-row").hidden;
  if (file && canUpload) uploadFile(file);
});

// 진행 줄 -in : ratio = 0 ~ 1 (모르면 null), startedAt = [bong][2027-01-01] 시작한 때 (Date.now() 값), note = 옆에 적을 말 (DA-010 FR-027)
function showProgress(text, ratio, onStop, startedAt, note) {
  const box = $("file-state");
  box.hidden = false;
  box.replaceChildren();
  const notes = [];
  if (note) notes.push(note);
  if (ratio !== null) notes.push(Math.floor(ratio * 100) + "%");
  startWork(box, text, { startedAt: startedAt }).note(notes.join(" · "));
  if (ratio !== null) {
    const bar = make("progress");
    bar.max = 1;
    bar.value = ratio;
    box.appendChild(bar);
  }
  if (onStop) box.appendChild(button("멈춤", "secondary", onStop));
}

function showFileError(text) {
  const box = $("file-state");
  box.hidden = false;
  box.replaceChildren(make("span", "bad", text));
}

function uploadFile(file) {
  dropPending();
  if (!endingIn(file.name, searchStatus.picture_extensions.concat(searchStatus.av_extensions))) {
    showFileError("받을 수 없는 형식입니다: " + file.name);
    return;
  }
  if (file.size > searchStatus.upload_max) {
    showFileError("파일이 너무 큽니다 (" + sizeText(file.size) + ", 상한 " + sizeText(searchStatus.upload_max) + ")");
    return;
  }
  if (uploadRequest !== null) uploadRequest.abort();
  const request = new XMLHttpRequest();                                        // fetch 는 올린 만큼을 알려 주지 않음
  uploadRequest = request;
  request.open("POST", "/api/uploads");
  request.setRequestHeader("X-DA-Token", TOKEN);
  request.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
  request.setRequestHeader("Content-Type", "application/octet-stream");
  const stop = function () { request.abort(); };
  const startedAt = Date.now();                                                // [bong][2027-01-01] DA-010 FR-027
  showProgress(file.name + " 올리는 중", 0, stop, startedAt);
  request.upload.addEventListener("progress", function (event) {
    if (!event.lengthComputable) return;
    if (event.loaded < event.total) showProgress(file.name + " 올리는 중", event.loaded / event.total, stop, startedAt);
    else showProgress("올린 파일을 확인하는 중", null, stop, startedAt);          // [bong][2027-01-01] DA-010 FR-027
  });
  request.addEventListener("load", function () {
    uploadRequest = null;
    let data = {};
    try { data = JSON.parse(request.responseText); } catch (e) { data = {}; }
    if (request.status === 201) useFile(data);
    else showFileError(data.error || "올리지 못했습니다");
  });
  request.addEventListener("error", function () { uploadRequest = null; showFileError("올리는 도중에 끊겼습니다"); });
  request.addEventListener("abort", function () { if (uploadRequest === request) { uploadRequest = null; showFileError("올리기를 멈췄습니다"); } });
  request.send(file);
}

// 다 받은 파일로 할 일 => 이미지 · 도면 · 3D 는 바로 찾고, 동영상 · 녹음은 무엇을 할지 물음
function useFile(file) {
  if (file.mode !== "av") {
    $("file-state").hidden = true;
    searchSimilar({ file_id: file.file_id }, file.name);
    return;
  }
  pendingFile = file;
  const box = $("file-state");
  box.hidden = false;
  const inside = button("이 안에서 찾기", "", function () { prepareInside(file); });
  inside.disabled = searchStatus.index_reason !== "";
  inside.title = searchStatus.index_reason;
  box.replaceChildren(make("span", "", file.name + " (" + sizeText(file.size) + ")을 받았습니다."), inside,
    button("비슷한 것 찾기", "", function () { findSimilar(file); }), button("지우기", "secondary", dropPending),
    make("span", "muted wide", "이 안에서 찾기: 파일을 보관하고 색인합니다(채팅의 근거로도 쓰임). 비슷한 것 찾기: 찾은 뒤 파일을 지웁니다."));
}

// 고르지 않은 파일 지우기
function dropPending() {
  if (pendingFile === null) return;
  api("POST", "/api/uploads/drop", { file_id: pendingFile.file_id });
  pendingFile = null;
  $("file-state").hidden = true;
}

function findSimilar(file) {
  pendingFile = null;
  $("file-state").hidden = true;
  $("find-results").replaceChildren();
  searchSimilar({ file_id: file.file_id }, file.name);
}

// 보관하고 색인 => 끝나면 '이 파일 안에서만' 으로 바꿈
async function prepareInside(file) {
  const response = await api("POST", "/api/uploads/prepare", { file_id: file.file_id });
  if (response.status !== 202) {
    $("file-state").appendChild(make("span", "bad wide", response.data.error || "준비하지 못했습니다"));
    return;
  }
  pendingFile = null;
  pollJob();
}


//----------------------------------------------------------------------
// 주소로 받기
//----------------------------------------------------------------------
$("url-form").addEventListener("submit", async function (event) {
  event.preventDefault();
  const url = $("url-input").value.trim();
  if (url === "") return;
  dropPending();
  fetchStartedAt = Date.now();
  showProgress("주소에 접속하는 중", null, null, fetchStartedAt);
  const response = await api("POST", "/api/uploads/url", { url: url });
  if (response.status !== 202) {
    showFileError(response.data.error || "받지 못했습니다");
    return;
  }
  pollFetch();
});

let fetchStartedAt = 0;                 // [bong][2027-01-01] DA-010 FR-027

async function pollFetch() {
  const response = await api("GET", "/api/uploads/url");
  if (response.status !== 200) {
    showFileError(response.data.error || "받는 상태를 알 수 없습니다");
    return;
  }
  const state = response.data.fetch;
  if (state.state === "running") {
    const ratio = state.size > 0 ? state.received / state.size : null;
    showProgress((state.name || "파일") + " 받는 중", ratio, function () { api("POST", "/api/uploads/url/stop"); }, fetchStartedAt, sizeText(state.received));
    setTimeout(pollFetch, POLL_MS);
  } else if (state.error) {
    showFileError(state.error);
  } else if (state.file) {
    $("url-input").value = "";
    useFile(state.file);
  }
}


//----------------------------------------------------------------------
// 색인 진행 (두 탭이 같이 씀)
//----------------------------------------------------------------------
async function pollJob() {
  if (isPolling) return;
  isPolling = true;
  let isRunning = true;
  let seenRunning = false;
  while (isRunning) {
    const response = await api("GET", "/api/index/job").catch(function () { return { status: 0, data: {} }; });
    if (response.status !== 200) break;
    const job = response.data.job;
    isRunning = job.state === "running";
    seenRunning = seenRunning || isRunning;
    showJob(job, seenRunning);
    if (isRunning) await new Promise(function (resolve) { setTimeout(resolve, POLL_MS); });
  }
  isPolling = false;
}

// -in : isFresh = 이 화면이 도는 것을 봤는지 (아니면 앞서 끝난 작업이라 [찾기] 탭은 그대로 둠)
function showJob(job, isFresh) {
  const box = $("job");
  box.hidden = job.state === "none";
  if (job.state === "none") return;
  box.replaceChildren(make("div", "job-title", (job.kind === "upload" ? "올린 파일 준비: " : "색인: ") + job.label));
  const stop = function () { api("POST", "/api/index/stop"); };
  if (job.state === "running") {
    const count = job.total > 0 ? job.current + "/" + job.total + " · " : "";
    const startedAt = job.started_at * 1000;                                    // [bong][2027-01-01] DA-010 FR-027
    const text = count + job.line + (job.is_stopping ? " — 지금 파일까지만 하고 멈춥니다" : "");
    const line = make("div", "job-line");
    box.appendChild(line);
    startWork(line, job.kind === "upload" ? "준비하는 중" : "색인하는 중", { startedAt: startedAt }).note(text);
    if (job.total > 0) {
      const bar = make("progress");
      bar.max = job.total;
      bar.value = Math.max(job.current - 1, 0);
      box.appendChild(bar);
    }
    if (!job.is_stopping) box.appendChild(button("멈춤", "secondary", stop));
    if (job.kind === "upload") showProgress(job.label + " 준비하는 중", null, stop, startedAt, job.line);
    return;
  }

  // 끝남
  if (job.report) {
    const report = job.report;
    const counts = "새로 " + report.added + " · 바뀜 " + report.updated + " · 그대로 " + report.skipped + " · 실패 " + report.failed.length + " (" + job.elapsed_sec + "초)";
    box.appendChild(make("div", "job-line", counts));
    if (report.stopped) box.appendChild(make("div", "find-note", "중간에 멈춤: " + report.stopped + ". 같은 단추를 다시 누르면 이어서 합니다."));
    report.failed.forEach(function (failure) { box.appendChild(make("div", "find-note bad", failure.path + "\n" + failure.reason)); });
    // [bong][2026-12-30] 안전 검사로 건너뛴 파일 · 알릴 것 (DA-039)
    const blocked = report.blocked || [];
    if (blocked.length) box.appendChild(make("div", "find-note bad", "안전 검사로 건너뜀 " + blocked.length));
    blocked.forEach(function (row) { box.appendChild(make("div", "find-note bad", row.path + "\n" + row.reason)); });
    (report.notices || []).forEach(function (notice) { box.appendChild(make("div", "find-note", notice)); });
    const unsupported = Object.keys(report.unsupported).map(function (extension) { return extension + " " + report.unsupported[extension] + "개"; });
    if (unsupported.length > 0) box.appendChild(make("div", "find-note", "설정이 꺼져 있어 지나친 형식: " + unsupported.join(", ")));
  }
  if (job.error) box.appendChild(make("div", "find-note bad", job.error));
  if (!isFresh) return;
  loadDocuments();
  if (job.kind === "upload") {
    if (job.doc_id) {
      $("file-state").hidden = true;
      $("find-results").replaceChildren(make("p", "muted", "준비됐습니다. 이 파일 안에서 찾을 말을 적어 주세요."));
      setScope({ doc_id: job.doc_id, title: job.label });
      if (!views.find.hidden) $("find-query").focus();
    } else {
      showFileError(job.error || "준비하지 못했습니다");
    }
  }
}


//----------------------------------------------------------------------
// [색인] 탭 — 폴더 고르기
//----------------------------------------------------------------------
// [bong][2026-12-29] [폴더 고르기] · 파일 보기 · 위로 (FR-023 · FR-024)
function showRoots() {
  const box = $("roots");
  say($("index-block"), searchStatus.index_reason, true);
  if (folderPath !== "") return;                                               // 폴더를 열어 보는 중이면 그대로
  box.replaceChildren();
  if (searchStatus.can_pick) box.appendChild(pickRow());
  if (searchStatus.roots.length === 0) {
    box.appendChild(make("p", "muted", searchStatus.can_pick ? "아직 고른 폴더가 없습니다. [폴더 고르기]를 눌러 주세요."
      : "허락된 폴더가 없습니다. 설정 [web.search].index_roots 에 폴더를 적어 주세요."));
  }
  searchStatus.roots.forEach(function (root) {
    const row = folderRow(root.path, root.path, root.exists);
    if (root.picked) row.appendChild(button("목록에서 빼기", "secondary", function () { unpickFolder(root.path, row); }));
    box.appendChild(row);
  });
}

// 폴더 선택 창은 이 컴퓨터의 창이라 브라우저 밖에 뜸 => 기다리는 동안 알림
function pickRow() {
  const row = make("div", "pick-row");
  const note = make("span", "muted", "색인할 폴더를 이 컴퓨터에서 고릅니다. 문서 · 도면 · 사진 · 동영상이 든 폴더를 고르세요.");
  const pick = button("폴더 고르기", "", async function () {
    pick.disabled = true;
    note.className = "muted";
    note.textContent = "폴더 선택 창을 열었습니다. 안 보이면 다른 창 뒤를 봐 주세요.";
    const response = await api("POST", "/api/index/pick").catch(function () { return { status: 0, data: {} }; });
    pick.disabled = false;
    if (response.status !== 200) {
      note.className = "bad";
      note.textContent = response.data.error || "폴더 선택 창을 띄우지 못했습니다";
      return;
    }
    if (response.data.path === "") {
      note.textContent = "고르지 않았습니다.";
      return;
    }
    await loadStatus();
    openFolder(response.data.path);
  });
  pick.disabled = searchStatus.index_reason !== "";
  row.appendChild(pick);
  row.appendChild(note);
  return row;
}

async function unpickFolder(path, row) {
  const response = await api("POST", "/api/index/unpick", { path: path });
  if (response.status === 200) {
    await loadStatus();
    showRoots();
  } else {
    row.appendChild(make("div", "row-note bad", response.data.error || "빼지 못했습니다"));
  }
}

function folderRow(path, name, exists) {
  const row = make("div", "folder-row");
  row.appendChild(make("span", "folder-name", name + (exists ? "" : " (폴더 없음)")));
  const isBlocked = !exists || searchStatus.index_reason !== "";
  const open = button("열기", "secondary", function () { openFolder(path); });
  const run = button("모두 색인", "", function () { startIndex(path, false, row); });
  open.disabled = isBlocked;
  run.disabled = isBlocked;
  row.appendChild(open);
  row.appendChild(run);
  return row;
}

// 파일 하나 => 이 파일만 색인
function fileRow(file) {
  const row = make("div", "folder-row inner");
  row.appendChild(make("span", "folder-name", file.name));
  row.appendChild(make("span", "muted", sizeText(file.size)));
  row.appendChild(button("색인", "secondary", function () { startIndex(file.path, false, row); }));
  return row;
}

async function openFolder(path) {
  const response = await api("GET", "/api/index/folders?path=" + encodeURIComponent(path));
  const box = $("roots");
  if (response.status !== 200) {
    box.appendChild(make("p", "find-note bad", response.data.error || "폴더를 열 수 없습니다"));
    return;
  }
  const found = response.data;
  folderPath = path;
  // 1) 돌아가기 단추와 지금 폴더
  const moves = make("div", "pick-row");
  moves.appendChild(button("← 처음으로", "secondary", function () { folderPath = ""; showRoots(); }));
  if (found.parent !== "") moves.appendChild(button("↑ 위 폴더", "secondary", function () { openFolder(found.parent); }));
  const current = folderRow(path, path, true);
  current.querySelector("button").remove();                                    // 이미 연 폴더라 [열기]는 뺌
  box.replaceChildren(moves, current);
  // 2) 안의 폴더 · 파일
  found.folders.forEach(function (folder) {
    const row = folderRow(folder.path, "📁 " + folder.name, true);
    row.classList.add("inner");
    box.appendChild(row);
  });
  found.files.forEach(function (file) { box.appendChild(fileRow(file)); });
  // 3) 다 보이지 않은 것
  const notes = [];
  if (found.folders.length === 0 && found.file_count === 0) notes.push("이 폴더에는 색인할 수 있는 파일이 없습니다.");
  if (found.file_count > found.files.length) notes.push("파일 " + found.file_count + "개 가운데 앞의 " + found.files.length + "개만 보였습니다. [모두 색인]은 전부 색인합니다.");
  if (found.other_count > 0) notes.push("색인할 수 없는 형식의 파일 " + found.other_count + "개는 보이지 않습니다.");
  notes.forEach(function (text) { box.appendChild(make("p", "muted", text)); });
}

async function startIndex(path, isConfirmed, row) {
  row.querySelectorAll(".row-note").forEach(function (note) { note.remove(); });
  const response = await api("POST", "/api/index/start", { path: path, confirmed: isConfirmed });
  if (response.status === 202) {
    pollJob();
    return;
  }
  const note = make("div", "row-note");
  if (response.status === 200) {                                               // 파일이 많음 => 한 번 더 물음
    note.appendChild(make("span", "", "파일이 " + response.data.confirm + "개입니다. 색인할까요?"));
    note.appendChild(button("네, 색인", "", function () { startIndex(path, true, row); }));
    note.appendChild(button("아니요", "secondary", function () { note.remove(); }));
  } else {
    note.appendChild(make("span", "bad", response.data.error || "색인을 시작하지 못했습니다"));
  }
  row.appendChild(note);
}


//----------------------------------------------------------------------
// [색인] 탭 — 색인한 것 목록
//----------------------------------------------------------------------
async function loadDocuments() {
  if (searchStatus !== null && !searchStatus.enabled) return;
  const response = await api("GET", "/api/index/documents");
  const box = $("documents");
  if (response.status !== 200) {
    if (response.status !== 409) box.replaceChildren(make("p", "find-note bad", response.data.error || "목록을 열 수 없습니다"));
    return;
  }
  const documents = response.data.documents;
  $("document-count").textContent = documents.length + "개";
  box.replaceChildren();
  if (documents.length === 0) box.appendChild(make("p", "muted", "색인한 것이 없습니다"));
  documents.forEach(function (doc) { box.appendChild(documentRow(doc)); });
  filterDocuments();
}

function documentRow(doc) {
  const row = make("div", "doc-row");
  row.dataset.name = (doc.title + " " + doc.path).toLowerCase();
  const main = make("div", "doc-main");
  const head = make("div", "hit-head");
  head.appendChild(make("span", "hit-kind", KIND_NAMES[doc.kind] || doc.kind));
  head.appendChild(make("span", "hit-title", doc.title));
  if (doc.is_upload) head.appendChild(make("span", "hit-kind upload", "올린 파일"));
  if (doc.status !== "ok") head.appendChild(make("span", "bad", STATUS_TEXTS[doc.status] || doc.status));
  main.appendChild(head);
  if (doc.path) main.appendChild(make("div", "hit-place", doc.path));
  if (doc.error) main.appendChild(make("div", "find-note bad", doc.error));
  row.appendChild(main);

  const buttons = make("div", "doc-buttons");
  const isAv = doc.kind === "audio" || doc.kind === "video";
  if (doc.status === "ok" && isAv) {
    buttons.appendChild(button("안에서 찾기", "secondary", function () {
      showTab("find");
      setScope({ doc_id: doc.doc_id, title: doc.title });
      $("find-results").replaceChildren();
    }));
  }
  if (doc.status === "ok" && doc.kind === "document") {                        // [bong][2026-12-28] DA-032
    const parse = button("파싱 보기", "secondary", function () { toggleParse(doc, row, parse); });
    parse.setAttribute("aria-expanded", "false");
    buttons.appendChild(parse);
  }
  if (doc.status === "ok" && doc.kind !== "document") {
    buttons.appendChild(button("비슷한 것", "secondary", function () {
      showTab("find");
      setScope(null);
      searchSimilar({ doc_id: doc.doc_id }, doc.title);
    }));
  }
  const remove = button("빼기", "secondary", function () { askRemove(doc, row); });
  remove.disabled = searchStatus !== null && searchStatus.index_reason !== "";
  buttons.appendChild(remove);
  row.appendChild(buttons);
  return row;
}

//----------------------------------------------------------------------
// [bong][2026-12-28] [색인] 탭 — 파싱 보기 (DA-032)
// - 원본을 다시 읽어 파서가 어디서 잘랐는지 보임. 청크를 누르면 글이 펼쳐지고, [문제 있음] 으로 적어 둘 수 있음
//----------------------------------------------------------------------
async function toggleParse(doc, row, opener) {
  const old = row.querySelector(".parse-box");
  if (old) {                                                                   // 다시 누르면 접음
    old.remove();
    opener.setAttribute("aria-expanded", "false");
    return;
  }
  const box = make("div", "parse-box");
  opener.setAttribute("aria-expanded", "true");
  row.appendChild(box);
  await loadParse(doc, box, 0);
}

async function loadParse(doc, box, offset) {
  const waiting = make("p", "muted");
  waiting.setAttribute("aria-live", "polite");
  box.appendChild(waiting);
  startWork(waiting, "원본을 읽는 중");                                         // [bong][2027-01-01] DA-010 FR-027
  const response = await api("GET", "/api/index/parse?doc_id=" + encodeURIComponent(doc.doc_id) + "&offset=" + offset + "&limit=50");
  waiting.remove();
  if (response.status !== 200) {
    const note = make("p", "find-note bad", response.data.error || "읽지 못했습니다");
    note.setAttribute("role", "alert");
    box.appendChild(note);
    return;
  }
  const view = response.data;
  if (offset === 0) parseHead(view, box);
  view.chunks.forEach(function (chunk) { box.appendChild(parseChunk(doc, chunk, view.issue_kinds)); });
  const shown = offset + view.chunks.length;
  if (shown < view.chunk_count) {
    const more = button("더 보기 (" + shown + "/" + view.chunk_count + ")", "secondary", function () { more.remove(); loadParse(doc, box, shown); });
    box.appendChild(more);
  }
}

// 형식 · 청크 수 · 경고 · 색인 당시와 같은지
function parseHead(view, box) {
  const version = view.parser_version.split(" ")[0];
  box.appendChild(make("div", "", view.format + " · 청크 " + view.chunk_count + "개 · 파서 " + version));
  if (view.same_as_index === false) {
    box.appendChild(make("p", "find-note", "색인 당시와 파서 설정이 다릅니다. 지금 검색은 옛 결과를 쓰므로 아래와 다를 수 있습니다. 다시 색인하면 같아집니다."));
  }
  if (view.same_as_index === null) box.appendChild(make("p", "muted", "색인 당시의 파서 설정과는 비교할 수 없습니다."));
  view.warnings.forEach(function (warning) { box.appendChild(make("p", "find-note", warning)); });
  if (view.chunks.every(function (chunk) { return chunk.page_from === null; })) box.appendChild(make("p", "muted", "쪽 정보 없음"));
}

function parseChunk(doc, chunk, kinds) {
  const item = make("details", "parse-chunk");
  const head = make("summary", "");
  head.appendChild(make("span", "hit-kind", "청크 " + chunk.no));
  head.appendChild(make("span", "", chunk.path.join(" > ") || "(머리 줄 없음)"));
  const facts = [];
  if (chunk.page_from !== null) facts.push(chunk.page_to && chunk.page_to !== chunk.page_from ? chunk.page_from + "~" + chunk.page_to + "쪽" : chunk.page_from + "쪽");
  facts.push(chunk.tokens + "토큰");
  if (chunk.has_table) facts.push("표");
  head.appendChild(make("span", "muted", facts.join(" · ")));
  item.appendChild(head);
  item.appendChild(make("pre", "parse-text", chunk.text));
  item.appendChild(issueForm(doc, chunk, kinds));
  return item;
}

// [문제 있음] => 종류를 고르고 적기
function issueForm(doc, chunk, kinds) {
  const form = make("div", "row-note");
  const open = button("문제 있음", "secondary", function () {
    const select = make("select", "");
    select.setAttribute("aria-label", "문제 종류");
    Object.keys(kinds).forEach(function (kind) {
      const option = make("option", "", kinds[kind]);
      option.value = kind;
      select.appendChild(option);
    });
    const note = make("input", "");
    note.type = "text";
    note.maxLength = 1000;
    note.placeholder = "메모 (없어도 됨)";
    note.setAttribute("aria-label", "메모");
    const result = make("span", "");
    result.setAttribute("aria-live", "polite");
    const save = button("적기", "", async function () {
      save.disabled = true;                                                    // 두 번 눌러 두 줄이 되지 않게
      const response = await api("POST", "/api/index/parse/issue", { doc_id: doc.doc_id, chunk_no: chunk.no, kind: select.value, note: note.value });
      if (response.status !== 200) {
        save.disabled = false;
        result.className = "bad";
        result.textContent = response.data.error || "적지 못했습니다";
        return;
      }
      const saved = response.data.text_saved ? "청크 글 앞부분과 메모도 남겼습니다" : "문서 글과 메모는 남기지 않았습니다";
      form.replaceChildren(make("span", "muted", "적었습니다: " + kinds[select.value] + " · " + saved), open);
    });
    form.replaceChildren(select, note, save, button("취소", "secondary", function () { form.replaceChildren(open); }), result);
    select.focus();
  });
  form.appendChild(open);
  return form;
}

// 빼기 전에 한 번 더 물음
function askRemove(doc, row) {
  if (row.querySelector(".row-note")) return;
  const note = make("div", "row-note");
  const text = doc.is_upload ? "색인에서 빼고, 올려서 보관한 파일도 지웁니다. 되돌릴 수 없습니다." : "색인에서만 뺍니다. 원본 파일은 그대로 있습니다.";
  note.appendChild(make("span", "", text));
  note.appendChild(button("네, 빼기", "", async function () {
    const response = await api("POST", "/api/index/remove", { doc_id: doc.doc_id });
    if (response.status !== 200) {
      note.replaceChildren(make("span", "bad", response.data.error || "빼지 못했습니다"));
      return;
    }
    if (scopeDoc !== null && scopeDoc.doc_id === doc.doc_id) setScope(null);
    loadDocuments();
  }));
  note.appendChild(button("아니요", "secondary", function () { note.remove(); }));
  row.appendChild(note);
}

function filterDocuments() {
  const word = $("document-filter").value.trim().toLowerCase();
  document.querySelectorAll(".doc-row").forEach(function (row) { row.hidden = !row.dataset.name.includes(word); });
}

$("document-filter").addEventListener("input", filterDocuments);

//----------------------------------------------------------------------
// [bong][2027-01-02] 누른 단추 바로 아래에서 한 번 더 물음 => 브라우저의 물음 창(confirm)을 막는 화면에서도 되게
// -in : near = 누른 단추, question = '모두 지울까요?', yes = '모두 지우기'
// -out: true = 그렇게 함, false = 취소 (같은 단추를 다시 누르면 앞의 물음은 취소)
//----------------------------------------------------------------------
let openAsk = null;
function askFirst(near, question, yes) {
  if (openAsk !== null) openAsk(false);
  return new Promise(function (resolve) {
    const row = make("div", "file-row ask-first");
    function finish(answer) {
      openAsk = null;
      row.remove();
      resolve(answer);
    }
    openAsk = finish;
    const no = button("취소", "secondary", function () { finish(false); near.focus(); });
    row.append(make("span", "", question), button(yes, "", function () { finish(true); }), no);
    near.insertAdjacentElement("afterend", row);
    no.focus();                                    // 바로 Enter 를 눌러도 지워지지 않게
  });
}
