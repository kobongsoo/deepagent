//----------------------------------------------------------------------
// deepagent 웹 화면 — 채팅에서 레시피를 쓸 때 템플릿 붙이기 (DA-044 US8)
// - 문서를 만드는 레시피를 고르면 [템플릿] 칸이 보임 : 지정 안 함 · 등록된 템플릿 · 파일 올리기
// - 지정하지 않고 보내면 맞는 템플릿 · 색인된 문서를 찾아 쓸지 먼저 물음 (허락해야 씀)
// - app.js 보다 먼저 읽힘 (app.js 가 시작하면서 showRunTemplate 을 부름)
// - app.js 의 make · api · TOKEN · scrollDown, find.js 의 button · endingIn 을 함께 씀. 글은 textContent 로만 넣음
//----------------------------------------------------------------------
"use strict";

const RUN_TEMPLATE = "/api/recipe-template";
const UPLOAD_CHOICE = "upload";
const NO_TEMPLATE = { key: "", name: "" };

const templateRow = document.getElementById("run-template-row");
const templateSelect = document.getElementById("run-template");
const templateInput = document.getElementById("run-template-input");
const templateHint = document.getElementById("run-template-hint");
let uploadedTemplate = null;            // 올려 둔 것 {key, name}
let templateTurn = 0;                   // 늦게 온 목록이 새 목록을 덮지 않게


function tellTemplate(text, isBad) {
  templateHint.textContent = text;
  templateHint.title = text;
  templateHint.classList.toggle("wrong", Boolean(isBad));
}

// 고른 템플릿을 무엇으로 쓰는지 한 줄
function howText(template) {
  if (template.design !== null) {                          // [bong][2026-12-31] 파워포인트 양식 (DA-009 US9)
    return template.name + " — " + template.design.text + (template.kept_lines.length > 0 ? " · 그대로 남는 글: " + template.kept_lines.join(" / ") : "");
  }
  const how = template.keeps_form ? "글꼴 · 표는 그대로 두고 내용만 새로 씁니다" : "항목 구성만 씁니다";
  const kept = template.kept_lines.length > 0 ? " · 그대로 남는 글: " + template.kept_lines.join(" / ") : "";
  return template.name + " — " + how + kept;
}

// 고른 레시피에 맞춰 칸 보이기 (문서를 만들지 않는 레시피면 숨김)
async function showRunTemplate(recipe) {
  const turn = ++templateTurn;
  uploadedTemplate = null;
  showDesignBody(null);
  if (recipe === undefined || !recipe.can_template) {
    templateRow.hidden = true;
    return;
  }
  const response = await api("GET", RUN_TEMPLATE + "/templates");
  if (turn !== templateTurn) return;
  templateRow.hidden = response.status !== 200;            // 설정이 틀렸으면 칸을 숨김
  if (templateRow.hidden) return;
  const options = [make("option", "", recipe.has_form ? "레시피의 양식 그대로" : "지정 안 함")];
  options[0].value = "";
  response.data.templates.forEach(function (row) {
    const option = make("option", "", row.name);
    option.value = row.id;
    options.push(option);
  });
  const upload = make("option", "", "파일 올리기…");
  upload.value = UPLOAD_CHOICE;
  options.push(upload);
  templateSelect.replaceChildren.apply(templateSelect, options);
  templateSelect.value = "";
  tellTemplate(recipe.has_form ? "" : "맞는 템플릿이나 문서가 있으면 쓸지 물어봅니다");
}

