//----------------------------------------------------------------------
// deepagent 웹 화면 — 채팅에서 레시피와 템플릿을 말로 찾아 쓰기 (DA-044 US8 · US11 · US14 ~ US16)
// - 고르는 칸은 없음 : '… 초안 작성해줘. 노보엠시스 템플릿으로' 처럼 적으면 서버가 레시피와 템플릿을 찾음
// - 하나로 정해지면 묻지 않고 씀. 여럿이거나 못 찾으면 카드로 고르게 함
// - 직접 올린 템플릿([+] → [템플릿으로])과 추천에서 고른 템플릿은 입력창 위에 이름표로 보임
// - app.js 보다 먼저 읽힘 (app.js 가 시작하면서 showRunTemplate 을 부름)
// - app.js 의 make · api · TOKEN · scrollDown, find.js 의 button · endingIn 을 함께 씀. 글은 textContent 로만 넣음
//----------------------------------------------------------------------
"use strict";

const RUN_TEMPLATE = "/api/recipe-template";
const NO_TEMPLATE = { key: "", name: "" };

const templateRow = document.getElementById("run-template-row");
const templateChip = document.getElementById("run-template-chip");
const templateName = document.getElementById("run-template-name");
const templateHint = document.getElementById("run-template-hint");
const toSourceButton = document.getElementById("run-template-to-source");     // [bong][2027-01-01] DA-010 US6
let uploadedTemplate = null;            // 올렸거나 추천에서 고른 것 {state, name, template, file, id} — file = 붙인 파일, id = 추천에서 고른 것. state 'reading' | 'ready'. [bong][2027-01-01] 붙인 자료(attach.js)와 따로 둠 (DA-010 FR-029)


// 이름표와 알릴 말이 있을 때만 줄을 보임
function showTemplateRow() {
  templateChip.hidden = uploadedTemplate === null;
  templateName.textContent = uploadedTemplate === null ? "" : uploadedTemplate.name;
  templateName.title = templateName.textContent;
  toSourceButton.hidden = uploadedTemplate === null || uploadedTemplate.file === undefined;        // 추천에서 고른 것은 자료가 아님 (DA-010 US6)
  templateRow.hidden = uploadedTemplate === null && templateHint.textContent === "";
}

function tellTemplate(text, isBad) {
  templateHint.textContent = text;
  templateHint.title = text;
  templateHint.classList.toggle("wrong", Boolean(isBad));
  showTemplateRow();
}

// 고른 템플릿을 무엇으로 쓰는지 한 줄
function howText(template) {
  if (template.design !== null) {                          // [bong][2026-12-31] 파워포인트 양식 (DA-009 US9)
    return template.design.text + (template.kept_lines.length > 0 ? " · 그대로 남는 글: " + template.kept_lines.join(" / ") : "");
  }
  const how = template.keeps_form ? "글꼴 · 표는 그대로 두고 내용만 새로 씁니다" : "항목 구성만 씁니다";
  const kept = template.kept_lines.length > 0 ? " · 그대로 남는 글: " + template.kept_lines.join(" / ") : "";
  return how + kept;
}

// 레시피를 골라 왔거나 보낸 뒤에 줄 맞추기 (문서를 만들지 않는 레시피면 올린 템플릿을 뺌)
function showRunTemplate(recipe) {
  if (recipe !== undefined && !recipe.can_template) uploadedTemplate = null;
  if (uploadedTemplate !== null) return;
  showDesignBody(null);
  tellTemplate("");
}

document.getElementById("run-template-drop").addEventListener("click", function () {
  forgetUploadedTemplate();
  api("POST", RUN_TEMPLATE + "/drop", {});
});

