//----------------------------------------------------------------------
// deepagent 웹 화면 — 저장할 글을 문서 모양으로 보이기 (DA-010 FR-025)
// - 승인 카드에서 '##' · '|' 같은 기호 대신 제목 · 목록 · 표로 보임
// - 줄을 나누는 규칙은 저장할 때 쓰는 da_tool_document/md_blocks.py 와 같아야 함
//   => 다르면 승인할 때 본 모양과 저장된 파일이 달라짐. 한쪽을 고치면 다른 쪽도 고칠 것
// - 문서로 바뀌지 않는 표시(`코드`, > 인용, [링크])는 파일에도 글자 그대로 들어가므로 여기서도 그대로 보임
// - app.js 보다 먼저 읽힘. app.js 의 make · api · splitTableRow 등을 함께 씀. 글은 textContent 로만 넣음 (FR-007)
//
// 호출 예시
// card.appendChild(makeDocumentPreview("# 안내\n- 첫째", "안내.docx", "a_…"));
//----------------------------------------------------------------------
"use strict";

const DOCUMENT_TOOLS = ["create_document", "mpower_save"];      // content 가 문서 글인 도구. 그 밖의 도구(명령 등)는 원문 그대로 보임
const MAX_DOC_LIST_LEVEL = 3;                                   // 목록은 3단계까지 (md_blocks.py 의 MAX_LIST_LEVEL)

const DOC_HEADING = /^(#{1,6})\s+(\S.*)$/;                      // '## 제목'
const DOC_LIST_ITEM = /^(\s*)([-*+]|[1-9]\d{0,2}\.)\s+(\S.*)$/; // '- 항목', '1. 항목'
const DOC_TABLE_RULE = /^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$/; // '|---|:--:|'
// [bong][2027-01-01] '[확인 필요]' · '[담당자 확인 필요]' · '(확인 필요)' — check_marks.py 의 CHECK_TEXT 와 같은 규칙 (DA-046)
const DOC_CHECK = /([\[［〔【][^\[\]［］〔〕【】\n]{0,40}확인\s?필요[^\[\]［］〔〕【】\n]{0,40}[\]］〕】]|\(확인\s?필요\))/;
const DOC_BOLD = /\*\*(\S|\S.*?\S)\*\*/g;                       // '**굵게**'
const DOC_CHART = /^\s*(?:[-*+]\s+)?\[\s*차트\s*[:：]\s*([^\]]*?)\s*\]\s*(.*?)\s*$/;    // '[차트: 막대] 매출' (파워포인트만)
const DOC_PICTURE = /^\s*!\[([^\]]*)\]\(\s*<?(.*?)>?\s*\)\s*$/;                         // '![로고](로고.png)' (파워포인트만)

//----------------------------------------------------------------------
// 표가 시작되는 줄인지 => 지금 줄에 '|' 가 있고, 다음 줄이 칸 수가 같은 '|---|---|' 일 때
//----------------------------------------------------------------------
function isDocTableStart(lines, index) {
  if (!lines[index].includes("|") || index + 1 >= lines.length) return false;
  const rule = lines[index + 1].trim();
  if (!rule.includes("|") || !DOC_TABLE_RULE.test(rule)) return false;
  return splitTableRow(lines[index]).length === splitTableRow(rule).length;
}

