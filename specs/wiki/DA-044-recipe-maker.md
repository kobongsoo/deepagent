---
type: Spec
title: "DA-044 레시피 자동 만들기 · 시험 · 승인"
description: 하고 싶은 일을 한 줄로 말하면 레시피(만드는 방법)를 써 주고 바로 저장할 수 있다. 임시 폴더에서 시험해 코드로 합격을 정하는 길도 있다. 템플릿은 채팅에서 말로 부르면 찾아 쓰고, 폴더의 index.md 로 관리하며 추천도 한다. 터미널과 웹 [레시피] 탭에서 된다.
resource: ../DA-044-recipe-maker/spec-v5.md
sources:
- id: s4
  resource: ../DA-044-recipe-maker/spec-v7.md
  title: DA-044-recipe-maker spec-v7.md
- id: s3
  resource: ../DA-044-recipe-maker/spec-v6.md
  title: DA-044-recipe-maker spec-v6.md
- id: s2
  resource: ../DA-044-recipe-maker/spec-v5.md
  title: DA-044-recipe-maker spec-v5.md
- id: s1
  resource: ../DA-044-recipe-maker/spec-v4.md
  title: DA-044-recipe-maker spec-v4.md
tags:
- 레시피
- 레시피 만들기
- 레시피 시험
- 웹 레시피 탭
- 문서 템플릿
- 비슷한 문서 올리기
- 양식
- 양식 미리보기
- 템플릿 추천
- 템플릿 목록
- 말로 템플릿 부르기
- template index
- template preview
- 워드 양식
- docx template
- document template
- 자동 생성
- 합격 기준
- 승인
- 문서 초안
- recipe maker
- recipe test
- acceptance criteria
- self-repair
---

# 언제 읽나

* 말로 레시피를 만드는 기능을 만들거나 고칠 때
* 레시피가 맞는지 시험하는 방법과 합격 기준을 볼 때
* 웹 화면의 [레시피] 탭(만들어지는 과정 보기 · 직접 해 보기 · 저장)을 고칠 때
* 문서 템플릿이나 비슷한 문서에서 항목 구성을 뽑는 방법을 볼 때
* AI가 만든 것을 AI가 채점하게 할지 정할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `deepagent recipe make · test` · chat `/recipe make · test` | CLI 명령 | `packages/da_app/da_app/recipe_make_cli.py` |
| `criteria · write · trial · judge · flow · record` | 만들기 부품 | `packages/da_app/da_app/recipes/maker/` |
| [레시피] 탭 · `RecipeDesk` · `/api/recipe-maker` | 웹 화면 | `packages/da_app/da_app/web/recipe_desk.py`, `static/recipe.js` |
| `find_templates` · `with_template` · `/api/recipe-template` | 쓸 때 템플릿 붙이기 | `packages/da_app/da_app/recipes/run_template.py`, `web/run_template.py`, `static/run_template.js` |
| `draw_form` · `look_pptx · look_docx · look_hwpx` · `form_look.js` · `/api/recipe-template/look` | 양식 미리보기 | `packages/da_tool_document/da_tool_document/form_look.py`, `static/form_look.js` |
| `TemplateFinder` · `is_asking_template` | 말로 부른 템플릿 찾기 · 추천 | `packages/da_app/da_app/recipes/named_template.py` |
| `read_template_index` · 양식 폴더의 `index.md` | 템플릿 목록(사람이 적음) | `packages/da_app/da_app/recipes/template_index.py` |
| `RecipeMatcher` | 질문과 비슷한 레시피 찾기 | `packages/da_app/da_app/recipes/match.py` |
| `examples` · `index.md` · `update_index` | 부르는 말 · 레시피 목록 | `SKILL.md` 머리말, `packages/da_app/da_app/recipes/index_file.py` |
| `template` · `form_maker` · `--template` | 템플릿 부품 · 옵션 | `packages/da_app/da_app/recipes/maker/` |
| `DocxTemplate` | 워드 양식 채우기 | `packages/da_tool_document/da_tool_document/docx_template.py` |
| `FormSource` | 채워진 한글 · 워드 문서를 칸이 있는 양식으로 | `packages/da_tool_document/da_tool_document/form_source.py` |
| `read_blank_form` · `FormLayout` | 표로 된 빈 양식의 칸 찾기 · 채우기 | `recipes/maker/blank_form.py`, `packages/da_tool_document/da_tool_document/form_layout.py` |
| `구성.yaml` | 내 템플릿 | `~/deepagent/템플릿/<이름>/` |
| `시험기준.yaml` · `시험결과.json` | 레시피 폴더의 파일 | `~/deepagent/레시피/<이름>/` |
| `[recipes.make]` | 설정 | `config/config.toml` |

# 핵심 결정