// [bong][2027-01-01] 다른 파일을 템플릿으로 바꾸다 실패하면 먼저 정한 것을 되살림 (DA-010 US6) => 서버는 템플릿을 하나만 들고 있어 다시 읽힘
// -in : before = 앞의 uploadedTemplate (없었으면 null)
async function restoreTemplate(before) {
  if (before === null || uploadedTemplate !== null) return;
  if (before.file !== undefined) {
    const isRead = await uploadRunTemplate(before.file);
    if (!isRead && uploadedTemplate === null) attachFile(before.file, true);          // [bong][2027-01-01] 되살리지 못하면 자료로 남김
  } else {
    const template = await chooseTemplate(before.id);
    if (template === null) return;
    uploadedTemplate = { state: "ready", name: template.name, template: template, id: before.id };
    useUploadedTemplate(template);
  }
}

//----------------------------------------------------------------------
// [bong][2027-01-01] 템플릿으로 쓸 수 없는 까닭을 팝업으로 (DA-010 FR-037) => [닫기] 나 Esc 를 누를 때까지 그대로 있음
// - <dialog> 를 씀 : Esc 로 닫기 · 뒤쪽 누르지 못하게 하기를 브라우저가 해 줌
// -in : fileName = '품목보고서.pdf', why = '템플릿은 pptx · hwpx · docx 파일만 쓸 수 있습니다'
//----------------------------------------------------------------------
const refusalPopup = document.getElementById("template-refusal");
const refusalList = document.getElementById("template-refusal-list");

function showTemplateRefusal(fileName, why) {
  if (!refusalPopup.open) refusalList.replaceChildren();   // 열려 있으면 앞의 까닭 아래에 더함
  refusalList.appendChild(make("p", "refusal-file", fileName));
  refusalList.appendChild(make("p", "", why));
  if (!refusalPopup.open) refusalPopup.showModal();
}

document.getElementById("template-refusal-close").addEventListener("click", function () { refusalPopup.close(); });
refusalPopup.addEventListener("close", function () { questionBox.focus(); });

// [bong][2027-01-01] 템플릿으로 정한 파일을 다시 자료로 (DA-010 US6)
toSourceButton.addEventListener("click", function () {
  const file = uploadedTemplate.file;
  forgetUploadedTemplate();
  api("POST", RUN_TEMPLATE + "/drop", {});
  attachFile(file, true);                                  // 양식 폴더의 파일이어도 자료로 둠 (FR-038)
  questionBox.focus();
});

//----------------------------------------------------------------------
// [bong][2027-01-01] 템플릿 파일 올리기 (DA-010 FR-029) => 붙인 자료는 건드리지 않음
// -out: true = 읽음, false = 읽지 못했거나(까닭은 팝업) 그사이 다른 것을 고름
//----------------------------------------------------------------------
async function uploadRunTemplate(file) {
  const target = { state: "reading", name: file.name.normalize("NFC"), template: null, file: file };
  uploadedTemplate = target;
  tellTemplate("");
  showWaiting(templateHint, "템플릿을 읽는 중");
  const response = await sendFile(RUN_TEMPLATE + "/upload", file);
  if (uploadedTemplate !== target) return false;
  if (response.status !== 200) {
    forgetUploadedTemplate();
    showTemplateRefusal(target.name, response.data.error || "파일을 읽지 못했습니다");              // [bong][2027-01-01] 줄에 적지 않고 팝업으로 (DA-010 FR-037)
    return false;
  }
  target.state = "ready";
  target.template = response.data.template;
  useUploadedTemplate(target.template);
  return true;
}

//----------------------------------------------------------------------
// [bong][2026-12-31] 파워포인트 양식의 본문 장 고르기 (DA-009 US9) => 고를 수 있는 장이 둘 이상일 때만 보임
//----------------------------------------------------------------------
const designBody = document.getElementById("design-body");
const designLabel = document.getElementById("design-body-label");

function showDesignBody(template) {
  const isShown = template !== null && template.design !== null && template.design.bodies.length > 1;
  designBody.hidden = designLabel.hidden = !isShown;
  if (!isShown) return;
  designBody.replaceChildren.apply(designBody, template.design.bodies.map(function (number) {
    const option = make("option", "", number + "번");
    option.value = String(number);
    return option;
  }));
  designBody.value = String(template.design.body);
}