//----------------------------------------------------------------------
// 글 → 블록 목록 (md_blocks.py 의 parse_markdown 과 같은 순서)
// -in : text = '# 안내\n- 첫째'
// -out: [{type: 'heading', level, text} | {type: 'paragraph', lines} | {type: 'item', level, marker, lines} | {type: 'table', rows}]
//       lines = [{text, isCode}]
//----------------------------------------------------------------------
function parseDocument(text) {
  const lines = text.split("\n");
  const blocks = [];
  let openBlock = null;                   // 다음 줄을 이어 붙일 블록
  let indents = [];                       // 열려 있는 목록 단계의 들여쓰기 칸 수
  let inCode = false;                     // ``` 사이인지

  // 제목 · 표처럼 다음 줄이 이어질 수 없는 것
  function addClosed(block) {
    blocks.push(block);
    openBlock = null;
    indents = [];
  }

  // 보통 글 한 줄 => 목록 뒤에는 들여 쓴 줄만 그 항목에 이어짐
  function addLine(line, isCode) {
    const isIndented = line.startsWith(" ") || line.startsWith("\t");
    const canContinue = openBlock !== null && (isIndented || openBlock.type !== "item");
    if (!canContinue) {
      openBlock = { type: "paragraph", lines: [] };
      blocks.push(openBlock);
      indents = [];
    }
    const isItemText = openBlock.type === "item" && !isCode;
    openBlock.lines.push({ text: isItemText ? line.trim() : line, isCode: isCode });
  }

  // 목록 항목이 몇 단계인지 (0 = 맨 바깥)
  function listLevel(indent) {
    while (indents.length > 0 && indent < indents[indents.length - 1]) indents.pop();
    if (indents.length === 0 || indent > indents[indents.length - 1]) indents.push(indent);
    return Math.min(indents.length, MAX_DOC_LIST_LEVEL) - 1;
  }

  let index = 0;
  while (index < lines.length) {
    const line = lines[index].trimEnd();
    index += 1;

    // 1) 코드 묶음은 ``` 까지 그대로
    const isFence = line.trimStart().startsWith("```");
    if (isFence || inCode) {
      addLine(line, true);
      if (isFence) inCode = !inCode;
      continue;
    }
    // 2) 빈 줄 => 문단이 끝남
    if (line === "") {
      openBlock = null;
      continue;
    }
    // 3) 표
    if (isDocTableStart(lines, index - 1)) {
      const rows = [splitTableRow(line)];
      index += 1;                         // '|---|' 줄은 건너뜀
      while (index < lines.length && lines[index].includes("|")) {
        rows.push(splitTableRow(lines[index]));
        index += 1;
      }
      addClosed({ type: "table", rows: rows });
      continue;
    }
    // 4) 제목
    const heading = DOC_HEADING.exec(line);
    if (heading !== null) {
      addClosed({ type: "heading", level: heading[1].length, text: heading[2] });
      continue;
    }
    // 5) 목록 · 보통 글
    const item = DOC_LIST_ITEM.exec(line);
    if (item === null) {
      addLine(line, false);
      continue;
    }
    let indent = 0;
    for (const letter of item[1]) indent += letter === "\t" ? 4 - (indent % 4) : 1;      // 탭은 4칸 자리까지
    openBlock = { type: "item", level: listLevel(indent), marker: item[2], lines: [{ text: item[3], isCode: false }] };
    blocks.push(openBlock);
  }
  return blocks;
}

// [bong][2027-01-01] '[확인 필요]' 를 <mark> 로 => 저장한 문서에서도 같은 자리에 색이 들어감 (DA-046)
function appendDocChecks(container, text) {
  // 괄호로 묶어 나누면 홀수 번째가 찾은 표시
  text.split(DOC_CHECK).forEach(function (piece, index) {
    if (piece === "") return;
    container.appendChild(index % 2 === 1 ? make("mark", "doc-check", piece) : document.createTextNode(piece));
  });
}

// 한 줄 안의 **굵게** → <strong>, 나머지는 글자 그대로
function appendDocText(container, text) {
  let last = 0;
  for (const match of text.matchAll(DOC_BOLD)) {
    appendDocChecks(container, text.slice(last, match.index));
    const strong = make("strong");
    appendDocChecks(strong, match[1]);
    container.appendChild(strong);
    last = match.index + match[0].length;
  }
  appendDocChecks(container, text.slice(last));
}

// 문단 · 목록 항목의 줄들. 파워포인트면 차트 · 그림 줄을 알아보게 바꿔 보임
function appendDocLines(container, lines, isSlides) {
  lines.forEach(function (line, index) {
    if (index > 0) container.appendChild(document.createTextNode("\n"));
    const chart = isSlides && !line.isCode ? DOC_CHART.exec(line.text) : null;
    const picture = isSlides && !line.isCode ? DOC_PICTURE.exec(line.text) : null;
    if (chart !== null) {
      container.appendChild(make("span", "doc-extra", "차트(" + chart[1] + ") " + chart[2].replaceAll("**", "") + " — 아래 표의 숫자로 그립니다"));
    } else if (picture !== null) {
      container.appendChild(make("span", "doc-extra", "그림 " + picture[2].trim() + (picture[1].trim() ? " — " + picture[1].trim() : "")));
    } else if (line.isCode) {
      container.appendChild(make("code", "", line.text));
    } else {
      appendDocText(container, line.text);
    }
  });
}