* 웹의 기본 화면은 말 한 줄 → 만드는 방법 → 저장이다. 시험은 하고 싶을 때만 하고, 안 한 것은 '시험 안 함' 으로 보인다. 해 본 것이 떨어지면 고치기 전에는 저장할 수 없다.
* 채팅에 레시피 · 템플릿을 고르는 칸을 두지 않는다. 말로 부른 템플릿이 하나로 정해지면 묻지 않고 쓰고, 여럿이거나 못 찾으면 고르게 한다. 이름은 소리로도 견준다.
* 템플릿 목록(양식 폴더의 `index.md`)은 사람이 적는다. 프로그램은 새 줄과 형식 칸만 맞춘다. 레시피의 `index.md` 와 반대다.
* 템플릿은 쓸 때마다 이번 실행에만 붙는다. 이름을 부르지 않으면 등록된 템플릿 · 양식 폴더(`[recipes].form_dirs`) · 볼 수 있는 색인 문서에서 이름이 맞는 것을 찾아 구성을 보이고 쓸지 묻고, 허락해야 쓴다.
* 양식을 고르면 오른쪽 칸에 생김새를 그린다(.pptx · .docx · .hwpx). 워드 · 한글을 띄우지 않고 파일을 직접 읽어 그리므로 글꼴 · 줄 나눔은 실제와 조금 다를 수 있다.
* 채팅 질문과 맞는 레시피가 문서 · 그림을 저장하는 것 하나면 바로 시작하고(저장 앞 승인은 그대로), 읽기만 하거나 화면 · 프로그램을 움직이는 것이면 쓸지 묻는다. 부르는 말은 레시피의 `examples` 에만 두고 코드에는 말투 규칙만 둔다.
* `index.md` 는 `SKILL.md` 들을 모아 프로그램이 만드는 보기용 목록이다. 권할 때는 `SKILL.md` 를 바로 읽는다.
* `fill-blanks: true` 레시피는 글로 쓰는 칸을 알아서 채우고, 사실을 적는 칸은 [확인 필요] 로 남긴다.
* 합격은 코드가 정한다. 만든 모델과 채점하는 모델이 같으므로 AI 의견은 참고로만 보인다.
* 합격 기준은 정해 둔 종류에서만 고르고, 사용자가 확인한 뒤 잠근다. 고칠 때는 단계 글만 바꾼다.
* 시험은 처음 것까지 3번. 고칠 때 보여 주지 않은 표본으로 마지막 확인을 한다.
* 시험은 실제 실행과 같은 길로 돌리고 저장 폴더만 임시 폴더로 바꾼다. 그 폴더에 쓰는 create_document 만 프로그램이 승인한다.
* 고치는 모델에게 문서 글을 주지 않는다. 문서 속 지시가 레시피에 남지 않게.
* 등록은 사용자가 승인한 뒤 새 파일로만. 등록한 레시피도 저장할 때마다 승인을 묻는다.
* 웹은 대화 속 카드가 아니라 따로 탭이다. 상태는 서버가 들고 있어 새로 고쳐도 이어진다. 터미널과 같은 흐름 코드를 쓴다.
* [자세히 만들기]의 [저장] 은 지금 글이 합격한 글과 같을 때만 된다. 서버가 저장 직전에 지문으로 다시 확인한다.
* 템플릿은 고르기 · 올리기 · 위치 · 직접 적기, 그리고 없음. 항목 이름 · 순서 · 표 머리줄만 가져오고 옛 문서의 내용은 가져오지 않는다.
* 서식까지 그대로 채우는 것은 `{{칸}}` 이 표시된 한글(.hwpx) · 워드(.docx) 양식. 초안은 양식과 같은 형식으로만 나온다. PDF · 옛 한글 · 옛 워드는 항목 구성만.
* 쓸 때 붙인 한글 · 워드가 표로 된 빈 양식이면 이름표에 딸린 빈칸을 찾아 채운다. 모르는 칸은 원래 모양으로 비운다.
* 워드 양식은 원래 XML 에서 칸 자리만 바꾼다. 매크로가 든 파일은 받지 않는다.
* 묻고 답하기만 하는 요청은 레시피보다 그냥 묻기를 권한다(DA-013 측정에서 레시피의 정답률이 더 낮았음).
* 1단계는 문서 레시피만. 화면 · 프로그램 레시피와 문서중앙화 저장은 2단계.

# 문서

* [spec-v7](<../DA-044-recipe-maker/spec-v7.md>) - 말로 템플릿 부르기, 고르는 칸 없애기, 템플릿 목록과 추천
* [spec-v6](<../DA-044-recipe-maker/spec-v6.md>) - 양식 미리보기와 그 상태 · 결과
* [spec-v5](<../DA-044-recipe-maker/spec-v5.md>) - 한 줄로 만들기, 쓸 때 템플릿 붙이기, 그 상태와 결과
* [spec-v4](<../DA-044-recipe-maker/spec-v4.md>) - 무엇을 왜 만드는지, 의견 검토, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan-v4](<../DA-044-recipe-maker/plan-v4.md>) - 흐름 · 판정 함수 · 웹 길 · 고치는 곳
* [tasks-v4](<../DA-044-recipe-maker/tasks-v4.md>) - 작업 목록
* [1판](<../DA-044-recipe-maker/spec.md>) · [2판](<../DA-044-recipe-maker/spec-v2.md>) · [3판](<../DA-044-recipe-maker/spec-v3.md>) - 웹 화면 · 템플릿 · 워드 양식이 차례로 들어가기 전 판

# 관련 스펙

* [DA-010 웹 화면](<DA-010-local-web-chat.md>) · [DA-027 상품 비교](<DA-027-product-compare.md>) - 웹 화면의 바탕과 같은 방식의 탭
* [DA-013 업무 레시피 저장 · 재실행](<DA-013-work-recipes.md>) - 레시피 형식과 도구 제한
* [DA-022 인용 내용 검사](<DA-022-citation-content-check.md>) - 값이 근거에 있는지 보는 부품
* [DA-009 한글(HWPX) · 엑셀(XLSX) 문서로 저장하기](<DA-009-hwpx-create.md>) - 양식의 칸 채우기
* [DA-026 화면 레시피](<DA-026-web-form-recipe.md>) · [DA-029 프로그램 레시피](<DA-029-app-recipe.md>) - 2단계 대상
