//----------------------------------------------------------------------
// 승인 카드의 [개인정보 가리고 승인] (DA-048)
// - 설치 : 없음 (빌드 없이 그대로 씀). app.js 보다 먼저 불러옴. make · api · sendDecision · closeApproval 은 app.js 의 것
// - 흐름 : [개인정보 가리고 승인] → 서버가 가린 글과 앞뒤 등급을 만들어 줌 → 읽어 보고 [가린 글로 승인]
// - 가린 글은 서버가 만들고 보관한다. 화면은 번호만 돌려보내므로 본 것과 저장되는 것이 다를 수 없음
//----------------------------------------------------------------------
"use strict";

//----------------------------------------------------------------------
// 카드에 찾은 개인정보 줄과 단추 더하기
// -in : card = 승인 카드, buttons = 단추 줄, data = 승인 요청 {id, tool, args, mask: {types: [{type, label, count}], text: '전화번호 2'}}
//----------------------------------------------------------------------
function addMaskOffer(card, buttons, data) {
  // [bong][2027-01-02] 종류마다 찾은 값을 그대로 보임 (FR-011) => 무엇이 잡혔는지 보고 가릴지 정함
  const found = make("div", "mask-found");
  found.appendChild(make("div", "", "찾은 개인정보"));
  const list = make("dl", "mask-values");
  for (const row of data.mask.types) {
    list.appendChild(make("dt", "", row.label + " " + row.count));
    list.appendChild(make("dd", "", valuesText(row.values)));
  }
  found.appendChild(list);
  card.appendChild(found);
  const button = make("button", "mask-button", "개인정보 가리고 승인");
  button.type = "button";
  button.title = "가린 글을 먼저 보여 줍니다";
  button.addEventListener("click", function () { openMaskPanel(card, data); });
  buttons.appendChild(button);
}

// [bong][2027-01-02] -in : values = [{value: '홍길동', count: 2}, {value: '김철', count: 1}] -out: '홍길동 (2곳), 김철'
function valuesText(values) {
  return values.map(function (row) { return row.count > 1 ? row.value + " (" + row.count + "곳)" : row.value; }).join(", ");
}

//----------------------------------------------------------------------
// 가린 글을 보는 칸 열기 => 두 글이 헷갈리지 않게 원래 미리보기와 단추는 숨김
//----------------------------------------------------------------------
function openMaskPanel(card, data) {
  const panel = make("div", "mask-panel");
  card.classList.add("masking");
  card.appendChild(panel);

  // 1) 가릴 종류
  const types = make("div", "mask-types");
  types.setAttribute("role", "group");
  types.setAttribute("aria-label", "가릴 종류");
  for (const row of data.mask.types) {
    const label = make("label");
    const box = make("input");
    box.type = "checkbox";
    box.checked = true;
    box.value = row.type;
    box.addEventListener("change", function () { loadMasked(card, panel, data); });
    label.appendChild(box);
    label.appendChild(make("span", "", row.label + " " + row.count + " — " + valuesText(row.values)));
    types.appendChild(label);
  }
  panel.appendChild(make("div", "approval-arg-name", "가릴 종류 — 남겨야 하는 것은 체크를 끄세요"));
  panel.appendChild(types);

  // 2) 가린 글과 등급이 들어갈 자리
  const body = make("div", "mask-body");
  body.setAttribute("aria-live", "polite");
  panel.appendChild(body);

  // 3) 단추
  const row = make("div", "approval-buttons");
  const confirm = make("button", "mask-button mask-confirm", "가린 글로 승인");
  const back = make("button", "plain", "돌아가기");
  confirm.type = "button";
  back.type = "button";
  confirm.addEventListener("click", function () { sendDecision(data.id, "approve_masked", card, panel.dataset.maskId); });
  back.addEventListener("click", function () {
    panel.remove();
    card.classList.remove("masking");
  });
  row.appendChild(confirm);
  row.appendChild(back);
  row.appendChild(make("span", "approval-result", ""));      // 승인하지 못했을 때의 글
  panel.appendChild(row);
  loadMasked(card, panel, data);
}

