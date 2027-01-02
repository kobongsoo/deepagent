# 가져다 쓴 것 (da_mail)

아래 둘은 Apache License 2.0 으로 공개된 것이다. 라이선스 원문은 [LICENSE-APACHE-2.0.txt](LICENSE-APACHE-2.0.txt) 에 있다.
코드를 그대로 복사하지 않고 판단 차례와 무늬를 보고 다시 썼다. 시험용 영어 메일만 글을 그대로 옮겼다.

## OpenJarvis

- 주소: https://github.com/open-jarvis/OpenJarvis (커밋 `59ec214`, 2027-01-02 에 받음)
- Copyright 2025 The OpenJarvis Authors. NOTICE 파일은 없음

| 본 파일 | 쓴 곳 | 고친 점 |
|---|---|---|
| `connectors/gmail.py` 의 `_gmail_get` | `da_mail/gmail.py` 의 `_is_brief_refusal` · `_get` | 다시 하는 횟수를 두 번으로 줄이고 난수를 뺌 |
| `security/injection_scanner.py` 의 무늬 | `da_mail/judge.py` 의 `ORDER_PATTERNS` 다섯 줄 | 무늬를 좁힘. 셸 명령 무늬는 뺌 |
| `tools/approval_store.py` 의 늘 허락 · 늘 거절 | `da_care/store.py` 의 그만 · 늘 알림 | 알리기에만 씀. 허락을 기억해 대신 실행하는 것은 만들지 않음 |
| `evals/datasets/email_triage.py` 의 지어낸 메일 | `tests/eval/mail_cases_openjarvis.json` | 칸 이름을 바꾸고 정답을 답필요 · 참고 · 안알림으로 옮김 |

## OpenUltron

- 주소: https://github.com/codeWithNitish01/OpenUltron (커밋 `fd61f01`, 2027-01-02 에 받음)
- Ultron (Open Ultron), Copyright 2026 Nitish (https://github.com/codeWithNitish01). OpenJarvis 를 고쳐 만든 것

| 본 파일 | 쓴 곳 | 고친 점 |
|---|---|---|
| `connectors/gmail.py` 의 `_decode_body` | `da_mail/types.py` 의 `pick_body` | 이어진 조각은 첫 글만이 아니라 모두 읽음 |
| `frontend/src/lib/brief.ts` 의 못 본 것 말하기 | `da_app/care_tick.py` 의 아침 모음 | 모음 알림 글 한 줄 |
