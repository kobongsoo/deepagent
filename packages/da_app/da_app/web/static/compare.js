//----------------------------------------------------------------------
// deepagent 웹 화면 [비교] 탭 (DA-027) — 빌드 없는 JS
// - 쇼핑 목록 캡처를 붙여 넣으면 읽어서 견주고 후보 3개를 보임. 쇼핑 사이트에는 접속하지 않음
// - 상품 이름은 화면에서 읽은 글이므로 모두 textContent 로만 넣음 => HTML 로 해석하지 않음
// - app.js 의 make · api · TOKEN, find.js 의 $ · button · say · views 를 함께 씀
//----------------------------------------------------------------------
"use strict";

//----------------------------------------------------------------------
// 전역 값
//----------------------------------------------------------------------
const COMPARE_POLL_MS = 1000;           // 읽는 동안 상태를 묻는 사이
const pictureUrls = {};                 // 그림 번호 → 이 탭에서만 쓰는 미리보기 주소
let compareState = null;                // 서버가 마지막으로 알려 준 것
let compareTimer = null;
let isUploading = false;


//----------------------------------------------------------------------
// 작은 도우미들
//----------------------------------------------------------------------
function won(value) {
  return value === null ? "–" : value.toLocaleString("ko-KR") + "원";
}

function deliveryText(value) {
  if (value === null) return "안 보임";
  return value === 0 ? "무료" : won(value);
}

function findProduct(no) {
  return compareState.products.find(function (product) { return product.no === no; });
}


//----------------------------------------------------------------------
// 상태 받아 오기 => 읽는 중이면 끝날 때까지 되풀이
//----------------------------------------------------------------------
async function loadCompare() {
  clearTimeout(compareTimer);
  const response = await api("GET", "/api/compare");
  if (response.status !== 200) {
    if (compareState !== null) say($("compare-error"), response.data.error || "상태를 알 수 없습니다", true);
    return;
  }
  showCompare(response.data);
}

function showCompare(data) {
  compareState = data;
  $("compare-tab").hidden = !data.enabled;
  if (!data.enabled) return;
  say($("compare-off"), data.reason);
  $("compare-body").hidden = data.reason !== "";
  if (data.reason !== "") return;

  drawPictures(data);
  drawProgress(data);
  drawPicks(data);
  drawTable(data);
  clearTimeout(compareTimer);
  if (data.state === "reading") compareTimer = setTimeout(loadCompare, COMPARE_POLL_MS);
}

// 요청을 보내고 돌아온 상태를 보임. 안 되면 까닭을 보이고 false
async function sendCompare(method, path, body) {
  const response = await api(method, path, body);
  if (response.status >= 400) {
    say($("compare-error"), response.data.error || "하지 못했습니다", true);
    return false;
  }
  say($("compare-error"), "");
  if (response.status !== 204) showCompare(response.data);
  return true;
}


//----------------------------------------------------------------------
// 그림 넣기 (붙여 넣기 · 끌어다 놓기 · 고르기)
//----------------------------------------------------------------------
async function addPictures(files) {
  if (files.length === 0 || isUploading) return;
  isUploading = true;
  say($("compare-error"), "");
  const work = showWaiting($("compare-progress"), "그림을 넣는 중");               // [bong][2027-01-01] DA-010 FR-027
  let fileCount = 0;
  try {
    for (const file of files) {
      fileCount += 1;
      work.note(files.length + "장 가운데 " + fileCount + "번째");
      const response = await fetch("/api/compare/images", { method: "POST", headers: { "X-DA-Token": TOKEN }, body: file });
      let data = {};
      try { data = await response.json(); } catch (e) { data = {}; }
      if (response.status !== 200) {
        say($("compare-error"), data.error || "그림을 넣지 못했습니다", true);
        break;
      }
      pictureUrls[data.image] = URL.createObjectURL(file);
    }
  } catch (e) {
    say($("compare-error"), "그림을 넣지 못했습니다. 서버가 켜져 있는지 확인해 주세요", true);
  }
  isUploading = false;
  loadCompare();
}

function drawPictures(data) {
  // 지워진 그림의 미리보기는 바로 버림
  Object.keys(pictureUrls).forEach(function (id) {
    if (data.images.includes(id)) return;
    URL.revokeObjectURL(pictureUrls[id]);
    delete pictureUrls[id];
  });

  const isReading = data.state === "reading";
  const box = $("compare-pictures");
  box.replaceChildren();
  data.images.forEach(function (id, index) {
    const card = make("div", "shot");
    const frame = make("div", "look-frame");
    if (pictureUrls[id]) {
      const picture = make("img");
      picture.src = pictureUrls[id];
      picture.alt = (index + 1) + "번째 그림";
      frame.appendChild(picture);
    } else {
      frame.appendChild(make("span", "muted", "미리보기 없음"));
    }
    card.appendChild(frame);
    const line = make("div", "shot-line");
    line.appendChild(make("span", "", (index + 1) + "번째"));
    const remove = button("빼기", "secondary", function () { sendCompare("DELETE", "/api/compare/images/" + id); });
    remove.disabled = isReading;
    line.appendChild(remove);
    card.appendChild(line);
    box.appendChild(card);
  });

  $("compare-pick").disabled = isReading || data.images.length >= data.max_images;
  $("compare-start").disabled = isReading || data.images.length === 0;
  $("compare-stop").disabled = !isReading;
  $("compare-clear").disabled = isReading || (data.images.length === 0 && data.products.length === 0);
  $("compare-limit").textContent = data.images.length + " / " + data.max_images + "장";
}


