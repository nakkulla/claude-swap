---
id: 'claude-swap-8y4'
title: '공용 활성 계정 조회 중 전환 잠금의 소유'
date: '2026-12-15'
summary: '외부 소비자의 공용 활성 행 확인은 cswap active가 전환 잠금을 직접 쥐는 읽기 전용 계약으로 하고 소비자는 잠금 파일·sequence.json을 다루지 않는다'
status: 'accepted'
spec: 'docs/superpowers/specs/2026-12-14-readonly-active-row-query-design.md'
bead: 'claude-swap-8y4'
---

# 공용 활성 계정 조회 중 전환 잠금의 소유

## Context

Hermes는 요청을 보내기 전에 공용 Claude 계정과 cswap의 활성 행이 일치하는지 확인한다.
`cswap list --json`은 이때 다른 계정의 인증까지 갱신할 수 있다. Hermes가 직접 잠근 파일을
cswap에 넘기면 잠금 방식과 저장 경로를 계속 알아야 한다. 두 번 따로 조회하면 그 사이에
계정이 바뀔 수 있다.

## Decision

`cswap active --json`이 전환 잠금을 잡고 기본 프로필의 로그인 정보와 목록을 대조한다.
소비자는 첫 응답을 받은 뒤 같은 프로세스에 `check`를 보내 최초 신원을 재확인하고,
작업이 끝나면 입력을 닫는다. 잠금과 종료 조건은 `src/claude_swap/locking.py`와
`src/claude_swap/cli.py`가, 활성 행 판정은 `src/claude_swap/switcher.py`가 정한다.

## Consequences

소비자는 `.lock`과 `sequence.json`을 직접 열지 않는다. 잠금을 유지하는 동안 다른 전환은
대기하다 실패할 수 있으므로 소비자는 작업이 끝나는 즉시 입력을 닫아야 한다.
실제 자격이 해당 계정에 속하는지는 소비자가 별도로 확인한다. 이 결정을 되돌리려면
cswap 명령과 이 계약을 사용하는 dotfiles의 Hermes 계정 확인 경로를 함께 바꿔야 한다.
