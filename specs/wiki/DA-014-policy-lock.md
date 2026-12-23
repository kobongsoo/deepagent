---
type: Spec
title: "DA-014 관리자 잠금 정책 파일"
description: 관리자가 둔 policy.toml 이 사용자 설정보다 우선해 외부 전송 · 켤 도구 · 읽을 폴더 · 호출 상한을 잠금. doctor · tools 에 '정책으로 잠김' 표시.
resource: ../DA-014-policy-lock/spec.md
sources:
- id: s1
  resource: ../DA-014-policy-lock/spec.md
  title: DA-014-policy-lock spec.md
tags:
- 관리자 정책
- 정책 잠금
- 보안 설정 강제
- 허용 목록
- 외부 전송 금지
- 도구 제한
- policy.toml
- admin policy
- managed settings
- allowlist
- lock
---

# 언제 읽나

* 고객사에 배포하면서 외부 LLM 전송 · 외부 추적 · 문서중앙화 저장을 사용자가 못 켜게 막을 때
* "설정에 켰는데 도구가 안 보인다"는 문의를 볼 때
* 감사 때 어떤 정책이 적용됐는지 실행 기록으로 증빙할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `policy.toml` | 관리자 정책 파일 | 맥 `/Library/Application Support/deepagent/` · 리눅스 `/etc/deepagent/` · 윈도우 `%ProgramData%\deepagent\` |
| `read_policy` · `apply_policy` · `PolicyReport` | 정책 읽기 · 적용 · 보고 | `packages/da_app/da_app/policy.py` |
| `load_config` | 정책을 맨 마지막에 적용 | `packages/da_app/da_app/config.py` |
| `[fixed]` · `[tools] allow · deny` · `[read_roots] within` · `[output] within` · `[agent]` · `[eval]` | 정책 절 | `config/policy.example.toml` |
| `policy_sha` | 실행 기록 칸 | `packages/da_adapters/da_adapters/recorder.py` |
| "관리자 정책" 행 | doctor 점검 | `packages/da_app/da_app/doctor.py` |

# 핵심 결정

* 정책은 `config.toml` → `config.local.toml` → 평가 환경변수 다음, 맨 마지막에 적용한다. 정책 경로는 운영체제별로 고정이고 설정 · 환경변수 · `--config` 로 바꿀 수 없다.
* `config.toml` 에 정책 절을 두지 않는다(사용자가 고칠 수 있는 곳에 두면 우회됨).
* 정책은 좁히기만 한다: `allow` 는 상한, `deny` 우선, `[agent]` 는 최댓값, 폴더는 실제 경로로 상한 비교.
* 깨진 정책(문법 · version · 모르는 키 · 타입)은 실행 거부(fail closed). 정책 파일이 없으면 지금과 같다.
* 고정한 값은 명령 인자(`--db` · `--groups` · `--port` · eval `--model` · `--base-url`)로도 못 바꾼다. 금지한 도구는 다른 이름으로 등록해도 막힌다.
* `allow_external_llm = false` 는 문서중앙화 연결만 막는다. 색인 문서 글까지 막으려면 `llm.base_url` · `embed.url` · `rerank.url` 도 고정한다.
* 1단계는 파일 권한 주의만, 서명 · 배포 · 실행 중 다시 읽기는 2단계.

# 문서

* [spec](<../DA-014-policy-lock/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-014-policy-lock/plan.md>) - 정책 파일 형식, 적용 순서, 화면 · 검증 절차
* [tasks](<../DA-014-policy-lock/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* DA-005 문서중앙화(MPower v10) 커넥터(공개하지 않음) - 외부 LLM 전송 금지 검사(`allow_external_llm`)
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 실행 기록의 `policy_sha`
* [DA-012 도구 호출 평가 · 모델 비교 명령](<DA-012-eval-command.md>) - 평가 환경변수 · `--allow-external`
