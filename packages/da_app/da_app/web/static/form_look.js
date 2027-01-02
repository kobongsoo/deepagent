//----------------------------------------------------------------------
// deepagent 웹 화면 — 양식의 생김새를 오른쪽 칸에 보이기 (DA-044 US13)
// - 서버(da_tool_document/form_look.py)가 적어 준 '그릴 거리'를 종이 모양으로 그림
// - 서버가 준 것이라도 아래에 적힌 태그 · 스타일만 씀. 글은 textContent 로만 넣음 => 양식에 든 글이 화면 코드로 읽히지 않게 (FR-007)
// - 1pt 를 1px 로 그린 뒤 칸 너비에 맞춰 통째로 줄임 => 창 크기가 바뀌면 배율만 다시 정함
// - run_template.js 보다 먼저 읽힘. app.js 의 make · api · evidenceBody, progress.js 의 showWaiting 을 함께 씀
//
// 호출 예시
// showFormLook({ id: "file:0f3a…" }, "견적서.docx");
//----------------------------------------------------------------------
"use strict";

const LOOK_TAGS = new Set(["div", "span", "table", "col", "tr", "td", "img", "path"]);
const LOOK_STYLES = new Set(["position", "left", "top", "right", "bottom", "width", "height", "minWidth", "minHeight", "maxWidth", "zIndex", "display", "flexDirection", "justifyContent", "alignItems",
  "boxSizing", "overflow", "transform", "clipPath", "writingMode", "whiteSpace", "margin", "marginTop", "marginBottom", "marginLeft", "marginRight", "padding", "paddingLeft", "paddingRight",
  "border", "borderTop", "borderRight", "borderBottom", "borderLeft", "borderRadius", "backgroundColor", "backgroundImage", "color", "fontSize", "fontFamily", "fontWeight", "fontStyle",
  "textDecoration", "textAlign", "textIndent", "verticalAlign", "letterSpacing", "lineHeight", "wordBreak"]);