designBody.addEventListener("change", async function () {
  if (uploadedTemplate === null || uploadedTemplate.state !== "ready") return;
  const target = uploadedTemplate;
  target.state = "reading";                                // 바꾸는 동안 옛 번호표로 보내지 않게
  const response = await api("POST", RUN_TEMPLATE + "/body", { body: Number(designBody.value) });
  if (uploadedTemplate !== target) return;
  target.state = "ready";
  if (response.status !== 200) {
    tellTemplate(response.data.error || "본문 장을 바꾸지 못했습니다", true);
    return;
  }
  target.template = response.data.template;
  useUploadedTemplate(target.template);
});

// [bong][2026-12-31] 올린 파일을 이번 템플릿으로 보이기 · 되돌리기
function useUploadedTemplate(template) {
  showDesignBody(template);
  showFormLook({ key: template.key }, template.name);      // [bong][2027-01-01] US13
  tellTemplate(howText(template));
}
function forgetUploadedTemplate() {
  uploadedTemplate = null;
  showDesignBody(null);
  closeFormLook();                                         // [bong][2027-01-01] US13
  tellTemplate("");
}

//----------------------------------------------------------------------
// 보내기 앞 : 이번에 쓸 템플릿 정하기
// -in : recipe = 고른 레시피 {name, has_form, …}, question = 적은 말 (맞는 문서를 찾는 데 씀)
// -out: {key, name} (key 가 '' 이면 템플릿 없이) | null = 그만둠
//----------------------------------------------------------------------
async function pickRunTemplate(recipe, question) {
  if (!recipe.can_template) return NO_TEMPLATE;
  // [bong][2027-01-01] '이 양식에 …' 라고 적었으면 붙인 파일을 템플릿으로 (FR-029) => 템플릿을 따로 정했으면 붙인 파일은 자료
  // 파일이 여럿이면 적은 말과 파일 이름으로 가리고, 모르겠으면 물음 (DA-010 US6)
  if (attachedFiles.length > 0 && uploadedTemplate === null) {
    const found = pickAttachedForm(question);
    const file = found.isUnclear ? await askAttachedForm(found.files) : found.file;
    if (file === undefined) return null;                   // 취소
    if (file !== null && !await moveToTemplate(file)) return null;
  }
  if (uploadedTemplate === null) return findTemplate(recipe, question);
  if (uploadedTemplate.state !== "ready") {
    tellTemplate("템플릿을 읽고 있습니다. 잠시 뒤 다시 보내 주세요", true);
    return null;
  }
  return uploadedTemplate.template;
}

//----------------------------------------------------------------------
// [bong][2026-12-31] 레시피를 고르지 않은 질문이 등록된 레시피와 비슷하면 쓸지 묻기 (US11)
// -out: {recipe, picked} — recipe 가 undefined 면 보통 질문으로, picked 가 null 이면 그만둠
//----------------------------------------------------------------------
const declinedRecipes = new Set();      // '그냥 질문으로' 를 누른 읽기 레시피 => 같은 대화에서 다시 묻지 않음

// [bong][2027-01-01] 보내기 전에 찾는 동안 대화 칸 아래에 보임 (DA-010 FR-027)
async function askWithWork(text, path, body) {
  const work = startWork(document.getElementById("log"), text);
  scrollDown();
  try {
    return await api("POST", path, body);
  } finally {
    work.stop();
  }
}

// 맞는 레시피가 하나일 때 묻지 않고 해도 되는지 => 새 파일을 저장하는 일은 저장 앞에서 승인을 받으므로 됨
// 화면 · 프로그램을 움직이는 레시피와, 그냥 답해도 되는 읽기 레시피는 예전처럼 물음 (US15)
function canStartAtOnce(recipe) {
  if (recipe.is_research) return true;                   // [bong][2027-01-02] 어차피 확인 카드가 먼저 나옴 (DA-051)
  return recipe.writes.length > 0 && !recipe.is_web_form && !recipe.is_app_recipe;
}

