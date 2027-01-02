---
type: Spec
title: "DA-048 개인정보 가리고 승인"
description: 저장할 글에 개인정보가 있으면 등급과 상관없이 웹 승인 카드에서 ○ 로 가린 글을 보고 승인함. 가린 글의 등급을 다시 검사해 S → O 처럼 보임. 찾은 값은 화면에만 보이고, 본 글이 그대로 저장되고 기록에는 개수만 남음. 음성 만들기의 읽을 글도 같음.
resource: ../DA-048-mask-approve/spec.md
sources:
- id: s1
  resource: ../DA-048-mask-approve/spec.md
  title: DA-048-mask-approve spec.md
tags:
- 개인정보
- 마스킹
- 가리기
- 승인
- 등급
- privacy
- mask
---

# 언제 읽나

* 저장하기 전에 개인정보를 가리는 길을 볼 때
* 가린 뒤 등급이 왜 안 내려가는지 볼 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `mask_private` · `count_private` · `private_values` | 찾기 · 가리기 규칙 | `da_core/privacy.py` |
| `MaskOffer` · `MaskedDraft` | 가린 초안과 등급 다시 검사 | `da_agent/mask_offer.py` |
| `grade_change_lines` | 앞뒤 등급 글 | `da_core/grade.py` |
| `POST /api/approvals/{id}/mask` · `approve_masked` | 웹 API · 승인 결정 | `da_app/web/server.py` · `session.py` |
| `mask_card.js` | 승인 카드 화면 | `da_app/web/static/` |
| `approved_masked` · `masked` | 실행 기록의 승인 값 · 칸 | `da_core/contracts.py` |

# 핵심 결정

* 등급(O · 확인 못 함 포함)과 상관없이 개인정보가 하나라도 있으면 나온다.
* 가린 글을 본 뒤에만 승인할 수 있고, 서버가 보관한 그 글이 저장된다.
* 승인 카드에는 찾은 값을 그대로 보이고, 실행 기록에는 개수만 남긴다.
* 가림 글자는 `○`. `*`는 Markdown 굵은 글씨와 윈도우 파일 이름에 걸린다.
* 등급을 낮추는 기능이 아니다. 지어낸 S 등급 글 8건은 가려도 모두 S였다.

# 문서

* [spec](<../DA-048-mask-approve/spec.md>) - 요구사항 · 한계 · 등급 측정
* [plan](<../DA-048-mask-approve/plan.md>) - 흐름과 결정
* [tasks](<../DA-048-mask-approve/tasks.md>) - 작업 목록
* [사용설명서](<../DA-048-mask-approve/개인정보가리고승인_사용설명서_20270101.md>) - 쓰는 법

# 관련 스펙

* [DA-015 저장 전 등급 검사](<DA-015-save-grade-check.md>) - 등급을 보는 단계
* [DA-010 로컬 웹 채팅 화면](<DA-010-local-web-chat.md>) - 승인 카드
* [DA-046 문서의 확인 필요를 눈에 띄게](<DA-046-check-highlight.md>) - 같은 미리보기