const LOOK_PICTURE = /^data:image\/(png|jpeg);base64,/;
const LOOK_STEPS = /^[MLCAZ0-9 \-]+$/;                   // 'path' 마디가 쓸 수 있는 글자
const LOOK_VIEW = /^0 0 [0-9]+ [0-9]+$/;
const LOOK_COLOR = /^(none|#[0-9a-f]{3,8}|rgba?\([0-9., %]+\))$/i;
const SVG_SPACE = "http:" + "//www.w3.org/2000/svg";       // 부르는 주소가 아니라 SVG 의 정해진 이름
const LOOK_NOTE = "생김새를 대략 보는 화면입니다. 글꼴과 줄 · 쪽 나눔은 실제 프로그램과 조금 다를 수 있습니다.";

const lookWide = document.getElementById("look-wide");
const lookLayout = document.querySelector(".layout");
let lookTurn = 0;                       // 늦게 온 답이 새로 고른 양식을 덮지 않게
let isLooking = false;                  // 오른쪽 칸이 지금 양식 미리보기인지

// 허락한 스타일만 => 바깥 주소(url)가 든 값은 버림
function setLookStyle(element, style) {
  Object.keys(style || {}).forEach(function (name) {
    const value = String(style[name]);
    if (LOOK_STYLES.has(name) && !/url\(|image-set|@import/i.test(value)) element.style[name] = value;
  });
}

// 선으로 그린 모양(아이콘) => 그리는 글자 · 색이 정해진 모양일 때만
function drawLookPath(row) {
  if (!LOOK_STEPS.test(row.d || "") || !LOOK_VIEW.test(row.view || "")) return null;
  const frame = document.createElementNS(SVG_SPACE, "svg");
  setLookStyle(frame, row.style);
  frame.setAttribute("viewBox", row.view);
  frame.setAttribute("preserveAspectRatio", "none");
  const line = document.createElementNS(SVG_SPACE, "path");
  line.setAttribute("d", row.d);
  line.setAttribute("fill", LOOK_COLOR.test(row.fill || "") ? row.fill : "none");
  line.setAttribute("stroke", LOOK_COLOR.test(row.stroke || "") ? row.stroke : "none");
  line.setAttribute("stroke-width", String(parseFloat(row.thick) || 0));
  line.setAttribute("stroke-linecap", "round");
  line.setAttribute("stroke-linejoin", "round");
  line.setAttribute("vector-effect", "non-scaling-stroke");          // 모양을 줄여도 선 굵기는 적힌 그대로
  frame.appendChild(line);
  return frame;
}

// 그릴 거리 하나 → 화면 요소 (모르는 태그면 null)
function drawLookNode(row) {
  if (!LOOK_TAGS.has(row.tag)) return null;
  if (row.tag === "path") return drawLookPath(row);
  const element = document.createElement(row.tag);
  setLookStyle(element, row.style);
  if (row.tag === "img") {
    element.alt = "";
    if (LOOK_PICTURE.test(row.src || "")) element.src = row.src;
    return element;
  }
  if (row.tag === "td") {
    if (row.colSpan > 1) element.colSpan = row.colSpan;
    if (row.rowSpan > 1) element.rowSpan = row.rowSpan;
  }
  if (row.text) element.textContent = row.text;
  (row.nodes || []).forEach(function (one) {
    const child = drawLookNode(one);
    if (child !== null) element.appendChild(child);
  });
  return element;
}

// 한 쪽
function drawLookSheet(page) {
  const box = make("div", "paper-sheet");
  box.appendChild(make("div", "paper-label" + (page.label.includes("씀") ? " used" : ""), page.label));
  const frame = make("div", "paper-frame");
  const paper = make("div", "paper-page");
  paper.style.width = page.width + "px";
  paper.style[page.is_fixed ? "height" : "minHeight"] = page.height + "px";
  setLookStyle(paper, page.style);
  page.nodes.forEach(function (row) {
    const child = drawLookNode(row);
    if (child !== null) paper.appendChild(child);
  });
  frame.appendChild(paper);
  box.appendChild(frame);
  return box;
}

// 칸 너비에 맞추기
function fitLook() {
  evidenceBody.querySelectorAll(".paper-frame").forEach(function (frame) {
    const paper = frame.firstElementChild;
    const scale = frame.clientWidth / paper.offsetWidth;
    if (!(scale > 0)) return;                              // 다른 탭이라 안 보이는 동안
    paper.style.transform = "scale(" + scale + ")";
    frame.style.height = Math.ceil(paper.offsetHeight * scale) + "px";
  });
}
new ResizeObserver(function () { if (isLooking) requestAnimationFrame(fitLook); }).observe(document.getElementById("evidence-body"));

//----------------------------------------------------------------------
// 양식의 생김새 보이기
// -in : target = {id: 'file:…'} (목록 · 찾은 것) 또는 {key: 't_…'} (올린 것), name = 기다리는 동안 보일 이름
//----------------------------------------------------------------------
async function showFormLook(target, name) {
  const turn = startLook("양식 미리보기", name + " 을(를) 그리는 중");
  const response = await api("POST", RUN_TEMPLATE + "/look", target).catch(function () { return { status: 0, data: {} }; });
  if (turn !== lookTurn || !isLooking) return;             // 그사이 다른 양식을 고르거나 닫음
  evidenceBody.replaceChildren();
  if (response.status !== 200) {
    evidenceBody.appendChild(make("p", "ev-note", response.data.error || "양식을 읽지 못했습니다"));
    return;
  }
  const look = response.data;
  evidenceBody.appendChild(make("div", "ev-title", look.name));
  if (look.note !== "") evidenceBody.appendChild(make("div", "ev-note", look.note));
  if (look.pages.length > 0) evidenceBody.appendChild(make("div", "ev-place", LOOK_NOTE + (look.is_cut ? " 길어서 앞부분만 보입니다." : "")));
  showLookPages(look.pages);
  if (look.text !== "") {
    const text = make("div", "ev-text");
    renderAnswerText(text, look.text);
    evidenceBody.appendChild(text);
  }
  fitLook();
}

// 오른쪽 칸을 미리보기로 바꿈 -out: 차례 번호 (늦게 온 답을 가려냄) — 저장한 문서(doc_preview.js)도 씀
function startLook(title, waiting) {
  stopPlayer();
  for (const other of document.querySelectorAll(".cite.active")) other.classList.remove("active");
  isLooking = true;
  lookWide.hidden = true;
  document.getElementById("evidence-title").textContent = title;
  showWaiting(evidenceBody, waiting);
  evidenceClose.hidden = false;
  lookTurn += 1;
  return lookTurn;
}

// 쪽들을 차례로 그림 (모두 붙인 뒤 fitLook)
function showLookPages(pages) {
  pages.forEach(function (page) { evidenceBody.appendChild(drawLookSheet(page)); });
  lookWide.hidden = pages.length === 0;
  evidenceBody.scrollTop = 0;
}

function setLookWide(isWide) {
  lookLayout.classList.toggle("look-wide", isWide);
  lookWide.setAttribute("aria-pressed", String(isWide));
  lookWide.textContent = isWide ? "작게 보기" : "크게 보기";
}
lookWide.addEventListener("click", function () { setLookWide(!lookLayout.classList.contains("look-wide")); });

// 오른쪽 칸을 다른 것(근거 · 저장한 문서)에 내줌 => 제목과 너비를 되돌림
function leaveFormLook() {
  lookTurn += 1;
  if (!isLooking) return;
  isLooking = false;
  setLookWide(false);
  lookWide.hidden = true;
  document.getElementById("evidence-title").textContent = "근거";
}

// 양식을 쓰지 않기로 했을 때 (근거를 보고 있었으면 그대로 둠)
function closeFormLook() {
  if (isLooking) closeEvidence();
}