async function routeQuestion(question) {
  const asPlain = { recipe: undefined, picked: NO_TEMPLATE };
  const stopped = { recipe: undefined, picked: null };
  // 템플릿을 올려 두었으면 문서를 만들려는 것 => '경조사 규정 정리' 처럼만 적어도 문서 레시피를 찾음 (US15)
  const hasTemplate = uploadedTemplate !== null;
  const response = await askWithWork("맞는 레시피가 있는지 보는 중", RUN_TEMPLATE + "/route", { text: question + (hasTemplate ? "\n이 템플릿으로 작성해줘" : "") });
  if (response.status !== 200) return asPlain;
  if (response.data.templates.length > 0 && !hasTemplate) {          // '템플릿 추천해줘' (US16)
    await askTemplate(response.data.templates, "어울리는 템플릿입니다. 고르면 다음에 만드는 문서에 씁니다", "", keepTemplate);
    return stopped;
  }
  // 화면을 연 뒤 폴더에 더한 레시피면 목록을 다시 받음 => 새로 고치지 않아도 찾게 (US12)
  const isNew = response.data.recipes.some(function (name) { return !recipes.some(function (item) { return item.name === name; }); });
  if (isNew) await loadRecipes();
  const rows = [];
  let broken = null;
  response.data.recipes.forEach(function (name) {
    const recipe = recipes.find(function (item) { return item.name === name; });
    if (recipe === undefined || declinedRecipes.has(name) || (hasTemplate && !recipe.can_template)) return;
    const cannotAttach = attachedFiles.length > 0 && (recipe.is_web_form || recipe.is_app_recipe);
    if (recipe.error !== "") broken = recipe;
    else if (!cannotAttach) rows.push(recipe);
  });
  if (rows.length === 0 && broken !== null) {              // 이름을 부른 레시피를 쓸 수 없음
    tellTemplate("'" + broken.name + "' 레시피를 쓸 수 없음 — " + broken.error, true);
    return stopped;
  }
  if (rows.length === 0) {
    if (!hasTemplate) return asPlain;
    tellTemplate("이 템플릿으로 무엇을 만들지 적어 주세요 (예: 경조사 규정 발표자료 만들어줘)", true);
    return stopped;
  }
  // 이름을 부른 레시피, 저장만 하는 레시피 하나, 문서를 만드는 레시피들(서로 비슷해 가장 잘 맞는 것으로)은 묻지 않음
  const isCalled = rows.length === 1 && question.replace(/\s/g, "").includes(rows[0].name.replace(/\s/g, "") + "레시피");
  const isClear = rows.length === 1 ? canStartAtOnce(rows[0]) : rows.every(function (row) { return row.can_template && canStartAtOnce(row); });
  if (isCalled || isClear) {
    const picked = await pickRunTemplate(rows[0], question);
    return picked !== null && picked.isPlain ? asPlain : { recipe: rows[0], picked: picked };
  }
  const answer = await askRecipe(rows);
  if (answer === null) return stopped;
  if (answer === "") {
    rows.forEach(function (row) { if (row.writes.length === 0 && !row.is_web_form && !row.is_app_recipe) declinedRecipes.add(row.name); });
    return asPlain;
  }
  return { recipe: answer, picked: await pickRunTemplate(answer, question) };
}

