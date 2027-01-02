//----------------------------------------------------------------------
// deepagent 웹 화면 [예약] 탭 (DA-051 US3) — 빌드 없는 JS
// - 말이나 칸으로 적기 → 내용 확인 카드 → 지금 한 번 해 보기 · 이대로 허락하고 예약 → 지난 결과 열기
// - 확인하기 전에는 아무것도 저장하지 않음. 허락할 때 보인 카드의 지문을 그대로 보냄
// - 보고서는 프로그램이 못 도는 틀(sandbox) 안에서 보임. 사이트 이름 · 제목 같은 남의 글은 textContent 로만
// - 글마다 [더 물어보기] · [좋아요] · [관심 없음] · [이 사이트 빼기] (US5). 단추는 잠근 틀 밖의 목록에 둠
// - app.js 의 make · api · newTurn, find.js 의 $ · button · say · showTab, progress.js 의 startWork · showWaiting, worklog.js 의 canFill · fillFrom 을 함께 씀
//----------------------------------------------------------------------
"use strict";

const PLAN_POLL_MS = 30000;             // 예약이 저절로 돌았는지 보는 사이 (탭을 보는 동안만)
const PLAN_FAST_MS = 1000;              // 만드는 동안
const PLAN_DAYS = ["월", "화", "수", "목", "금", "토", "일"];

let planState = null;                   // 서버가 마지막으로 알려 준 것
let planTimer = null;
let planTurn = 0;                       // 늦게 온 앞 답이 새 답을 덮지 않게
let planDraft = null;                   // 지금 확인하는 카드 {draft, sha, card, values}
let planEditId = "";                    // 고치는 예약
let drawnPlans = "";                    // 그려 둔 목록 => 같으면 다시 그리지 않음
let planWork = null;                    // 만드는 동안의 진행 줄
let planSound = "";                     // 지금 붙인 음성의 임시 주소
let shownResult = null;                 // 지금 열어 둔 보고서 {item, result}
const openChoices = new Set();          // 펼쳐 둔 [다음에 고를 때 쓰는 것] => 목록을 다시 그려도 펼친 채로
let wasMaking = "";                     // 만들던 예약 => 끝나면 결과를 엶


//----------------------------------------------------------------------
// 상태 받아 오기 · 부탁 보내기
//----------------------------------------------------------------------
async function loadPlans() {
  clearTimeout(planTimer);
  planTurn += 1;
  const turn = planTurn;
  let response = null;
  try {
    response = await api("GET", "/api/schedules");
  } catch (e) {                                          // 서버가 꺼짐 => 다음에 다시
    response = { status: 0, data: {} };
  }
  if (turn !== planTurn) return;
  if (response.status === 200) showPlans(response.data);
  else if (!views.schedule.hidden) planTimer = setTimeout(loadPlans, PLAN_POLL_MS);
}

function showPlans(data) {
  clearTimeout(planTimer);
  planState = data;
  $("schedule-tab").hidden = !data.shown;
  if (!data.shown) return;
  $("plan-new").hidden = !data.is_research;
  $("plan-search-box").hidden = !data.is_research;
  if (data.is_research) drawPlanChoices(data);
  drawPlanPractice(data);
  drawPlanMaking(data);
  drawPlanList(data);
  if (!views.schedule.hidden || data.making !== null) planTimer = setTimeout(loadPlans, data.making === null ? PLAN_POLL_MS : PLAN_FAST_MS);
}

// -out: 돌아온 답 | null (안 되면 까닭을 보임)
async function sendPlan(method, path, body) {
  planTurn += 1;
  const turn = planTurn;
  const response = await api(method, "/api/schedules" + path, body);
  if (response.status >= 400) {
    say($("plan-error"), response.data.error || "하지 못했습니다", true);
    loadPlans();
    return null;
  }
  say($("plan-error"), "");
  if (turn === planTurn) showPlans(response.data);
  return response.data;
}