//----------------------------------------------------------------------
// 진행 · 알림
//----------------------------------------------------------------------
function drawProgress(data) {
  let text = "";
  if (data.state === "reading") {
    // [bong][2027-01-01] DA-010 FR-027
    const startedAt = Date.now() - data.elapsed_sec * 1000;
    const work = showWaiting($("compare-progress"), "그림을 읽는 중", startedAt);
    work.note(data.read_images + "장 가운데 " + data.reading_image + "번째 · 상품 " + data.products.length + "개");
    say($("compare-message"), data.message);
    return;
  } else if (data.state === "done" || data.state === "stopped") {
    text = "그림 " + data.read_images + "장에서 상품 " + data.products.length + "개를 읽었습니다 (" + Math.round(data.elapsed_sec) + "초)";
  }
  say($("compare-progress"), text);
  say($("compare-message"), data.message, data.state === "error");
}


//----------------------------------------------------------------------
// 후보 3개
//----------------------------------------------------------------------
function drawPicks(data) {
  const box = $("compare-picks");
  box.replaceChildren();
  const hasRead = data.state === "done" || data.state === "stopped";
  if (!hasRead) return;

  // 1) 카드
  const grid = make("div", "pick-grid");
  data.picks.forEach(function (pick) {
    const product = findProduct(pick.no);
    const card = make("div", "pick");
    const head = make("div", "pick-head");
    head.appendChild(make("span", "pick-kind", pick.kind));
    if (product.ad) head.appendChild(make("span", "hit-kind", "광고"));
    card.appendChild(head);
    card.appendChild(make("div", "pick-name", product.name));
    card.appendChild(make("div", "pick-price", won(product.price)));
    let costText = "배송비 " + deliveryText(product.delivery);
    if (data.unit_text !== "") costText = data.unit_text + " " + won(product.cost) + " · " + costText;
    card.appendChild(make("div", "", costText));
    card.appendChild(make("div", "", "평점 " + product.rating + " · 리뷰 " + product.reviews.toLocaleString("ko-KR") + "개"));
    card.appendChild(make("div", "pick-reason", pick.reason));
    if (product.warning) card.appendChild(make("div", "pick-warn", product.warning));
    card.appendChild(make("div", "muted", product.image + "번째 그림의 " + product.order + "번째 상품"));
    grid.appendChild(card);
  });
  if (data.picks.length > 0) box.appendChild(grid);
  else if (data.products.length > 0) box.appendChild(make("p", "find-note", "견줄 수 있는 상품이 없습니다. 아래 표에서 뺀 까닭을 보고 값을 고쳐 주세요."));
  if (data.products.length === 0) return;

  // 2) 몇 개를 견줬고 왜 뺐는지
  const counts = {};
  data.products.forEach(function (product) {
    if (product.reason) counts[product.reason] = (counts[product.reason] || 0) + 1;
  });
  const reasons = Object.keys(counts).map(function (reason) { return reason + " " + counts[reason] + "개"; });
  let summary = "상품 " + data.products.length + "개 가운데 " + data.compared + "개를 견줬습니다.";
  if (reasons.length > 0) summary += " 뺀 것: " + reasons.join(" · ");
  box.appendChild(make("p", "compare-summary", summary));
  data.notes.forEach(function (note) { box.appendChild(make("p", "compare-summary", note)); });
  box.appendChild(make("p", "compare-summary", "캡처한 때의 값입니다. 사기 전에 쇼핑 화면에서 가격과 상품을 다시 확인하세요."));
}


//----------------------------------------------------------------------
// 표 => 칸을 누르면 고칠 수 있고, 고치면 바로 다시 견줌
//----------------------------------------------------------------------
function drawTable(data) {
  const box = $("compare-table");
  box.replaceChildren();
  if (data.products.length === 0) return;
  const canEdit = data.state !== "reading";

  const table = make("table", "compare-table");
  const headRow = make("tr");
  ["온 곳", "상품", "가격", "배송비", "용량", data.unit_text || "단위 가격", "평점", "리뷰", "상태", ""].forEach(function (title) {
    headRow.appendChild(make("th", "", title));
  });
  const head = make("thead");
  head.appendChild(headRow);
  table.appendChild(head);

  const body = make("tbody");
  data.products.forEach(function (product) { body.appendChild(productRow(product, data, canEdit)); });
  table.appendChild(body);
  box.appendChild(table);
  if (canEdit) box.appendChild(make("p", "muted", "잘못 읽은 값은 눌러서 고치세요. 고친 칸은 파란색으로 보입니다."));
}

