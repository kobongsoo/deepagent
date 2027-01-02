//----------------------------------------------------------------------
// deepagent 웹 화면 — 채팅에서 미리 알림 (DA-052 US7) — 빌드 없는 JS
// - app.js 의 sendQuestion 이 질문을 보내기 전에 checkRemind 를 부름 => 미리 알림이면 확인 카드를 보이고 모델에는 보내지 않음
// - [알림 만들기]를 누르기 전에는 등록하지 않음. 잘못 알아들었으면 [그냥 질문으로 보내기]
// - app.js 의 make · api · newTurn · finishTurn · sendQuestion, find.js 의 button, care.js 의 careState · loadCare 를 함께 씀
//----------------------------------------------------------------------
"use strict";

const REMIND_DAYS = ["일", "월", "화", "수", "목", "금", "토"];

//----------------------------------------------------------------------
// 미리 알림을 부탁하거나 지우라는 말인지 -in : question = 채팅 칸에 쓴 글 -out: 여기서 처리했으면 true
//----------------------------------------------------------------------
async function checkRemind(question) {
  if (careState === null || !careState.enabled) return false;
  const response = await api("POST", "/api/reminders/read", { text: question });
  if (response.status !== 200 || response.data.kind === "none") return false;         // 못 읽었으면 보통 질문으로
  currentTurn = newTurn(question);
  questionBox.value = "";
  currentTurn.summary.textContent = "미리 알림";
  const card = make("div", "answer remind-card");
  if (response.data.kind === "add") drawRemindAsk(card, question, response.data);
  else drawRemindDrop(card, question, response.data);
  currentTurn.body.appendChild(card);
  finishTurn();
  scrollDown();
  return true;
}

// '2027-01-03' , '15:00' → '1/3(일) 15:00 ~ 15:10 사이'
function remindWindow(day, clock, everyMin) {
  const start = new Date(day + "T" + clock + ":00");
  const end = new Date(start.getTime() + everyMin * 60000);
  const two = function (number) { return String(number).padStart(2, "0"); };
  return (start.getMonth() + 1) + "/" + start.getDate() + "(" + REMIND_DAYS[start.getDay()] + ") " + clock + " ~ " + two(end.getHours()) + ":" + two(end.getMinutes()) + " 사이";
}

// 잘못 알아들었을 때 => 적은 말 그대로 질문으로
function plainButton(question, line) {
  return button("그냥 질문으로 보내기", "secondary", function () {
    if (isBusy) return;
    line.remove();
    const draft = questionBox.value;                     // 그사이 적던 글은 지우지 않음
    questionBox.value = question;
    chosenRecipe = "";
    sendQuestion(true);
    questionBox.value = draft;
  });
}