//----------------------------------------------------------------------
// 적는 칸
//----------------------------------------------------------------------
function drawPlanChoices(data) {
  const list = $("plan-recipe");
  if (list.childNodes.length !== data.recipes.length) {
    const chosen = list.value;
    list.replaceChildren(...data.recipes.map(function (recipe) { const option = make("option", "", recipe.name); option.title = recipe.description; return option; }));
    if (chosen !== "") list.value = chosen;
  }
  const search = data.search;
  $("plan-search-state").textContent = search.reason === "" ? "웹에서 찾기: 됩니다" : "웹에서 찾기: " + search.reason + " — 고른 사이트의 새 글 목록은 그대로 읽습니다";
  $("plan-key-form").hidden = !search.needs_key;
}

// 주제 한 줄의 칸들 -in : topic = {name, keywords, range, sites, pick}
function addPlanTopic(topic) {
  const box = make("fieldset", "plan-topic");
  box.appendChild(make("legend", "", "주제"));
  const field = function (label, element, className) {
    const line = make("label", "plan-field");
    line.append(make("span", "", label), element);
    element.classList.add(className);
    box.appendChild(line);
    return element;
  };
  const text = function (value, placeholder) {
    const input = make("input");
    input.type = "text";
    input.maxLength = 300;
    input.autocomplete = "off";
    input.value = value;
    input.placeholder = placeholder;
    return input;
  };
  field("이름", text(topic.name || "", "경제"), "topic-name");
  const range = make("select");
  for (const one of planState.ranges) {
    const option = make("option", "", one.label);
    option.value = one.name;
    range.appendChild(option);
  }
  range.value = topic.range || planState.ranges[0].name;
  field("어디서", range, "topic-range");
  const words = field("찾는 말", text((topic.keywords || []).join(", "), "한국 경제, 물가 (쉼표로 나눔)"), "topic-words");
  const sites = field("볼 사이트", text((topic.sites || []).join(", "), "news.example.com, 매일경제 (쉼표로 나눔)"), "topic-sites");
  const pick = make("input");
  pick.type = "number";
  pick.min = 1;
  pick.max = 10;
  pick.value = topic.pick || 3;
  field("글 수", pick, "topic-pick");

  const note = make("div", "muted topic-note");
  const row = make("div", "file-row");
  const check = button("사이트 확인", "secondary", function () { checkPlanSites(box, note); });
  row.append(check, button("이 주제 빼기", "secondary", function () { box.remove(); }));
  box.append(row, note);
  const showFields = function () {
    words.parentElement.hidden = range.value === "sites";        // 고른 사이트만 볼 때는 찾는 말이 밖으로 나가지 않음
    sites.parentElement.hidden = range.value === "web";
    check.hidden = range.value === "web";
  };
  range.addEventListener("change", showFields);
  showFields();
  $("plan-topics").appendChild(box);
}

function splitWords(text) {
  return text.split(/[,\n]/).map(function (one) { return one.trim(); }).filter(Boolean);
}

// 적은 사이트를 읽을 수 있는지 하나씩
async function checkPlanSites(box, note) {
  const sites = splitWords(box.querySelector(".topic-sites").value);
  note.replaceChildren();
  if (sites.length === 0) { note.textContent = "사이트를 적어 주세요"; return; }
  const work = startWork(note, "사이트를 확인하는 중");
  const rows = await Promise.all(sites.map(function (site) { return api("POST", "/api/schedules/check-site", { site: site, hint: box.querySelector(".topic-name").value }); }));
  work.stop();
  rows.forEach(function (response, index) {
    const isGood = response.status === 200 && response.data.ok;
    note.appendChild(make("div", isGood ? "" : "bad", sites[index] + " — " + (response.data.text || response.data.error || "확인하지 못했습니다")));
  });
}