function productRow(product, data, canEdit) {
  const pick = data.picks.find(function (item) { return item.no === product.no; });
  const row = make("tr", (product.reason ? "left-out" : "") + (pick ? " picked" : ""));
  row.appendChild(make("td", "place", product.image + "-" + product.order));

  const nameCell = make("td", "name");
  if (product.ad) nameCell.appendChild(make("span", "hit-kind", "광고"));
  nameCell.appendChild(make("span", "", product.name));
  row.appendChild(nameCell);

  row.appendChild(editCell(product, "price", won(product.price), product.price, canEdit));
  row.appendChild(editCell(product, "delivery", deliveryText(product.delivery), product.delivery, canEdit));
  row.appendChild(editCell(product, "size", product.size || "모름", product.size, canEdit));
  const hasCost = data.unit_text !== "" && product.cost !== null;
  row.appendChild(make("td", "number", hasCost ? won(product.cost) : "–"));
  row.appendChild(editCell(product, "rating", product.rating === null ? "–" : String(product.rating), product.rating, canEdit));
  row.appendChild(editCell(product, "reviews", product.reviews === null ? "–" : product.reviews.toLocaleString("ko-KR"), product.reviews, canEdit));

  const state = make("td", "state");
  if (product.reason) state.appendChild(make("div", "", product.reason));
  if (product.warning) state.appendChild(make("div", "pick-warn", product.warning));
  if (pick) state.appendChild(make("div", "pick-kind", pick.kind));
  row.appendChild(state);

  const buttons = make("td", "row-buttons");
  if (canEdit) {
    if (product.can_confirm) {
      buttons.appendChild(button("값이 맞음", "secondary", function () { editProduct(product.no, "confirmed", true); }));
    }
    buttons.appendChild(button(product.removed ? "되돌리기" : "빼기", "secondary", function () { editProduct(product.no, "removed", !product.removed); }));
  }
  row.appendChild(buttons);
  return row;
}

function editProduct(no, field, value) {
  return sendCompare("POST", "/api/compare/edit", { no: no, field: field, value: value });
}

// 누르면 입력 칸으로 바뀜. Enter 나 다른 곳 누르기 = 저장, Esc = 그대로
function editCell(product, field, text, value, canEdit) {
  const cell = make("td", "number" + (product.edited.includes(field) ? " edited" : ""));
  if (!canEdit) {
    cell.textContent = text;
    return cell;
  }
  const open = button(text, "cell", function () {
    const before = value === null ? "" : String(value);
    const input = make("input");
    input.type = "text";
    input.value = before;
    let isFinished = false;                               // Enter 로 저장하면 칸이 사라지며 blur 도 오므로 한 번만
    async function finish(shouldSave) {
      if (isFinished) return;
      isFinished = true;
      const isChanged = input.value.trim() !== before;
      const isSaved = shouldSave && isChanged && await editProduct(product.no, field, input.value.trim());
      if (!isSaved) cell.replaceChildren(open);
    }
    input.addEventListener("keydown", function (event) {
      if (event.isComposing) return;
      if (event.key === "Enter") { event.preventDefault(); finish(true); }
      if (event.key === "Escape") finish(false);
    });
    input.addEventListener("blur", function () { finish(true); });
    cell.replaceChildren(input);
    input.focus();
    input.select();
  });
  open.title = "눌러서 고치기";
  cell.appendChild(open);
  return cell;
}


//----------------------------------------------------------------------
// 단추 · 붙여 넣기 · 끌어다 놓기
//----------------------------------------------------------------------
$("compare-pick").addEventListener("click", function () { $("compare-input").click(); });
$("compare-input").addEventListener("change", function () {
  const files = Array.from($("compare-input").files);
  $("compare-input").value = "";                          // 같은 파일을 다시 골라도 change 가 오게
  addPictures(files);
});
$("compare-start").addEventListener("click", function () { sendCompare("POST", "/api/compare/start"); });
$("compare-stop").addEventListener("click", function () { $("compare-stop").disabled = true; sendCompare("POST", "/api/compare/stop"); });
$("compare-clear").addEventListener("click", function () { sendCompare("POST", "/api/compare/clear"); });

document.addEventListener("paste", function (event) {
  if (views.compare.hidden || event.clipboardData === null) return;
  const files = Array.from(event.clipboardData.files).filter(function (file) { return file.type.startsWith("image/"); });
  if (files.length === 0) return;                         // 글을 붙여 넣는 것은 입력 칸에 맡김
  event.preventDefault();
  addPictures(files);
});
views.compare.addEventListener("dragover", function (event) {
  event.preventDefault();
  views.compare.classList.add("dropping");
});
views.compare.addEventListener("dragleave", function (event) {
  if (event.target === views.compare) views.compare.classList.remove("dropping");
});
views.compare.addEventListener("drop", function (event) {
  event.preventDefault();
  views.compare.classList.remove("dropping");
  addPictures(Array.from(event.dataTransfer.files));
});

loadCompare();                                            // 켜져 있으면 탭을 보임