//----------------------------------------------------------------------
// 고른 종류로 가린 글을 받아 보이기 => 체크를 빨리 바꾸면 마지막에 고른 것의 답만 보임
//----------------------------------------------------------------------
async function loadMasked(card, panel, data) {
  const number = Number(panel.dataset.number || 0) + 1;
  panel.dataset.number = number;
  const body = panel.querySelector(".mask-body");
  const confirm = panel.querySelector(".mask-confirm");
  confirm.disabled = true;
  showWaiting(body, "개인정보를 가리고 등급을 다시 확인하는 중");
  const types = Array.from(panel.querySelectorAll(".mask-types input:checked")).map(function (box) { return box.value; });

  let response = null;
  let masked = {};
  try {
    response = await api("POST", "/api/approvals/" + encodeURIComponent(data.id) + "/mask", { types: types });
    masked = response.data;
  } catch (error) {
    response = null;
  }
  const isLatest = Number(panel.dataset.number) === number && !card.classList.contains("closed");
  if (!isLatest) return;
  if (response !== null && response.status === 410) {
    closeApproval({ id: data.id, decision: "reject", text: "이미 끝난 승인 요청입니다" });
    return;
  }
  if (response === null || response.status !== 200) {
    body.replaceChildren(make("div", "mask-error", masked.error || "가린 글을 만들지 못했습니다. 돌아가서 다시 눌러 주세요."));
    return;
  }
  panel.dataset.maskId = masked.id;
  showMasked(body, masked, data);
  confirm.disabled = false;
}

// 앞뒤 등급 → 설명 → 파일 이름(바뀌었으면) → 가린 글
function showMasked(body, masked, data) {
  const change = make("div", "mask-change");
  const names = { unknown: "확인 못 함", skipped: "검사 안 함" };
  change.appendChild(make("span", "", "등급"));
  change.appendChild(make("span", "grade-badge grade-" + masked.before, names[masked.before] || masked.before));
  change.appendChild(make("span", "", "→"));
  change.appendChild(make("span", "grade-badge grade-" + masked.after, names[masked.after] || masked.after));
  change.appendChild(make("span", "", masked.text));
  const parts = [change, make("div", "mask-note", masked.grade_line), make("div", "mask-note", "가린 것: " + masked.counts + ". 문장 속 이름 · 주소 · 생년월일은 놓칠 수 있으니 끝까지 읽어 주세요.")];

  const fileName = String(masked.args.file_name || "");
  if (fileName !== String(data.args.file_name || "")) parts.push(make("div", "mask-found", "파일 이름: " + fileName));
  // [bong][2027-01-02] 문서가 아닌 글(음성 대본)은 글자 그대로 => 예전에는 빈 문서(0자)로 보였음
  const text = String(masked.args[masked.review_arg] || "");
  const isDocument = DOCUMENT_TOOLS.includes(data.tool);
  const preview = isDocument ? makeDocumentPreview(text, fileName, data.id) : make("div", "mask-text");
  if (!isDocument) {
    preview.appendChild(make("div", "approval-arg-name", "가린 글 (" + text.length + "자) — 끝까지 읽고 눌러 주세요"));
    preview.appendChild(make("pre", "", text));
  }
  for (const page of preview.querySelectorAll(".doc-page, pre")) markMasked(page, masked.marks);
  parts.push(preview);
  body.replaceChildren(...parts);
}

//----------------------------------------------------------------------
// 가린 자리를 눈에 띄게 -in : page = 미리보기, marks = ['010-○○○○-5678', '홍○○']
//----------------------------------------------------------------------
function markMasked(page, marks) {
  if (marks.length === 0) return;
  const sorted = marks.slice().sort(function (one, two) { return two.length - one.length; });      // 긴 것부터 => '홍○' 이 '홍○○' 을 쪼개지 않게
  const words = sorted.map(function (mark) { return mark.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); });
  const pattern = new RegExp("(" + words.join("|") + ")");
  const walker = document.createTreeWalker(page, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) {
    if (pattern.test(walker.currentNode.data)) nodes.push(walker.currentNode);
  }
  for (const node of nodes) {
    const pieces = document.createDocumentFragment();
    node.data.split(pattern).forEach(function (piece, index) {      // 홀수 번째가 찾은 것
      if (piece !== "") pieces.appendChild(index % 2 === 1 ? make("mark", "doc-masked", piece) : document.createTextNode(piece));
    });
    node.replaceWith(pieces);
  }
}

// 승인 · 거절로 카드가 닫힐 때 => 가린 글로 승인했으면 그 글을 남기고, 아니면 원래 모양으로
function closeMaskPanel(card, decision) {
  const panel = card.querySelector(".mask-panel");
  if (panel === null) return;
  card.classList.remove("masking");
  if (decision !== "approve_masked") {
    panel.remove();
    return;
  }
  panel.querySelector(".approval-buttons").remove();
  // [bong][2027-01-02] 저장하지 않은 원래 글과 찾은 값은 지움 => 까닭 줄에도 원래 파일 이름이 들어 있음. 무엇을 가렸는지는 '가린 것' 줄에 남음
  const types = panel.querySelector(".mask-types");
  types.previousElementSibling.remove();                  // 제목 줄 "가릴 종류 — …"
  types.remove();
  const originals = ":scope > .doc-preview, :scope > .original-text, :scope > .mask-found, :scope > .approval-reason";
  for (const original of card.querySelectorAll(originals)) original.remove();
}