// 모델이나 고치기가 준 값 → 칸
function fillPlanForm(values) {
  const every = /^(매일|매주|매월)\s*(\S*?)일?\s*(\d\d:\d\d)$/.exec(values.every || "");
  $("plan-name").value = values.name || "";
  $("plan-every").value = every === null ? (values.is_now ? "now" : "") : every[1];
  if (every !== null && every[1] === "매주") $("plan-weekday").value = every[2];
  if (every !== null && every[1] === "매월") $("plan-monthday").value = every[2];
  if (every !== null) $("plan-time").value = every[3];
  else if (values.clock) $("plan-time").value = values.clock;
  $("plan-late").value = values.late_until || planState.late_until;
  $("plan-audio").checked = (values.outputs || ["html", "audio"]).includes("audio");
  $("plan-minutes").value = values.minutes || 3;
  if (values.recipe) $("plan-recipe").value = values.recipe;
  $("plan-topics").replaceChildren();
  const topics = values.topics && values.topics.length > 0 ? values.topics : [{}];
  topics.forEach(addPlanTopic);
  showPlanWhen();
}

function showPlanWhen() {
  const every = $("plan-every").value;
  $("plan-weekday").hidden = every !== "매주";
  $("plan-month-box").hidden = every !== "매월";
  const isOnce = every === "now" || every === "";
  $("plan-time").hidden = isOnce;
  $("plan-late-box").hidden = isOnce;
}
$("plan-every").addEventListener("change", showPlanWhen);

function readPlanForm() {
  const kind = $("plan-every").value;
  const day = kind === "매주" ? " " + $("plan-weekday").value : kind === "매월" ? " " + $("plan-monthday").value + "일" : "";
  const topics = Array.from(document.querySelectorAll("#plan-topics .plan-topic")).map(function (box) {
    return { name: box.querySelector(".topic-name").value.trim(), range: box.querySelector(".topic-range").value, keywords: splitWords(box.querySelector(".topic-words").value),
             sites: splitWords(box.querySelector(".topic-sites").value), pick: Number(box.querySelector(".topic-pick").value) };
  });
  return { name: $("plan-name").value.trim(), every: kind === "now" ? "" : kind + day + " " + $("plan-time").value, late_until: $("plan-late").value, topics: topics,
           outputs: $("plan-audio").checked ? ["html", "audio"] : ["html"], minutes: Number($("plan-minutes").value) };
}


//----------------------------------------------------------------------
// 확인 카드 만들기 -in : body = {text} | {values} => 카드가 나오거나 더 물음
//----------------------------------------------------------------------
async function askPlan(body, text) {
  const note = $("plan-ask-note");
  closePlanDraft();
  say($("plan-error"), "");
  const work = showWaiting(note, text);
  for (const one of ["plan-say", "plan-check"]) $(one).disabled = true;
  const response = await api("POST", "/api/schedules/draft", { recipe: $("plan-recipe").value, id: planEditId, ...body });
  work.stop();
  note.replaceChildren();
  note.hidden = true;
  for (const one of ["plan-say", "plan-check"]) $(one).disabled = false;
  if (response.status !== 200) {
    say($("plan-error"), response.data.error || "확인하지 못했습니다", true);
    return;
  }
  const found = response.data;
  if (found.questions.length > 0) {                      // 모르는 것은 지어내지 않고 칸으로 물음
    fillPlanForm({ ...found.values, clock: found.clock });
    $("plan-form").hidden = false;
    note.hidden = false;
    for (const question of found.questions) note.appendChild(make("div", "plan-question", question));
    return;
  }
  planDraft = found;
  drawPlanDraft(found.card);
}

