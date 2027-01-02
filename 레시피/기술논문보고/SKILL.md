---
name: 기술논문보고
description: AI 에이전트 논문과 기술 글을 찾아 한국어 보고서와 음성으로 저장 (주제와 볼 곳이 미리 적힌 본보기)
examples: 에이전트 논문 보고해줘, 매일 에이전트 논문, 기술 논문 정리해줘, 기술 소식 정리해줘
kind: research
topics:
  - {name: 논문, keywords: [AI agent, agent memory], range: sites, sites: ["arxiv:cs.AI", "hf_papers"], pick: 5}
  - {name: 기술 글, keywords: [AI agent], range: sites, sites: ["hn", "긱뉴스"], pick: 3}
outputs: html, audio
audio-minutes: 3
---
사내 업무용 에이전트를 만드는 개발자에게 쓸모 있는 것을 고른다.
새 방법과 재어 본 결과가 있는 글을 먼저 본다.