// 표 => 줄마다 칸 수가 다르면 가장 긴 줄에 맞춤 (저장할 때와 같음)
function makeDocTable(rows) {
  const box = make("div", "table-box");
  const table = make("table", "doc-table");
  const columnCount = Math.max(...rows.map(function (row) { return row.length; }));
  rows.forEach(function (row, rowIndex) {
    const rowBox = make("tr");
    for (let column = 0; column < columnCount; column += 1) {
      const cell = make(rowIndex === 0 ? "th" : "td");
      appendDocText(cell, row[column] || "");
      rowBox.appendChild(cell);
    }
    table.appendChild(rowBox);
  });
  box.appendChild(table);
  return box;
}

function renderDocument(container, text, isSlides) {
  for (const block of parseDocument(text)) {
    if (block.type === "table") {
      container.appendChild(makeDocTable(block.rows));
    } else if (block.type === "heading") {
      const heading = make("div", "doc-heading doc-h" + block.level);
      heading.setAttribute("role", "heading");
      heading.setAttribute("aria-level", String(block.level));
      appendDocText(heading, block.text);
      container.appendChild(heading);
    } else if (block.type === "item") {
      const item = make("div", "doc-item doc-level" + block.level);
      item.appendChild(make("span", "doc-marker", block.marker.endsWith(".") ? block.marker : "•"));
      const itemText = make("span", "doc-item-text");
      appendDocLines(itemText, block.lines, isSlides);
      item.appendChild(itemText);
      container.appendChild(item);
    } else {
      const paragraph = make("div", "doc-paragraph");
      appendDocLines(paragraph, block.lines, isSlides);
      container.appendChild(paragraph);
    }
  }
}

//----------------------------------------------------------------------
// [bong][2027-01-01] 저장할 글 속 근거 번호 [f_…] → 누르면 오른쪽 칸에 원문 조각이 열리는 단추 (FR-039)
// - 다 그린 뒤 글자 마디에서 번호만 단추로 바꿈 (표 · 목록 · 굵은 글 어디에 있어도 됨)
// -in : page = 그려 둔 미리보기, approvalId = 'a_…'
//----------------------------------------------------------------------
function linkDocCites(page, approvalId) {
  const walker = document.createTreeWalker(page, NodeFilter.SHOW_TEXT);
  const textNodes = [];
  while (walker.nextNode()) {
    if (walker.currentNode.data.search(CITE_PATTERN) >= 0) textNodes.push(walker.currentNode);
  }
  for (const node of textNodes) {
    const parts = document.createDocumentFragment();
    appendCites(parts, node.data, function (docId, button) {
      showEvidence(docId, button, { approvalId: approvalId, near: textBeforeCite(button) });
    });
    node.replaceWith(parts);
  }
}

// 번호가 가리키는 문장 => 같은 칸(문단 · 항목 · 표의 줄)에서 앞 번호 다음부터 이 번호까지. 비었으면 칸 전체
function textBeforeCite(button) {
  const block = button.closest("tr, .doc-item, .doc-heading, .doc-paragraph") || button.parentElement;
  const range = document.createRange();
  range.selectNodeContents(block);
  const cites = Array.from(block.querySelectorAll(".cite"));
  const number = cites.indexOf(button);
  if (number > 0) range.setStartAfter(cites[number - 1]);
  range.setEndBefore(button);
  const before = range.toString().trim();
  return before.replace(/[^0-9A-Za-z가-힣]/g, "").length >= 4 ? before : block.textContent;
}

//----------------------------------------------------------------------
// 승인 카드에 넣을 미리보기 (제목 줄 + 문서 모양, 단추로 원문과 바꿔 봄)
// -in : text = 저장할 글, fileName = '안내.docx' (없으면 ''), approvalId = 'a_…' [bong][2027-01-01] FR-039
//----------------------------------------------------------------------
function makeDocumentPreview(text, fileName, approvalId) {
  const name = fileName.toLowerCase();
  const box = make("div", "doc-preview");
  const head = make("div", "doc-preview-head");
  head.appendChild(make("span", "approval-arg-name", "저장할 문서 (" + text.length + "자) — 끝까지 읽고 눌러 주세요"));
  const toggle = make("button", "doc-toggle", "원문 보기");
  toggle.type = "button";
  head.appendChild(toggle);
  box.appendChild(head);
  if (name.endsWith(".md") || name.endsWith(".txt")) {         // 이 두 형식은 글자를 그대로 저장함
    box.appendChild(make("div", "approval-arg-name", "이 형식은 파일에 #, | 같은 기호가 그대로 저장됩니다."));
  }

  const page = make("div", "doc-page");
  page.tabIndex = 0;                      // 키보드로도 끝까지 내려 볼 수 있게
  renderDocument(page, text, name.endsWith(".pptx"));
  linkDocCites(page, approvalId);
  const source = make("pre", "", text);
  source.hidden = true;
  box.appendChild(page);
  box.appendChild(source);
  toggle.addEventListener("click", function () {
    source.hidden = !source.hidden;
    page.hidden = !source.hidden;
    toggle.textContent = source.hidden ? "원문 보기" : "문서로 보기";
  });
  return box;
}


