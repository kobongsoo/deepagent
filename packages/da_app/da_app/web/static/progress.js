//----------------------------------------------------------------------
// 오래 걸리는 일의 진행 줄 (DA-010 FR-027) — '지금 하는 일 · 이 일을 한 시간 · 전체 시간' 을 1초마다 고쳐 씀
// - 채팅 · 찾기 · 색인 · 레시피 · 음성이 모두 이것을 씀
// - 화면에서 빠지면 스스로 멈춤 => 결과로 바꿔 쓴 자리에서 따로 끝내지 않아도 됨
// - 시간은 화면 읽기 프로그램이 1초마다 읽지 않게 함 (하는 일이 바뀔 때만 읽음)
// - 호출 예시
//   const work = startWork(box, "생각하는 중", { hasTotal: true });
//   work.percent(84, 210);                          // [bong][2027-01-02] 막대와 40% (끝이 정해진 일)
//   work.change("그림을 그리는 중", "보통 10초 안팎");  work.note("약 820자");  work.stop();
//   showWaiting(box, "원본을 읽는 중");            // 칸을 비우고 진행 줄만
//----------------------------------------------------------------------
"use strict";

//----------------------------------------------------------------------
// 전역 값
//----------------------------------------------------------------------
const WORK_TICK_MS = 1000;              // 시간을 고쳐 쓰는 간격

// 모델이 도구에 넘길 글을 쓰는 동안 (모델이 일하는 시간) / 도구가 도는 동안. 없는 도구는 이름을 그대로 보임
const WRITING_WORK = {
  create_document: "문서 내용을 쓰는 중", mpower_save: "문서 내용을 쓰는 중", create_image: "그림 설명을 쓰는 중", create_audio: "읽을 글을 준비하는 중",
  save_extracted: "저장할 값을 정리하는 중", save_fields_to_index: "저장할 값을 정리하는 중",
};
const TOOL_WORK = {
  search_docs: "문서를 찾는 중", get_document: "찾은 문서를 읽는 중", read_document: "파일을 읽는 중", create_document: "문서를 저장하는 중",
  create_audio: "음성을 만드는 중", create_image: "그림을 그리는 중", find_media: "도면 · 사진 · 동영상을 찾는 중", find_similar: "비슷한 것을 찾는 중", look_video: "동영상 장면을 보는 중",
  find_by_fields: "조건에 맞는 문서를 찾는 중", extract_fields: "문서에서 항목을 뽑는 중", save_extracted: "뽑은 값을 저장하는 중",
  save_fields_to_index: "뽑은 값을 저장하는 중", index_documents: "문서를 색인하는 중", check_grade: "문서 등급을 확인하는 중", bash: "명령을 실행하는 중",
  survey_documents: "읽을 문서를 세는 중",            // [bong][2027-01-02] DA-053
  list_mail_cards: "메일 카드를 보는 중", read_mail: "메일을 읽는 중",      // [bong][2027-01-02] DA-050
  mpower_search: "문서중앙화에서 찾는 중", mpower_list: "문서중앙화 목록을 보는 중", mpower_read: "문서중앙화 문서를 읽는 중",
  mpower_save: "문서중앙화에 저장하는 중 (브라우저에서 확인해 주세요)",
};


// 걸린 시간 -in : 83.4 -out: '1분 23초'
function workTime(seconds) {
  const whole = Math.max(0, Math.floor(seconds));
  if (whole < 60) return whole + "초";
  return Math.floor(whole / 60) + "분 " + (whole % 60) + "초";
}