$("plan-words-form").addEventListener("submit", function (event) {
  event.preventDefault();
  planEditId = "";
  askPlan({ text: $("plan-words").value }, "적은 말을 읽는 중");
});
$("plan-form").addEventListener("submit", function (event) {
  event.preventDefault();
  if ($("plan-every").value === "") { say($("plan-error"), "언제 만들지 골라 주세요", true); return; }
  askPlan({ values: readPlanForm() }, "내용을 확인하는 중");
});
$("plan-by-form").addEventListener("click", function () {
  const form = $("plan-form");
  if (form.hidden && $("plan-topics").childNodes.length === 0) fillPlanForm({ every: "매일 06:00" });
  form.hidden = !form.hidden;
});
$("plan-add-topic").addEventListener("click", function () { addPlanTopic({}); });
// 칸을 고치면 전에 보인 카드로 허락할 수 없게
$("plan-form").addEventListener("input", closePlanDraft);

function closePlanDraft() {
  planDraft = null;
  $("plan-draft").hidden = true;
}

// 허락받을 내용 그대로 보이기
function drawPlanDraft(card) {
  const box = $("plan-draft");
  const list = make("dl", "plan-card");
  const line = function (name, text) { list.append(make("dt", "", name), make("dd", "", text)); };
  line("이름", card.name);
  line("언제", card.when + (card.late_until === "" ? "" : " · 늦어도 " + card.late_until + " (지나면 그날은 쉼)") + (card.next === "" ? "" : " · 첫 번째는 " + card.next));
  for (const topic of card.topics) {
    line("주제", topic.name + " — " + topic.range + " · " + topic.pick + "개");
    if (topic.keywords.length > 0) line("밖으로 나갈 말", topic.keywords.join(", "));
    if (topic.sites.length > 0) line("볼 사이트", topic.sites.join(", "));
  }
  line("형식", card.outputs.includes("audio") ? "보고서(.html) + 음성 약 " + card.minutes + "분" : "보고서(.html)");
  line("저장 폴더", card.folder);
  const buttons = make("div", "file-row");
  buttons.appendChild(button("지금 한 번 해 보기", card.is_once ? "" : "secondary", function () { acceptPlan("once"); }));
  if (!card.is_once) buttons.appendChild(button(card.is_edit ? "이대로 허락하고 바꾸기" : "이대로 허락하고 예약", "", function () { acceptPlan("schedule"); }));
  buttons.appendChild(button("고치기", "secondary", function () {
    fillPlanForm({ ...planDraft.values, is_now: card.is_once });
    $("plan-form").hidden = false;
    closePlanDraft();
  }));
  buttons.appendChild(button("그만두기", "secondary", function () { closePlanDraft(); planEditId = ""; $("plan-form").hidden = true; }));
  box.replaceChildren(make("h3", "", "이대로 할까요?"), list);
  if (card.note !== "") box.appendChild(make("p", "find-note", card.note));
  if (card.warning !== "") box.appendChild(make("p", "find-note", card.warning));
  box.append(make("p", "muted", "허락하면 여기 적힌 것만 묻지 않고 합니다. 내용이 바뀌면 멈추고 다시 묻습니다."), buttons);
  box.hidden = false;
  box.scrollIntoView({ block: "nearest" });
}

async function acceptPlan(mode) {
  if (planDraft === null) return;
  const done = await sendPlan("POST", "/" + encodeURIComponent(planDraft.draft) + "/accept", { sha: planDraft.sha, mode: mode });
  if (done === null) return;
  const isOnce = planDraft.card.is_once;
  if (mode === "schedule" || isOnce) {                   // 해 보기만 했으면 카드를 두어 그대로 예약할 수 있게
    closePlanDraft();
    planEditId = "";
    $("plan-form").hidden = true;
    $("plan-words").value = "";
  }
}