//======================================================================
// 저장한 문서 (DA-010 FR-026)
//======================================================================
// 답 아래에 문서 이름 + [열기] · [미리보기]
// -in : files = [{number: 1, name: '안내.docx', folder: '/…'}] (번호는 서버가 정함)
function showSavedFiles(container, files) {
  for (const file of files) {
    if (file.audio_sec) {                 // [bong][2027-01-02] 만든 음성 (DA-049 US4)
      showMadeAudio(container, file);
      continue;
    }
    if (file.is_picture) {                // [bong][2027-01-01] 만든 그림 (DA-045 US3)
      showMadePicture(container, file);
      continue;
    }
    const row = make("div", "saved-file");
    const name = make("span", "saved-file-name", file.name);
    name.title = file.folder + "/" + file.name;
    const openButton = make("button", "", "열기");
    const previewButton = make("button", "", "미리보기");
    const state = make("span", "saved-file-state");
    state.setAttribute("role", "status");
    openButton.type = "button";
    openButton.title = "이 컴퓨터의 워드 · 한글 같은 프로그램으로 엽니다";
    previewButton.type = "button";
    const address = "/api/sessions/" + encodeURIComponent(sessionId) + "/files/" + file.number;
    openButton.addEventListener("click", function () { openSavedFile(address, openButton, state); });
    previewButton.addEventListener("click", function () { previewSavedFile(address, state); });
    row.append(name, openButton, previewButton, state);
    container.appendChild(row);
  }
}

async function openSavedFile(address, button, state) {
  button.disabled = true;                 // 두 번 눌러 두 번 열리지 않게
  showWaiting(state, "여는 중");          // [bong][2027-01-01] DA-010 FR-027
  const response = await api("POST", address + "/open").catch(function () { return { status: 0, data: {} }; });
  button.disabled = false;
  state.textContent = response.status === 204 ? "열었습니다" : response.data.error || "문서를 열지 못했습니다";
}

// 오른쪽 칸에 문서 모양으로
async function previewSavedFile(address, state) {
  const turn = startLook("문서 미리보기", "문서를 여는 중");          // [bong][2027-01-01] DA-010 FR-027 · FR-028
  const response = await api("GET", address).catch(function () { return { status: 0, data: {} }; });
  if (turn !== lookTurn || !isLooking) return;          // 그사이 다른 것을 눌렀거나 닫음
  evidenceBody.replaceChildren();
  state.textContent = "";
  if (response.status !== 200) {
    evidenceBody.appendChild(make("p", "ev-note", response.data.error || "문서를 열지 못했습니다"));
    return;
  }
  const shown = response.data;
  evidenceBody.appendChild(make("div", "ev-title", shown.name));
  evidenceBody.appendChild(make("div", "ev-place", shown.folder));
  // [bong][2027-01-01] 파워포인트 · 워드 · 한글은 실제 파일의 생김새로 (DA-010 FR-028)
  if (shown.pages.length > 0) {
    evidenceBody.appendChild(make("div", "ev-place", LOOK_NOTE + (shown.is_cut ? " 길어서 앞부분만 보입니다." : "")));
    showLookPages(shown.pages);
    fitLook();
    return;
  }
  evidenceBody.appendChild(make("div", "ev-place", shown.note + (shown.is_cut ? " 길어서 앞부분만 보입니다." : "")));
  const page = make("div", "doc-page saved-page");
  renderDocument(page, shown.text, shown.name.toLowerCase().endsWith(".pptx"));
  evidenceBody.appendChild(page);
  evidenceBody.scrollTop = 0;
}