templateSelect.addEventListener("change", function () {
  if (attached !== null && attached.place === "template") {          // 다른 것을 골랐으니 붙인 파일은 뺌
    const choice = templateSelect.value;
    clearAttachment();
    templateSelect.value = choice;
  }
  uploadedTemplate = null;
  tellTemplate("");
  if (templateSelect.value === UPLOAD_CHOICE) templateInput.click();
});
// 파일 창을 그냥 닫으면 '지정 안 함' 으로
templateInput.addEventListener("cancel", function () { templateSelect.value = ""; });
templateInput.addEventListener("change", function () {
  const file = templateInput.files[0];
  templateInput.value = "";                                // 같은 파일을 다시 골라도 change 가 오게
  if (file !== undefined) attachFile(file);                // [bong][2026-12-31] [+] 로 붙인 것과 같은 길 (attach.js, DA-010 US4)
});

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
  if (attached === null || attached.place !== "template" || attached.state !== "ready") return;
  const target = attached;
  target.state = "reading";                                // 바꾸는 동안 옛 번호표로 보내지 않게
  const response = await api("POST", RUN_TEMPLATE + "/body", { body: Number(designBody.value) });
  if (attached !== target) return;
  target.state = "ready";
  if (response.status !== 200) {
    tellTemplate(response.data.error || "본문 장을 바꾸지 못했습니다", true);
    return;
  }
  target.template = response.data.template;
  target.key = target.template.key;
  useUploadedTemplate(target.template);
});

// [bong][2026-12-31] 올린 파일을 이번 템플릿으로 고르기 · 되돌리기 (attach.js 가 부름)
function useUploadedTemplate(template) {
  uploadedTemplate = template;
  showDesignBody(template);
  templateSelect.value = UPLOAD_CHOICE;
  tellTemplate(howText(template));
}
function forgetUploadedTemplate() {
  uploadedTemplate = null;
  showDesignBody(null);
  if (templateSelect.value !== UPLOAD_CHOICE) return;
  templateSelect.value = "";
  tellTemplate("");
}

//----------------------------------------------------------------------
// 보내기 앞 : 이번에 쓸 템플릿 정하기
// -in : recipe = 고른 레시피 {name, has_form, …}, question = 적은 말 (맞는 문서를 찾는 데 씀)
// -out: {key, name} (key 가 '' 이면 템플릿 없이) | null = 그만둠
//----------------------------------------------------------------------
async function pickRunTemplate(recipe, question) {
  if (templateRow.hidden) return NO_TEMPLATE;
  const choice = templateSelect.value;
  if (choice === UPLOAD_CHOICE) {
    if (uploadedTemplate === null) tellTemplate("파일을 읽고 있거나 고르지 않았습니다. 잠시 뒤 다시 보내 주세요", true);
    return uploadedTemplate;
  }
  if (choice !== "") return chooseTemplate(choice);
  return findTemplate(recipe, question);
}

//----------------------------------------------------------------------
// [bong][2026-12-31] 레시피를 고르지 않은 질문이 등록된 레시피와 비슷하면 쓸지 묻기 (US11)
// -out: {recipe, picked} — recipe 가 undefined 면 보통 질문으로, picked 가 null 이면 그만둠
//----------------------------------------------------------------------
const declinedRecipes = new Set();      // '그냥 질문으로' 를 누른 읽기 레시피 => 같은 대화에서 다시 묻지 않음
const FORM_ATTACHED = /(이|첨부\S*|붙인|올린)\s*(파일|문서)?\s*(의|을|를)?\s*(양식|템플릿|서식|디자인)/;