//----------------------------------------------------------------------
// 만드는 중
//----------------------------------------------------------------------
function drawPlanMaking(data) {
  const box = $("plan-making");
  if (data.making === null) {
    if (planWork !== null) planWork.stop();
    planWork = null;
    box.hidden = true;
    box.replaceChildren();
    if (wasMaking !== "" && data.last_made === wasMaking) {
      const item = data.items.find(function (one) { return one.id === wasMaking; });
      wasMaking = "";
      if (item !== undefined && item.results.length > 0) {
        const last = item.results[0];
        say($("plan-done"), item.name + " — " + last.text);
        if (last.has_report && !views.schedule.hidden) openPlanResult(item, last);
      }
    }
    return;
  }
  const making = data.making;
  if (planWork === null) {
    say($("plan-done"), "");
    box.replaceChildren();
    box.hidden = false;
    planWork = startWork(box, making.text, { startedAt: Date.now() - making.sec * 1000, hasTotal: true });
    box.appendChild(button("멈추기", "secondary", function () { sendPlan("POST", "/" + encodeURIComponent(planState.making.id) + "/stop", {}); }));
  }
  planWork.change(making.text);
  wasMaking = making.id;
}


//----------------------------------------------------------------------
// 예약 목록
//----------------------------------------------------------------------
function drawPlanList(data) {
  const text = JSON.stringify([data.items, data.making === null, data.practice !== null]);
  if (text === drawnPlans) return;
  drawnPlans = text;
  const box = $("plan-list");
  box.replaceChildren();
  const groups = [["예약", data.items.filter(function (item) { return !item.is_once; })], ["한 번 만든 것", data.items.filter(function (item) { return item.is_once; })]];
  for (const [title, items] of groups) {
    if (items.length === 0) continue;
    box.appendChild(make("h2", "", title + " (" + items.length + ")"));
    for (const item of items) box.appendChild(makePlanRow(item, data));
  }
  if (data.items.length === 0) box.appendChild(make("p", "muted", "아직 예약이 없습니다"));
}

function makePlanRow(item, data) {
  const path = "/" + encodeURIComponent(item.id);
  const box = make("article", "care-card");
  const head = make("div", "care-card-head");
  head.appendChild(make("b", "", item.name));
  if (!item.is_research) head.appendChild(make("span", "care-tag", "질문 예약"));
  if (item.needs_consent) head.appendChild(make("span", "care-due is-late", "다시 허락해야 합니다"));
  else if (!item.is_on) head.appendChild(make("span", "care-due", "꺼짐"));
  box.appendChild(head);
  box.appendChild(make("div", "muted", [item.every, item.about, item.next === "" ? "" : "다음 " + item.next].filter(Boolean).join(" · ")));
  if (item.paused !== "") box.appendChild(make("div", "find-note", item.paused));
  const last = item.results[0];
  if (last !== undefined) box.appendChild(make("div", "muted", "지난 결과: " + last.text));

  const buttons = make("div", "file-row");
  const older = make("div", "plan-older");
  older.hidden = true;
  const add = function (label, act, isOff) {
    const one = button(label, "secondary", act);
    one.disabled = Boolean(isOff);
    buttons.appendChild(one);
    return one;
  };
  if (last !== undefined && last.has_report) add("결과 보기", function () { openPlanResult(item, last); });
  if (item.results.length > 1) {
    const more = add("지난 결과 " + item.results.length + "번", function () {
      older.hidden = !older.hidden;
      more.setAttribute("aria-expanded", String(!older.hidden));
    });
    more.setAttribute("aria-expanded", "false");
    for (const result of item.results) {
      const line = make("div", "file-row");
      line.appendChild(make("span", "", result.text));
      if (result.has_report) line.appendChild(button("보기", "secondary", function () { openPlanResult(item, result); }));
      older.appendChild(line);
    }
  }
  if (!item.is_once && !item.needs_consent) add("지금 만들기", function () { sendPlan("POST", path + "/run", {}); }, data.making !== null);
  if (item.is_research && !item.is_once) {
    add(item.needs_consent ? "내용 확인" : "고치기", function () { editPlan(item); });
    if (!item.needs_consent) add(item.is_on ? "끄기" : "켜기", function () { sendPlan("PUT", path, { on: !item.is_on }); });
  }
  const sure = make("div", "file-row");                  // 지우기는 한 번 더 물음
  sure.hidden = true;
  sure.append(make("span", "", "이 예약을 지울까요? 만든 파일은 남습니다"), button("지우기", "", function () { sendPlan("DELETE", path); }), button("취소", "secondary", function () { sure.hidden = true; }));
  add("지우기…", function () { sure.hidden = !sure.hidden; });
  if (data.practice !== null && item.is_research && !item.is_once) {
    add("연습: 다음 시각으로", function () { sendPlan("POST", "/practice/time", { id: item.id }); }, data.making !== null);
    add("연습: 내용 몰래 바꾸기", async function () {
      if (await sendPlan("POST", "/practice/tamper", { id: item.id }) !== null) say($("plan-done"), "찾는 말을 몰래 바꿨습니다. [연습: 다음 시각으로]를 누르면 만들지 않고 멈춰야 합니다");
    });
  }
  box.append(buttons, older, sure);
  const count = item.choices.marks.length + item.choices.sites.length;
  if (count > 0) box.appendChild(makePlanChoices(item, count));
  return box;
}