// [bong][2027-01-01] 붙인 파일 가운데 어느 것이 템플릿인지 묻기 (DA-010 US6) -out: 고른 파일 | null (템플릿 없이) | undefined (취소)
function askAttachedForm(files) {
  const card = make("div", "template-ask");
  card.appendChild(make("p", "", "붙인 파일 가운데 어느 것을 템플릿으로 쓸까요? 나머지는 문서에 적을 내용으로 씁니다"));
  return new Promise(function (resolve) {
    function finish(answer) {
      card.remove();
      resolve(answer);
    }
    const choices = make("div", "template-line");
    files.forEach(function (one) { choices.appendChild(button(one.name, "secondary", function () { finish(one); })); });
    const others = make("div", "template-line");
    others.appendChild(button("모두 내용으로", "secondary", function () { finish(null); }));
    others.appendChild(button("취소", "secondary", function () { finish(undefined); }));
    card.appendChild(choices);
    card.appendChild(others);
    document.getElementById("log").appendChild(card);
    scrollDown();
  });
}

// 어느 레시피로 할지 묻기 -out: 고른 레시피 | '' (그냥 질문으로) | null (취소)
function askRecipe(rows) {
  const card = make("div", "template-ask");
  card.appendChild(make("p", "", rows.length === 1 ? "비슷한 레시피가 있습니다. 이 레시피로 할까요?" : "비슷한 레시피가 있습니다. 어느 것으로 할까요?"));
  return new Promise(function (resolve) {
    function finish(answer) {
      card.remove();
      resolve(answer);
    }
    rows.forEach(function (row) {
      const line = make("div", "template-line recipe-choice");
      line.appendChild(button(row.name, "", function () { finish(row); }));
      line.appendChild(make("span", "muted", row.description));
      card.appendChild(line);
    });
    const line = make("div", "template-line");
    line.appendChild(button("그냥 질문으로 보내기", "secondary", function () { finish(""); }));
    line.appendChild(button("취소", "secondary", function () { finish(null); }));
    card.appendChild(line);
    document.getElementById("log").appendChild(card);
    scrollDown();
  });
}

//----------------------------------------------------------------------
// 적은 말에 맞는 템플릿 찾기 (자기 양식이 있는 레시피에는 묻지 않음)
// - [bong][2027-01-01] 이름을 불렀고 하나로 정해지면 묻지 않고 씀 (US14)
// -out: 쓸 템플릿 {key, name} | null = 그만둠
//----------------------------------------------------------------------
async function findTemplate(recipe, question) {
  if (recipe.has_form) return NO_TEMPLATE;
  const response = await askWithWork("맞는 템플릿을 찾는 중", RUN_TEMPLATE + "/suggest", { recipe: recipe.name, text: question });
  const found = response.data;
  if (response.status !== 200 || found.templates.length === 0) return NO_TEMPLATE;
  if (found.is_sure) {
    const template = await chooseTemplate(found.templates[0].id);
    if (template !== null) {
      tellTemplate("");
      showFormLook({ key: template.key }, template.name);
      return template;
    }
  }
  let title = found.templates[0].is_design ? "파워포인트 양식이 있습니다. 이 디자인으로 만들까요?" : "비슷한 양식을 찾았습니다. 이 양식대로 작성할까요?";
  if (found.is_missing) title = "'" + found.said + "' 템플릿을 찾지 못했습니다. 이 가운데 고르거나 템플릿 없이 만들 수 있습니다";
  else if (found.said !== "") title = "'" + found.said + "'에 맞는 템플릿이 여럿입니다. 어느 것으로 할까요?";
  return askTemplate(found.templates, title, recipe.name, null);
}

async function chooseTemplate(id) {
  const work = startWork(document.getElementById("log"), "템플릿을 읽는 중");           // [bong][2027-01-01] DA-010 FR-027
  scrollDown();
  const response = await api("POST", RUN_TEMPLATE + "/choose", { id: id });
  work.stop();
  if (response.status !== 200) {
    tellTemplate(response.data.error || "템플릿을 읽지 못했습니다", true);
    return null;
  }
  return response.data.template;
}

// 추천에서 고른 것을 다음 문서에 쓰려고 이름표로 둠 (US16)
function keepTemplate(template, id) {
  uploadedTemplate = { state: "ready", name: template.name, template: template, id: id };
  useUploadedTemplate(template);
  questionBox.value = "";
  questionBox.focus();
}