//----------------------------------------------------------------------
// 진행 줄 만들기
// -in : parent = 넣을 칸, text = '문서를 찾는 중' ('…' 는 붙여 줌)
// -option : options.hasTotal = true 면 전체 시간도 보임 (단계가 여럿인 일), options.startedAt = 시작한 때 (Date.now() 값. 없으면 지금), options.isMidway = true 면 앞 단계가 있었던 일 (이 일의 시간은 지금부터 셈)
// -out: {element, change(text, note), note(text), percent(done, total), stop()}
//----------------------------------------------------------------------
function startWork(parent, text, options) {
  const hasTotal = Boolean(options && options.hasTotal);
  const startedAt = (options && options.startedAt) || Date.now();
  let stepAt = options && options.isMidway ? Date.now() : startedAt;      // 지금 하는 일을 시작한 때
  let stepText = text;
  let noteText = "";
  let percentText = "";                                                   // [bong][2027-01-02] '81%' (모르면 비움)
  let bar = null;                                                         // [bong][2027-01-02] 막대 => 얼마나 했는지 알 때 만듦

  const element = make("span", "work-line");
  const spinner = make("span", "work-spinner");
  spinner.setAttribute("aria-hidden", "true");
  const label = make("span", "work-label", text + "…");
  const clock = make("span", "work-clock");
  clock.setAttribute("aria-live", "off");
  element.append(spinner, label, clock);
  parent.appendChild(element);

  function draw() {
    const now = Date.now();
    const parts = [];
    if (percentText !== "") parts.push(percentText);
    if (noteText !== "") parts.push(noteText);
    parts.push(workTime((now - stepAt) / 1000));
    if (hasTotal && stepAt !== startedAt) parts.push("전체 " + workTime((now - startedAt) / 1000));
    clock.textContent = parts.join(" · ");
  }
  const timer = setInterval(function () {
    if (!element.isConnected) clearInterval(timer);      // 결과로 바뀌었거나 [새 대화] 로 지워짐
    else draw();
  }, WORK_TICK_MS);
  draw();

  return {
    element: element,
    // 하는 일 바꾸기 => 같은 말이면 시간을 이어서 셈
    change: function (nextText, nextNote) {
      noteText = nextNote || "";
      if (nextText !== stepText) {
        stepText = nextText;
        stepAt = Date.now();
        label.textContent = nextText + "…";
        percentText = "";                                // [bong][2027-01-02] 앞일의 막대를 남기지 않음 (DA-053)
        if (bar !== null) bar.remove();
        bar = null;
      }
      draw();
    },
    // 옆에 적을 말만 바꾸기 (쓴 글자 수처럼 자주 바뀌는 것)
    note: function (nextNote) {
      noteText = nextNote;
      draw();
    },
    //------------------------------------------------------------------
    // [bong][2027-01-02] 얼마나 했는지 막대와 퍼센트로 (DA-047 FR-004)
    // -in : done = 84, total = 210 (같은 단위. total 이 0 이면 아직 모르는 것이라 보이지 않음)
    // => 마무리가 남았는데 다 된 것처럼 보이지 않게 99% 까지만. 끝나면 부른 쪽이 줄을 결과로 바꿈
    //------------------------------------------------------------------
    percent: function (done, total) {
      if (!(total > 0)) return;
      const value = Math.min(99, Math.max(0, Math.floor(done / total * 100)));
      if (bar === null) {
        bar = make("progress", "work-bar");
        bar.max = 100;
        bar.setAttribute("aria-label", stepText);
        element.insertBefore(bar, clock);
      }
      bar.value = value;
      percentText = value + "%";
      draw();
    },
    stop: function () {
      clearInterval(timer);
      element.remove();
    },
  };
}

// 칸을 비우고 진행 줄만 보임 => 끝나면 부른 쪽이 그 칸에 결과를 쓰면 됨
// -option : startedAt = 시작한 때 (없으면 지금)
function showWaiting(box, text, startedAt) {
  box.replaceChildren();
  box.hidden = false;
  return startWork(box, text, { startedAt: startedAt });
}

//----------------------------------------------------------------------
// 도구 알림 · 진행 알림 → 보일 말
//----------------------------------------------------------------------
// -in : '[도구] search_docs(query=숙박비)' -out: '문서를 찾는 중'
function toolWork(text) {
  const matched = /\[도구\]\s*(\w+)/.exec(text);
  if (matched === null) return "도구를 쓰는 중";
  return TOOL_WORK[matched[1]] || matched[1] + " 도구를 쓰는 중";
}

// -in : '[그림] 그리는 중… (보통 10초 안팎)' -out: {text: '그림을 그리는 중', note: '보통 10초 안팎'}. 지금 하는 일이 아니면 null
function noticeWork(text) {
  const matched = /^(?:\[[^\]]+\]\s*)?(.+ 중)…\s*(?:\((.+)\))?$/.exec(text.trim());
  // [bong][2027-01-02] '37% · 112 / 300건 · …' 이면 막대로 (DA-053)
  const percent = matched === null ? null : /^(\d+)% · (.+)$/.exec(matched[2] || "");
  if (percent !== null) return { text: matched[1], note: percent[2], percent: Number(percent[1]) };
  if (matched !== null) return { text: matched[1] === "그리는 중" ? TOOL_WORK.create_image : matched[1], note: matched[2] || "" };
  if (text.includes("차례를 기다립니다")) return { text: "앞에서 만드는 것이 끝나기를 기다리는 중", note: "" };
  return null;
}