//----------------------------------------------------------------------
// 글마다 하는 일 (US5)
//----------------------------------------------------------------------
// 다음에 고를 때 쓰는 것 => 무엇을 반영하는지 보이고, 하나씩 또는 모두 지움
function makePlanChoices(item, count) {
  const path = "/" + encodeURIComponent(item.id);
  const box = make("details", "plan-choices");
  box.open = openChoices.has(item.id);
  box.addEventListener("toggle", function () { if (box.open) openChoices.add(item.id); else openChoices.delete(item.id); });
  box.appendChild(make("summary", "", "다음에 고를 때 쓰는 것 " + count + "개"));
  const add = function (text, act) {
    const line = make("div", "file-row");
    const drop = button("지우기", "secondary", act);
    drop.setAttribute("aria-label", text + " 지우기");
    line.append(make("span", "", text), drop);
    box.appendChild(line);
  };
  for (const row of item.choices.marks) {
    add((row.mark === "like" ? "좋아요" : "관심 없음") + " · " + row.topic + " · " + row.title, function () { changeArticle(item, "mark", { url: row.url, mark: "" }); });
  }
  for (const row of item.choices.sites) {
    add("뺀 사이트 · " + row.label, function () { dropPlanChoices(path, { site: row.site }); });
  }
  const sure = make("div", "file-row");
  sure.appendChild(button("모두 지우기", "secondary", async function (event) {
    if (await askFirst(event.currentTarget, "누른 것을 모두 지울까요?", "지우기")) dropPlanChoices(path, {});
  }));
  box.appendChild(sure);
  return box;
}

async function dropPlanChoices(path, body) {
  if (await sendPlan("DELETE", path + "/choices", body) !== null) refreshPlanArticles();
}

// -in : act = 'mark' | 'block' -out: 되었는지
async function changeArticle(item, act, body) {
  const isDone = await sendPlan("POST", "/" + encodeURIComponent(item.id) + "/articles/" + act, body) !== null;
  if (isDone) await refreshPlanArticles();
  return isDone;
}

// 열어 둔 보고서의 글 목록을 지금 것으로 (보고서와 음성은 그대로 둠 => 듣던 것이 끊기지 않게)
async function refreshPlanArticles() {
  const shown = shownResult;
  const list = $("plan-view").querySelector(".plan-articles");
  if (shown === null || list === null) return;
  const response = await api("GET", "/api/schedules/" + encodeURIComponent(shown.item.id) + "/results/" + shown.result.number);
  if (response.status !== 200 || shown !== shownResult || !list.isConnected) return;
  const fresh = makePlanArticles(shown.item, response.data.articles);
  fresh.open = list.open;
  list.replaceWith(fresh);
}

