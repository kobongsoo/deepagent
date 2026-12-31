---
type: Spec
title: "DA-042 사내 문서로 평가 문항 자동 만들기"
description: deepagent eval gen 으로 문서 폴더에서 정답을 먼저 고정한 사실 문항, 값만 바꾼 개정판 · 방해 문서 문항, 답 없음 문항을 만들고 기존 eval 측정 형식으로 저장함. 사내 모델만.
resource: ../DA-042-eval-question-gen/spec-v2.md
sources:
- id: s1
  resource: ../DA-042-eval-question-gen/spec-v2.md
  title: DA-042-eval-question-gen spec-v2.md
tags:
- 평가 문항 생성
- 시험지 자동 생성
- PoC 평가
- 정답 먼저
- 개정판
- 방해 문서
- 답 없음 문항
- 고객 문서 평가
- eval gen
- synthetic eval
- question generation
- distractor
- WinSyn
---

# 언제 읽나

* 고객 PoC 용 평가 문항을 고객 문서로 만들 때
* 생성 문항의 정답을 어떻게 검사하는지 볼 때
* 개정 · 방해 · 답 없음 문항의 뜻을 볼 때

# 핵심 결정

* 정답은 원문에서 뽑아 먼저 고정하고, 정답이 원문에 있는지 프로그램이 대조해 통과한 문항만 남긴다.
* 개정판은 원본 복사 후 값 · 시행일 · 판 표기만 바꾼다. 방해 문서는 확정이 아닌 짧은 새 문서.
* 생성 뒤 정답이 하나로 정해지는지 다시 검사, 모호하면 버린다.
* 한 질문에 두 가지를 묻는 문항은 버린다. 틀린 값(옛 값 · 메모 값)도 문항에 함께 적는다.
* 생성 모델은 사내 주소만, 외부면 시작 거부.
* 출력 폴더가 입력 · 색인 폴더면 거부. 원본은 읽기만.
* 1단계 생성 문서는 docx, HWPX 는 2단계.
* PoC 세트는 따로 정한 보관 폴더(keep_dir, 저장소 밖)에 고객별로 보관하고 keep.json(고객 코드 · 동의 날짜 · 담당자 · 기한)을 남긴다(v2 확정). git 저장소에는 지어낸 세트만.

# 문서

* [spec-v2](<../DA-042-eval-question-gen/spec-v2.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말) — 새 판
* [spec](<../DA-042-eval-question-gen/spec.md>) - 1판
* [plan-v2](<../DA-042-eval-question-gen/plan-v2.md>) - 결정과 고치는 곳
* [tasks-v2](<../DA-042-eval-question-gen/tasks-v2.md>) - 작업 목록

# 관련 스펙

* [DA-012 평가 명령](<DA-012-eval-command.md>) - 만든 세트를 돌리는 곳
* [DA-031 서식 항목 추출](<DA-031-form-field-extract.md>) - 사실 뽑기 재사용 후보
* [DA-022 인용 내용 검사](<DA-022-citation-content-check.md>) - 금액 · 날짜 정규화
* [DA-009 HWPX 만들기](<DA-009-hwpx-create.md>) - 2단계 공문 형식