async function routeQuestion(question) {
  const asPlain = { recipe: undefined, picked: NO_TEMPLATE };
  const response = await api("POST", RUN_TEMPLATE + "/route", { text: question });
  if (response.status !== 200) return asPlain;
  // 화면을 연 뒤 폴더에 더한 레시피면 목록을 다시 받음 => 새로 고치지 않아도 권하게 (US12)
  const isNew = response.data.recipes.some(function (name) { return !recipes.some(function (item) { return item.name === name; }); });
  if (isNew) await loadRecipes();
  const rows = [];
  response.data.recipes.forEach(function (name) {
    const recipe = recipes.find(function (item) { return item.name === name && item.error === ""; });
    const cannotAttach = recipe !== undefined && attached !== null && (recipe.is_web_form || recipe.is_app_recipe);
    if (recipe !== undefined && !cannotAttach && !declinedRecipes.has(name)) rows.push(recipe);
  });
  if (rows.length === 0) return asPlain;

  // 문서를 만드는 레시피 하나뿐이고 맞는 양식도 있으면 양식을 고르는 카드 하나로 함께 물음
  const isFormAttached = attached !== null && FORM_ATTACHED.test(question);
  let forms = [];
  if (rows.length === 1 && rows[0].can_template && !rows[0].has_form && !isFormAttached) {
    forms = await suggestForms(rows[0], question);
    if (forms.length > 0) {
      const picked = await askTemplate(forms, rows[0].name);
      return picked !== null && picked.isPlain ? asPlain : { recipe: rows[0], picked: picked };
    }
  }
  const answer = await askRecipe(rows);
  if (answer === null) return { recipe: undefined, picked: null };
  if (answer === "") {
    rows.forEach(function (row) { if (row.writes.length === 0 && !row.is_web_form && !row.is_app_recipe) declinedRecipes.add(row.name); });
    return asPlain;
  }
  if (!answer.can_template) return { recipe: answer, picked: NO_TEMPLATE };
  if (isFormAttached) {                                    // '이 양식에 …' => 붙인 파일을 템플릿으로
    recipeBox.value = answer.name;
    showRecipeHint();
    await showRunTemplate(answer);
    await placeAttachment();
    return { recipe: answer, picked: canSendAttachment() ? await pickRunTemplate(answer, question) : null };
  }
  return { recipe: answer, picked: rows.length === 1 ? NO_TEMPLATE : await findTemplate(answer, question) };      // 하나뿐이면 양식은 위에서 이미 찾아봄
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

async function suggestForms(recipe, question) {
  const response = await api("POST", RUN_TEMPLATE + "/suggest", { recipe: recipe.name, text: question });
  return response.status === 200 ? response.data.templates : [];
}

// 맞는 템플릿을 찾아 묻기 (자기 양식이 있는 레시피에는 묻지 않음)
async function findTemplate(recipe, question) {
  const forms = recipe.has_form ? [] : await suggestForms(recipe, question);
  return forms.length === 0 ? NO_TEMPLATE : askTemplate(forms, "");
}

async function chooseTemplate(id) {
  tellTemplate("템플릿을 읽는 중…");
  const response = await api("POST", RUN_TEMPLATE + "/choose", { id: id });
  if (response.status !== 200) {
    tellTemplate(response.data.error || "템플릿을 읽지 못했습니다", true);
    return null;
  }
  tellTemplate(howText(response.data.template));
  return response.data.template;
}

// 찾은 것의 구성을 보여 주고 쓸지 묻기 => 누를 때까지 기다림
// [bong][2026-12-31] 고르면 구성을 먼저 보이고, [이 양식으로 작성] 을 눌러야 씀 (US10)
function askTemplate(rows, autoName) {
  const card = make("div", "template-ask");
  card.appendChild(make("p", "", rows[0].is_design ? "파워포인트 양식이 있습니다. 이 디자인으로 만들까요?" : "비슷한 양식을 찾았습니다. 이 양식대로 작성할까요?"));
  if (autoName !== "") card.appendChild(make("p", "muted", "문서를 써 달라는 말로 보여 '" + autoName + "' 레시피를 따릅니다"));
  const choices = make("div", "template-line");
  const preview = make("div", "template-preview");
  const items = make("p", "muted");
  const actions = make("div", "template-line");
  [choices, preview, items, actions].forEach(function (box) { card.appendChild(box); });
  document.getElementById("log").appendChild(card);
  let picked = null;

  async function show(row) {
    picked = row;
    Array.from(choices.children).forEach(function (box, index) { box.setAttribute("aria-pressed", String(rows[index] === row)); });
    preview.textContent = "구성을 읽는 중…";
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
      resolve(answer);
    }
    rows.forEach(function (row) {
      choices.appendChild(button(row.name + " (" + row.place + (row.keeps_form ? "" : ", 항목만") + ")", "secondary", function () { show(row); }));
    });
    actions.appendChild(button("이 양식으로 작성", "", async function () { finish(await chooseTemplate(picked.id)); }));
    actions.appendChild(button("쓰지 않고 자동으로", "secondary", function () { finish(NO_TEMPLATE); }));
    if (autoName !== "") actions.appendChild(button("그냥 질문으로 보내기", "secondary", function () { finish({ key: "", name: "", isPlain: true }); }));
    actions.appendChild(button("취소", "secondary", function () { finish(null); }));
    show(rows[0]);
  });
}
