---
type: Spec
title: "DA-030 동영상 장면을 보고 답하기"
description: 동영상에 무엇이 보이는지 물으면 장면 몇 장을 사내 모델로 보고 본 시간과 함께 답하는 읽기 전용 도구 look_video.
resource: ../DA-030-video-scene-answer/spec.md
sources:
- id: s1
  resource: ../DA-030-video-scene-answer/spec.md
  title: DA-030-video-scene-answer spec.md
tags:
- 동영상 질문
- 동영상 내용 답변
- 장면 보기
- 영상 이해
- 화면에 보이는 것
- look_video
- find_media
- video question answering
- VLM
---

# 언제 읽나

* 동영상에 보이는 것을 묻는 질문에 어떻게 답하는지 볼 때
* 장면을 자르고 모델에 보내는 규칙(권한 · 장면 수 · 외부 전송 금지)을 볼 때
* 사진 · 도면을 보고 답하는 기능으로 넓히려 할 때

# 핵심 결정

* 장면은 색인할 때가 아니라 질문할 때 본다. 원본에서 몇 장(기본 6장)만 메모리에 잘라 쓰고 남기지 않는다.
* 그림을 대화에 넣지 않는다. 따로 한 번 물어 본 내용을 글로만 돌려받는다.
* 답에는 본 시간을 적고, 전체를 본 것이 아니면 그렇게 밝힌다.
* 얼굴로 사람이 누구인지 말하지 않는다. 자막 · 대사에 적힌 이름만 전한다.
* 이 컴퓨터 · 사내 모델로만 보낸다. 기본은 꺼짐이고 정확도를 잰 뒤 켤지 정한다.

# 문서

* [spec](<../DA-030-video-scene-answer/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-030-video-scene-answer/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-030-video-scene-answer/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-024 웹 화면에서 색인하고 찾기](<DA-024-web-media-search.md>) - 동영상 찾기와 재생
* [DA-018 문서 보안 등급 확인 도구](<DA-018-document-grade-tool.md>) - 실패하면 짐작하지 않게 하는 방식
* [DA-020 근거 블록 위조 방지](<DA-020-evidence-marker-guard.md>) - 자료 속 지시를 자료로만 다루기