// 찾은 것의 구성을 보여 주고 쓸지 묻기 => 누를 때까지 기다림
// [bong][2026-12-31] 고르면 구성을 먼저 보이고, [이 양식으로 작성] 을 눌러야 씀 (US10)
// [bong][2027-01-01] -in : title = 맨 위의 말, autoName = 저절로 고른 레시피 이름, keep = 추천에서 고를 때 부를 함수 (만들 때는 null, US16)
function askTemplate(rows, title, autoName, keep) {
  const card = make("div", "template-ask");
  card.appendChild(make("p", "", title));
  if (autoName !== "") card.appendChild(make("p", "muted", "문서를 써 달라는 말로 보여 '" + autoName + "' 레시피를 따릅니다"));
  const choices = make("div", "template-line");
  const about = make("p", "");                             // [bong][2027-01-01] 목록(index.md)에 적힌 설명 (US16)
  const preview = make("div", "template-preview");
  const items = make("p", "muted");
  const actions = make("div", "template-line");
  [choices, about, preview, items, actions].forEach(function (box) { card.appendChild(box); });
  document.getElementById("log").appendChild(card);
  let picked = null;

  async function show(row) {
    picked = row;
    about.textContent = row.about || "";
    showFormLook({ id: row.id }, row.name);                // [bong][2027-01-01] 오른쪽 칸에 양식의 생김새 (US13)
    Array.from(choices.children).forEach(function (box, index) { box.setAttribute("aria-pressed", String(rows[index] === row)); });
    showWaiting(preview, "구성을 읽는 중");                // [bong][2027-01-01] DA-010 FR-027
    items.textContent = "";
    const response = await api("POST", RUN_TEMPLATE + "/preview", { id: row.id });
    if (picked !== row) return;                            // 그사이 다른 것을 누름
    preview.replaceChildren();
    if (response.status !== 200) preview.textContent = response.data.error || "구성을 읽지 못했습니다";
    else if (response.data.text === "") preview.textContent = "등록해 둔 템플릿입니다";
    else renderAnswerText(preview, response.data.text);
    const names = response.status === 200 ? response.data.items : [];
    items.textContent = names.length > 0 ? "채울 칸: " + names.join(" · ")
      : row.is_design ? "양식의 배경 · 글꼴 · 색을 쓰고 내용은 새로 씁니다" : row.keeps_form ? "서식은 그대로 두고 옛 내용은 지운 뒤 새로 씁니다" : "항목 구성만 씁니다";
    scrollDown();
  }

  return new Promise(function (resolve) {
    function finish(answer) {
      card.remove();
      if (answer === null || answer.key === "") closeFormLook();          // [bong][2027-01-01] 쓰지 않기로 했으면 미리보기도 닫음
      resolve(answer);
    }
    rows.forEach(function (row) {
      choices.appendChild(button(row.name + " (" + row.place + (row.keeps_form ? "" : ", 항목만") + ")", "secondary", function () { show(row); }));
    });
    actions.appendChild(button(keep === null ? "이 양식으로 작성" : "이 템플릿 쓰기", "", async function () {
      const template = await chooseTemplate(picked.id);
      if (template === null && keep !== null) return;      // 읽지 못했으면 다른 것을 고르게 카드를 둠
      finish(template);
      if (keep !== null) keep(template, picked.id);
    }));
    if (keep === null) actions.appendChild(button("쓰지 않고 자동으로", "secondary", function () { finish(NO_TEMPLATE); }));
    if (autoName !== "") actions.appendChild(button("그냥 질문으로 보내기", "secondary", function () { finish({ key: "", name: "", isPlain: true }); }));
    actions.appendChild(button(keep === null ? "취소" : "닫기", "secondary", function () { finish(null); }));
    show(rows[0]);
  });
}