//----------------------------------------------------------------------
// 확인 카드 -in : data = {task, date, time, question, choices, today, every_min, is_on}
//----------------------------------------------------------------------
function drawRemindAsk(card, question, data) {
  card.appendChild(make("p", "", data.question !== "" ? data.question : data.is_today_assumed ? "날짜를 말씀하지 않으셔서 오늘로 읽었습니다. 이때 알려 드릴까요?" : "이때 알려 드릴까요?"));
  const task = make("input");
  const day = make("input");
  const clock = make("input");
  task.type = "text"; task.maxLength = 100; task.value = data.task; task.placeholder = "알려 드릴 일";
  day.type = "date"; day.min = data.today; day.value = data.date;
  clock.type = "time"; clock.value = data.time;
  for (const [box, name] of [[task, "할 일"], [day, "날짜"], [clock, "시각"]]) box.setAttribute("aria-label", name);
  const fields = make("div", "remind-fields");
  fields.append(task, day, clock);
  card.appendChild(fields);

  const shown = make("p", "remind-when");
  shown.setAttribute("aria-live", "polite");
  const note = make("p", "muted");
  const line = make("div", "suggest-buttons");
  const add = button("알림 만들기", "", async function () {
    add.disabled = true;
    if (!isOn) {                                         // 챙김부터 켬 => 그래야 정한 때에 살핌
      const power = await api("POST", "/api/care/power", { on: true });
      if (power.status >= 400) {
        note.textContent = power.data.error || "알림 살피기를 켜지 못했습니다";      // [bong][2027-01-02] 탭 이름을 [알림] 으로
        add.disabled = false;
        return;
      }
      isOn = true;
    }
    const response = await api("POST", "/api/reminders", { task: task.value, date: day.value, time: clock.value });
    if (response.status !== 200) {
      note.textContent = response.data.error || "만들지 못했습니다";
      draw();
      return;
    }
    card.replaceChildren(make("p", "", "알림을 만들었습니다: " + response.data.item.when + " · " + response.data.item.task),
      make("p", "muted", "그만두려면 \"알림 지워줘\"라고 하거나 [알림]의 카드에서 지우세요"));      // [bong][2027-01-02] 탭 이름을 [알림] 으로
    loadCare();
  });
  let isOn = data.is_on;

  // 고칠 때마다 요일까지 풀어 보임
  const draw = function () {
    const isReady = task.value.trim() !== "" && day.value !== "" && clock.value !== "";
    shown.textContent = isReady ? remindWindow(day.value, clock.value, data.every_min) + "에 PC 알림으로 알려 드립니다" : "";
    add.disabled = !isReady;
    add.textContent = isOn ? "알림 만들기" : "알림 살피기를 켜고 알림 만들기";      // [bong][2027-01-02] 탭 이름을 [알림] 으로
  };
  for (const box of [task, day, clock]) box.addEventListener("input", function () { note.textContent = ""; draw(); });
  for (const choice of data.choices) {
    line.appendChild(button(choice.label, "secondary", function () { day.value = choice.date; clock.value = choice.time; note.textContent = ""; draw(); }));
  }
  if (!isOn) note.textContent = "지금은 알림 살피기가 꺼져 있습니다. 켜야 " + data.every_min + "분마다 살펴 정한 때에 알립니다";      // [bong][2027-01-02] 탭 이름을 [알림] 으로
  line.append(add, plainButton(question, line));
  card.append(shown, note, line);
  draw();
}

//----------------------------------------------------------------------
// 지우기 -in : data = {kind: 'dropped', item} 또는 {kind: 'drop', items, others}
//----------------------------------------------------------------------
function drawRemindDrop(card, question, data) {
  if (data.kind === "dropped") {
    card.appendChild(make("p", "", "알림을 지웠습니다: " + data.item.when + " · " + data.item.task));
    loadCare();
    return;
  }
  const line = make("div", "suggest-buttons");
  if (data.items.length === 0) {
    card.appendChild(make("p", "", data.others === 0 ? "기다리는 미리 알림이 없습니다" : "그 말에 맞는 알림이 없습니다. [알림]의 카드에서 보고 지울 수 있습니다"));      // [bong][2027-01-02] 탭 이름을 [알림] 으로
  } else {
    card.appendChild(make("p", "", "어느 알림을 지울까요?"));
    const said = make("p", "muted");
    said.setAttribute("aria-live", "polite");
    for (const item of data.items) {
      const one = button(item.when + " · " + item.task, "secondary", async function () {
        one.disabled = true;
        const response = await api("DELETE", "/api/reminders/" + item.id);
        said.textContent = response.status === 200 ? "지웠습니다: " + item.when + " · " + item.task : response.data.error || "지우지 못했습니다";
        if (response.status === 200) one.remove();
        loadCare();
      });
      line.appendChild(one);
    }
    card.appendChild(said);
  }
  line.appendChild(plainButton(question, line));
  card.appendChild(line);
}

//----------------------------------------------------------------------
// 카드의 [시각 고르기] (care.js 가 부름) -in : more = 펼친 줄, press = 카드 단추 누르기
//----------------------------------------------------------------------
function showMomentPicker(more, press) {
  const box = make("input");
  box.type = "datetime-local";
  box.setAttribute("aria-label", "다시 알릴 날짜와 시각");
  const go = button("이때 알리기", "", function () { press("later", { until: "pick", at: box.value }); });
  go.disabled = true;
  box.addEventListener("input", function () { go.disabled = box.value === ""; });
  more.replaceChildren(make("span", "muted", "언제 다시 알릴까요?"), box, go);
  box.focus();
}