function makePlanArticles(item, articles) {
  const box = make("details", "plan-articles");
  box.appendChild(make("summary", "", "이 보고서의 글 " + articles.length + "개 — 더 물어보기" + (item.is_once ? "" : " · 좋아요 · 관심 없음 · 사이트 빼기")));
  for (const article of articles) {
    const line = make("div", "plan-article");
    const title = make("div", "");
    title.append(make("b", "", article.title), make("span", "muted", " " + article.topic + " · " + article.site));
    const buttons = make("div", "file-row");
    const add = function (label, act, pressed) {
      const one = button(label, "secondary", act);
      one.setAttribute("aria-label", label + ": " + article.title);
      if (pressed !== undefined) one.setAttribute("aria-pressed", String(pressed));
      buttons.appendChild(one);
      return one;
    };
    const ask = add("더 물어보기", async function () {
      if (!await canFill(ask, $("plan-error"))) return;
      ask.disabled = true;                               // 글을 다시 읽는 동안
      const work = startWork(line, "글을 다시 읽는 중");
      await fillFrom("/api/schedules/" + encodeURIComponent(item.id) + "/articles/ask", { url: article.url }, $("plan-error"));
      work.stop();
      ask.disabled = false;
    });
    if (!item.is_once) {                                 // 한 번 만든 것에는 '다음' 이 없음
      for (const [mark, label] of [["like", "좋아요"], ["dislike", "관심 없음"]]) {
        add(label, function () { changeArticle(item, "mark", { url: article.url, mark: article.mark === mark ? "" : mark }); }, article.mark === mark);
      }
      const block = add("이 사이트 빼기", async function () {
        if (await askFirst(block, "다음부터 " + article.site + " 의 글을 싣지 않을까요?", "빼기") && await changeArticle(item, "block", { url: article.url })) {
          say($("plan-done"), article.site + " 을(를) 뺐습니다. 예약 목록의 [다음에 고를 때 쓰는 것]에서 되돌릴 수 있습니다");
        }
      });
    }
    line.append(title, buttons);
    box.appendChild(line);
  }
  return box;
}

async function editPlan(item) {
  planEditId = item.id;
  const response = await api("GET", "/api/schedules/" + encodeURIComponent(item.id) + "/order");
  if (response.status !== 200) { say($("plan-error"), response.data.error || "읽지 못했습니다", true); return; }
  closePlanDraft();
  fillPlanForm(response.data);
  $("plan-form").hidden = false;
  $("plan-form").scrollIntoView({ block: "start" });
}


//----------------------------------------------------------------------
// 결과 보기 => 틀 안에서는 프로그램이 돌지 않고, 링크는 새 창으로 열림
//----------------------------------------------------------------------
async function openPlanResult(item, result) {
  const box = $("plan-view");
  const response = await api("GET", "/api/schedules/" + encodeURIComponent(item.id) + "/results/" + result.number);
  box.hidden = false;
  box.replaceChildren();
  shownResult = { item: item, result: result };
  if (response.status !== 200) { box.appendChild(make("p", "find-note bad", response.data.error || "열지 못했습니다")); return; }
  const found = response.data;
  const head = make("div", "care-card-head");
  head.append(make("b", "", found.name), button("닫기", "secondary", function () { box.hidden = true; box.replaceChildren(); shownResult = null; }));
  box.append(head, make("div", "muted", found.folder));
  if (found.text !== undefined) {
    const page = make("div", "doc-page");
    renderAnswerText(page, found.text);
    box.appendChild(page);
  } else {
    if (found.audio_name !== "") showPlanAudio(box, "/report/" + found.ticket + "/" + encodeURIComponent(found.audio_name), found.audio_name);
    if (found.articles.length > 0) box.appendChild(makePlanArticles(item, found.articles));
    const frame = make("iframe", "plan-frame");
    frame.setAttribute("sandbox", "allow-popups allow-popups-to-escape-sandbox");
    frame.title = "보고서 " + found.name;
    frame.src = "/report/" + found.ticket + "/" + encodeURIComponent(found.name);
    box.appendChild(frame);
  }
  box.scrollIntoView({ block: "start" });
}

