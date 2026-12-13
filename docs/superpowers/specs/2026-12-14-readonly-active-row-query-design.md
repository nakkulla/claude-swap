---
scope:
  - src/claude_swap/cli.py
  - src/claude_swap/switcher.py
  - src/claude_swap/json_output.py
  - tests/
---

# 갱신 없는 공용 활성 행 조회 `cswap active` (claude-swap-8y4)

## 1. 배경

dotfiles-00ayg에서 Hermes는 Claude 요청 직전에 공용 CLI의 활성 계정이 cswap 활성 행과 같은지 확인한다. 원래 설계는 `cswap list --json`을 쓰는 것이었다. 하지만 이 명령은 사용량을 모으면서 만료된 비활성 계정의 토큰까지 갱신할 수 있다. 그래서 Hermes는 지금 cswap 내부의 `.lock`을 직접 잠그고, `sequence.json`을 직접 읽어 활성 행을 재구성한다(dotfiles PR #838의 스펙 이탈 2). 이 방식은 cswap의 내부 저장 형식과 경로가 바뀌면 깨진다. 이 작업은 인증·사용량을 건드리지 않는 공식 조회 명령을 cswap에 추가한다.

## 2. 검증된 전제

- `list_accounts`의 JSON 경로는 `_build_accounts_info` 뒤에 `_collect_usage_entries`를 부른다 — src/claude_swap/switcher.py:5818-5822
- 비활성 계정의 사용량을 가져올 때 `refresh_via=self.consume_backup_grant`로 백업 토큰을 갱신할 수 있다. 활성 계정은 `_fetch_active_usage`를 거쳐 만료 토큰을 갱신한다 — src/claude_swap/switcher.py:5159-5163, switcher.py:5081-5082, switcher.py:4325-4329
- `--status --json`도 `_active_account_usage`를 거쳐 같은 수집기로 활성 계정의 사용량을 가져온다 — src/claude_swap/switcher.py:5910, switcher.py:5937
- `_build_accounts_info`는 모든 슬롯의 자격을 읽는다(활성은 실제 저장소, 나머지는 백업). 따라서 기존 목록·상태 페이로드 생성기는 재사용할 수 없다 — src/claude_swap/switcher.py:4278-4316
- `_get_sequence_data_migrated`는 조직 필드가 빠진 행이 있으면 `_migrate_org_fields`로 `sequence.json`을 다시 쓴다 — src/claude_swap/switcher.py:3450-3462
- `ClaudeAccountSwitcher` 생성자는 이전 백업 폴더 이관, 로그 설정, `run_migrations`를 실행한다 — src/claude_swap/switcher.py:320, switcher.py:331, switcher.py:387
- 활성 슬롯은 실제 설정(`get_global_config_path`)의 `oauthAccount`(email, organizationUuid)와 같은 첫 행이다. 여러 행이 맞아도 구분하지 않고, uuid도 비교하지 않는다 — src/claude_swap/switcher.py:3118-3127, switcher.py:4288-4295
- 목록 JSON의 `activeAccountNumber`도 위의 실제 신원 대조로 정한다. 기록값 `sequence.json.activeAccountNumber`는 쓰지 않는다 — src/claude_swap/switcher.py:5746-5777
- 전환은 `FileLock(self.lock_file)`과 Claude 자격·설정 잠금을 함께 잡는다. 이 잠금 안에서 자격과 설정을 차례로 쓴다 — src/claude_swap/switcher.py:7065
- `FileLock`은 재진입할 수 없는 배타 `flock`이다. 획득할 때 폴더를 만들고 잠금 파일을 `"w"`로 연다. 기본 대기 시간은 10초다 — src/claude_swap/locking.py:22-58
- `get_global_config_path`는 `CLAUDE_CONFIG_DIR`을 따르고, `get_default_global_config_path`는 따르지 않는다 — src/claude_swap/paths.py:42-53, paths.py:66-77
- 백업 루트는 Linux/WSL에서는 XDG 경로이고, 그 밖에서는 `~/.claude-swap-backup`이다 — src/claude_swap/paths.py:90-108
- `session`·`login`은 주 파서보다 먼저 분기한다. 업데이트 확인은 주 파서 경로의 끝에서만 돈다 — src/claude_swap/cli.py:1251-1258, cli.py:1776-1783
- 스크립트용 실패 줄은 `command_failure`의 `{schemaVersion, ok:false, error, message}`이다. 한 줄 출력은 `_print_json_line`이 한다 — src/claude_swap/json_output.py:376-383, cli.py:312-317
- 소비자 Hermes는 지금 `.lock`에 `LOCK_EX`를 잡은 채로 다음을 차례로 한다: `sequence.json` 활성 행 대조(이메일·조직·uuid), `claude auth status`, 전송 직전 재대조. 카탈로그 조회는 최대 40초 동안 이 잠금 안에서 돈다 — dotfiles `src/hermes/model-provider-guard/directsdk-identity.patch` @e396e8b92c7b53ed610cd97ed920d89d05c0e201 (`public_identity`·`public_cli`·`discover_account_catalog`)

## 3. 목표와 비목표

목표

1. `cswap active --json`은 공용(기본 프로필) 활성 행의 슬롯 번호, 계정 UUID, 조직 UUID를 한 줄 JSON으로 낸다. 토큰 갱신, 사용량 조회, 자격 저장소 읽기, 네트워크, cswap·Claude 저장 파일 쓰기는 하지 않는다.
2. 조회하는 동안 cswap이 전환 잠금을 직접 잡는다. `--hold`를 주면 소비자가 끝을 알릴 때까지 잠금을 유지하고, 그 사이 재확인 요청에 답한다. 소비자는 잠금 파일과 `sequence.json`을 다루지 않아도 된다.
3. 후보가 없거나 여럿일 때, 신원이 맞지 않거나 비었을 때, 잠금 중일 때를 고정된 오류 코드로 구분한다.

비목표:
- Hermes를 새 명령으로 바꾸는 소비자 쪽 적용 — dotfiles 소유(출처 dotfiles-00ayg)
- 기존 `list`·`status`·`switch`의 동작과 출력은 바꾸지 않는다.
- 실제 자격이 그 계정 것인지 확인하는 일(`claude auth status` 대조)은 소비자가 맡는다. 이 명령은 자격을 읽지 않는다.

## 4. 설계

### 4.1 명령과 옵션

`cswap active [--json] [--wait SECONDS] [--hold [--hold-timeout SECONDS]]`

- `session`·`login`과 같이 주 파서보다 먼저 분기한다. 그래서 업데이트 확인과 주 파서 부수 효과가 돌지 않는다.
- `--wait`: 잠금을 기다리는 최대 시간이다. 기본값은 0(즉시 판정), 상한은 60이다.
- `--hold`: `--json`이 필요하다. 없으면 사용법 오류로 종료 코드 2를 낸다. `--hold-timeout` 기본값은 60, 상한은 300이다. 기본값을 60으로 둔 이유는 소비자의 카탈로그 조회 창이 40초이기 때문이다.
- `--json`이 없으면 사람이 읽는 한 줄(`Account-<N>` 또는 오류 문장)을 낸다. 이메일은 쓰지 않는다.

### 4.2 판정 순서 (한 번의 확인)

1. 환경: `CLAUDE_CONFIG_DIR`이 비어 있지 않고 그 실제 경로가 `~/.claude`가 아니면 `environment`로 실패한다. 결정: 기본 프로필만 공용 활성으로 본다 — 세션 프로필의 독립 로그인 계열은 공용 계정이 아니다(ADR 0001).
2. 잠금: 백업 루트가 없으면 `no_roster`로 실패한다. 결정: 폴더는 만들지 않는다. 그다음 전환과 같은 `FileLock(<백업 루트>/.lock)`을 `--wait`를 대기 시간으로 삼아 잡는다(플랫폼별 잠금 방식도 같다). 잡지 못하면 `busy`로 실패한다. 이 과정에서 잠금 파일 `.lock`이 생기거나 비워지는 것은 쓰기 금지의 유일한 예외다.
3. 실제 신원: 잠금 안에서 기본 설정(`get_default_global_config_path`)의 `oauthAccount`를 한 번 읽는다. 파일이 없거나 깨졌거나 email이 없으면 `no_live_login`, `accountUuid`가 없으면 `identity_incomplete`로 실패한다.
4. 목록: `sequence.json`을 마이그레이션 없이 엄격하게 읽는다. 없으면 `no_roster`, 깨졌으면 `roster_unreadable`로 실패한다.
5. 후보: `accounts`에서 email이 같고 `organizationUuid`(없으면 "")가 같은 행을 모두 고른다. 실제 email과 같은데 `organizationUuid` 키가 없는 행이 있으면 `identity_incomplete`로 실패한다. 후보가 0개면 `unmanaged`, 2개 이상이면 `ambiguous`로 실패한다.
6. 유일 후보의 `uuid`가 비었으면 `identity_incomplete`, 실제 `accountUuid`와 다르면 `identity_mismatch`로 실패한다.
7. 성공 시 `activeAccountNumber` 기록값은 판정에 쓰지 않는다. 목록 JSON의 기준과 같다.

결정: 새 경로는 `ClaudeAccountSwitcher`를 만들지 않는다 — 생성자의 이관·마이그레이션이 저장소에 쓴다. 경로 계산은 `paths`의 기존 함수를 쓴다.

### 4.3 출력

- 성공: `{"schemaVersion":1,"ok":true,"active":{"number":N,"accountUuid":"…","organizationUuid":"…","isOrganization":bool,"kind":"oauth"|"api_key"}}`. `kind`가 없는 행은 `oauth`로 낸다.
- 실패: `command_failure(code, message)`. 코드는 `environment`·`busy`·`no_roster`·`roster_unreadable`·`no_live_login`·`unmanaged`·`ambiguous`·`identity_incomplete`·`identity_mismatch`·`hold_expired`·`protocol_error`이다. 종료 코드는 1이다.
- 결정: 출력과 메시지에는 이메일, 별칭, 토큰, 자격 경로를 넣지 않는다 — 소비자는 UUID로 대조하고, 메시지는 슬롯 번호만 쓴다.
- 표준 출력에는 JSON 줄만 쓴다. 한 줄은 들여쓰기 없는 JSON 하나다. `SCHEMA_VERSION`은 올리지 않는다(새 페이로드 추가일 뿐 기존 모양 변경이 아니다).

### 4.4 잠금 유지 프로토콜 (`--hold`)

1. 4.2를 수행한다. 실패하면 실패 줄을 내고 잠금을 풀고 종료 코드 1로 끝낸다.
2. 성공하면 성공 줄을 낸다. 잠금은 계속 쥔다.
3. 표준 입력을 한 줄씩 읽는다.
   - `check`: 같은 잠금 안에서 4.2의 3–6을 다시 하고 결과 줄을 낸다. 실패면 잠금을 풀고 종료 코드 1로 끝낸다.
   - EOF(소비자가 입력을 닫거나 죽음): 잠금을 풀고 종료 코드 0으로 끝낸다.
   - 그 밖의 줄: `protocol_error`로 실패한다.
4. `--hold-timeout`이 지나면 `hold_expired`를 내고 잠금을 풀고 종료 코드 1로 끝낸다. 소비자는 실패 줄이나 프로세스 종료를 잠금 해제로 본다.
5. SIGINT·SIGTERM·SIGHUP을 받으면 그대로 종료한다. `flock`은 프로세스가 끝나면 풀리고, 지울 임시 파일은 없다.

소비자가 `.lock`을 직접 잡은 채로 이 명령을 부르면 `busy`가 된다. 교착은 생기지 않는다. 잠금을 유지하는 동안 cswap 전환·자동 전환은 `FileLock` 대기(10초)를 넘기면 기존처럼 잠금 오류로 실패한다. 이 대기의 상한은 `--hold-timeout`이다.

## 5. 수용 기준과 시험

모든 시험은 autouse 가짜 Keychain과 real-store guard 위에서 돈다. 잠금 유지는 표준 입출력을 주입한 프로세스 안 시험으로 확인한다(`flock`은 열린 파일 단위라 같은 프로세스의 다른 열기와도 충돌한다). 새 시험은 모두 명령이 없어서 구현 전에 실패한다.

| 기준 | 시험 (예: `tests/test_cli.py`·`tests/test_switcher.py`·`tests/test_json_output.py`) |
| --- | --- |
| 유일 후보면 성공 줄의 필드와 값이 맞고, 출력·오류 출력에 이메일이 없다 | `test_active_json_success_fields_without_email` |
| 부수 효과가 없다: 백업 루트의 `.lock` 밖 파일(`sequence.json`·`configs/`·`credentials/`·`cache/`·로그)과 기본 설정 파일의 바이트·목록이 그대로이고, 자격 저장소 읽기 0회, 네트워크(oauth 호출 대체) 0회, 백업 루트가 없을 때 폴더를 만들지 않는다 | `test_active_has_no_side_effects`, `test_active_does_not_create_backup_root` |
| 각 실패 코드가 정해진 조건에서 나온다: environment, no_roster, roster_unreadable, no_live_login, unmanaged, ambiguous, identity_incomplete(행 uuid 없음·실제 accountUuid 없음·조직 키 없음), identity_mismatch | `test_active_failure_codes` (매개변수화) |
| 다른 열기가 잠금을 쥐면 `--wait 0`에서 `busy`가 나고, `--wait` 안에 풀리면 성공한다 | `test_active_busy_and_wait` |
| `--hold` 동안 `FileLock(lock_file)` 획득이 실패하고, `check`에 같은 줄로 답하며, EOF 뒤에는 종료 코드 0을 내고 잠금이 풀린다 | `test_active_hold_holds_until_eof` |
| 잠금 유지 중 기본 설정의 신원이 바뀌면 `check`가 실패 줄을 내고 잠금을 푼다 | `test_active_hold_recheck_detects_login_change` |
| `--hold-timeout`이 지나면 `hold_expired`를 내고 잠금을 푼다. 알 수 없는 줄은 `protocol_error`다 | `test_active_hold_timeout_and_protocol_error` |
| `--hold`에 `--json`이 없으면 종료 코드 2를 낸다 | `test_active_hold_requires_json` |
| 기존 목록·상태·전환 동작 보존 (보존 검사) | `uv run pytest` 전체 |

## 6. 착지 뒤 확인

1. Worker가 머지 뒤 `repo-ops/script/deploy`로 설치본을 갱신한다. 확인: 그 스크립트의 기존 읽기 확인이 통과한다.
2. Worker의 마무리 단계가 설치본에서 `cswap active --help`의 종료 코드 0을 확인한다. 이어서 `cswap active --json`을 한 번(읽기 전용, `--wait 0`) 실행해, 마지막 줄이 4.3의 성공 줄이나 정의된 실패 코드 하나인지, 이메일이 없는지 확인한다.
3. 중단되었다면 2단계의 `cswap active --help`부터 다시 한다.

## 7. 경계·후속

- 관찰: Hermes 소비자 전환 — 이 계약이 착지한 뒤 dotfiles가 별도 작업으로 `sequence.json`·`.lock` 직접 접근을 `cswap active --json --hold`로 바꾼다. Bead 설명이 소비자 적용을 dotfiles 몫으로 정했다.

## 결정 (ADR 후보)

- 전제: ADR 0001 — 공용 활성은 기본 프로필만 보며, 독립 로그인 세션 프로필의 계열은 읽지 않는다.
- 외부 소비자의 공용 활성 행 확인은 `cswap active`가 전환 잠금을 직접 쥐는 읽기 전용 계약으로만 하고, 소비자는 cswap의 잠금 파일과 `sequence.json`을 다루지 않는다. ① 되돌리려면 dotfiles Hermes의 계정 확인 경로를 함께 바꿔야 한다. ② 장수 하위 프로세스가 잠금을 쥐는 형태는 맥락 없이 보면 의외다. ③ 대안으로 소비자가 잡은 잠금의 파일 서술자를 넘기는 방식(구현이 가장 작음)과 1회 조회 뒤 재조회하는 방식을 검토했다. 앞의 것은 소비자가 잠금 위치와 방식에 계속 의존해 졌고, 뒤의 것은 조회와 전송 사이에 전환이 끼어들어 졌다. ④ 두 저장소에 걸친 근거라 코드 한 곳에 둘 수 없다. `summary`: "외부 소비자의 공용 활성 행 확인은 cswap active가 전환 잠금을 직접 쥐는 읽기 전용 계약으로 하고 소비자는 잠금 파일·sequence.json을 다루지 않는다" → ADR
- 출력에서 이메일·별칭·토큰을 빼는 선택 — 필드 구성은 기본 제외(키 이름·표시 형식)에 들고, 필드를 더하면 되돌릴 수 있다 → ADR 아님
