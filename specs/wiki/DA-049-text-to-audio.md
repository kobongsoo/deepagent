---
type: Spec
title: "DA-049 글을 음성 파일로 만들기"
description: 문서를 통째로, 또는 요약한 대본을 이 컴퓨터 안의 음성 모델로 읽어 음성 파일로 저장함. 도구 create_audio 와 레시피 음성만들기.
resource: ../DA-049-text-to-audio/spec.md
sources:
- id: s1
  resource: ../DA-049-text-to-audio/spec.md
  title: DA-049-text-to-audio spec.md
tags:
- 음성 만들기
- 음성 합성
- 읽어 주기
- 음성 요약
- 오디오 파일
- 숫자 읽는 말
- create_audio
- 음성만들기
- da_tool_audio
- Qwen3-TTS
- TTS
- text to speech
- audio briefing
---

# 언제 읽나

* 문서나 답을 음성 파일로 만드는 길을 만들거나 고칠 때
* 숫자 · 날짜 · 전화번호를 소리 내어 읽는 말로 바꿀 때
* 음성 합성 모델을 고르거나 바꿀 때

# 핵심 결정

* 레시피만으로는 안 된다. 도구 `create_audio` 를 더하고 레시피 `음성만들기` 는 쓰는 방법만 적는다.
* 음성 모델은 Qwen3-TTS 1.7B CustomVoice 다. 만들 때만 별도 프로그램에서 올린다.
* 숫자는 프로그램이 읽는 말로 바꾼 뒤 넘긴다. 그대로 넘기면 음성 모델이 틀리게 읽고, 바꾸는 일을 언어 모델에 맡겨도 틀렸다.
* 문서를 그대로 읽을 때는 모델이 글을 옮겨 적지 않는다. 자료 번호만 받고 프로그램이 글을 가져온다.
* 긴 글은 문단마다 만들어 이어 붙인다.
* 매번 승인을 받고, 읽을 글을 보여 준다. 파일 이름과 파일 정보에 AI 음성이라고 적는다.
* 모델에 든 목소리만 쓴다. 사람 목소리를 본뜨지 않는다. 기본은 여자 목소리 sohee, 남자는 aiden 이다.
* 설정은 `[tools.audio]`, 기본은 켜짐이다. 모델이 없으면 도구만 빠진다.

# 문서

* [spec](<../DA-049-text-to-audio/spec.md>) - 무엇을 왜 만드는지, 재 본 것, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-049-text-to-audio/plan.md>) - 모델 견주기 · 숫자 읽는 규칙 · 설정 · 고치는 곳
* 평가 보고서 - 숫자 · 시간 · 요약 길이를 잰 결과
* [사용설명서](<../DA-049-text-to-audio/글을음성으로_사용설명서_20270102.md>) - 켜는 법, 웹에서 쓰는 법, 설정
* [tasks](<../DA-049-text-to-audio/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-047 음성 파일로 회의록 만들기](<DA-047-audio-to-document.md>) - 반대 방향. 받아쓰기와 수 바꾸기를 살펴보기에 함께 씀
* [DA-045 말로 그림 만들기](<DA-045-image-recipe.md>) - 도구 · 레시피 · 별도 프로그램의 본보기
* [DA-015 저장 전 등급 검사](<DA-015-save-grade-check.md>) - 읽을 글의 등급 보기
* [DA-010 웹 화면](<DA-010-local-web-chat.md>) - 파일 붙이기, 말로 입력하기