// 보고서의 음성 => 잠근 틀 안에서는 나오지 않아 틀 위에. 받아서 붙임 (화면의 보안 규칙이 blob 만 허락)
async function showPlanAudio(box, address, name) {
  const place = make("div", "made-audio-frame");
  box.appendChild(place);
  if (planSound !== "") URL.revokeObjectURL(planSound);
  planSound = "";
  const response = await fetch(address).catch(function () { return { status: 0 }; });
  if (response.status !== 200) { place.appendChild(make("span", "muted", "음성을 열 수 없습니다")); return; }
  planSound = URL.createObjectURL(await response.blob());
  const player = make("audio");
  player.controls = true;
  player.setAttribute("aria-label", "보고서 음성: " + name);
  player.src = planSound;
  place.appendChild(player);
}

// 챙김 카드의 [보고서 열기] -in : id = 예약 번호
async function openReportCard(id) {
  showTab("schedule");
  await loadPlans();
  const item = planState === null ? undefined : planState.items.find(function (one) { return one.id === id; });
  const last = item === undefined ? undefined : item.results.find(function (one) { return one.has_report; });
  if (last === undefined) say($("plan-error"), "이 보고서의 예약을 찾지 못했습니다. 지웠을 수 있습니다", true);
  else openPlanResult(item, last);
}


//----------------------------------------------------------------------
// 채팅에서 조사 보고 레시피를 부름 => 묻고 [예약] 탭의 확인 카드로 (app.js 가 부름)
//----------------------------------------------------------------------
function suggestPlan(recipeName, question) {
  const turn = currentTurn;
  turn.summary.textContent = "묻기";
  const card = make("div", "answer");
  card.appendChild(make("p", "", "'" + recipeName + "' 레시피는 [예약] 탭에서 언제 · 무엇을 · 어디서 찾을지 확인한 뒤 만듭니다."));
  const line = make("div", "suggest-buttons");
  line.appendChild(button("예약 탭에서 확인하기", "", function () {
    showTab("schedule");
    $("plan-recipe").value = recipeName;
    planEditId = "";
    $("plan-words").value = question;
    if (question !== "") askPlan({ text: question }, "적은 말을 읽는 중");
    else $("plan-words").focus();
  }));
  line.appendChild(button("그냥 질문으로 보내기", "secondary", function () {
    if (isBusy || question === "") return;
    line.remove();
    const draft = questionBox.value;
    questionBox.value = question;
    chosenRecipe = "";
    sendQuestion(true);
    questionBox.value = draft;
  }));
  card.appendChild(line);
  turn.body.appendChild(card);
  finishTurn();
  scrollDown();
}


//----------------------------------------------------------------------
// 검색 서비스의 열쇠 · 연습
//----------------------------------------------------------------------
$("plan-key-form").addEventListener("submit", async function (event) {
  event.preventDefault();
  const key = $("plan-key").value.trim();
  $("plan-key").value = "";                              // 화면에 남기지 않음
  if (key !== "" && await sendPlan("POST", "/search-key", { key: key }) !== null) say($("plan-done"), "열쇠를 이 컴퓨터의 비밀 보관함에 넣었습니다");
});
$("plan-key-drop").addEventListener("click", function () { sendPlan("DELETE", "/search-key"); });

function drawPlanPractice(data) {
  $("plan-practice").hidden = data.practice === null;
  if (data.practice === null) return;
  $("plan-clock").textContent = "연습 시계 " + data.practice.now;
  $("plan-real").checked = data.practice.is_real_web;
}
$("plan-real").addEventListener("change", function () { sendPlan("POST", "/practice/web", { on: $("plan-real").checked }); });

for (const day of PLAN_DAYS) {
  const option = make("option", "", day + "요일");
  option.value = day;
  $("plan-weekday").appendChild(option);
}
showPlanWhen();
loadPlans();
