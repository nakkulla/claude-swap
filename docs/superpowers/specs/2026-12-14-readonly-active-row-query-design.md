---
scope:
  - src/claude_swap/cli.py
  - src/claude_swap/switcher.py
  - src/claude_swap/locking.py
  - src/claude_swap/json_output.py
  - repo-ops/script/deploy
  - tests/
---

# 갱신 없는 공용 활성 행 조회 `cswap active` (claude-swap-8y4)

## 1. 배경

dotfiles-00ayg에서 Hermes는 Claude 요청 직전에 공용 CLI의 활성 계정이 cswap 활성 행과 같은지 확인한다. 원래 설계는 `cswap list --json`을 쓰는 것이었다. 하지만 이 명령은 사용량을 모으면서 만료된 비활성 계정의 토큰까지 갱신할 수 있다. 그래서 Hermes는 지금 cswap 내부의 `.lock`을 직접 잠그고, `sequence.json`을 직접 읽어 활성 행을 재구성한다(dotfiles PR #838의 스펙 이탈 2). 이 방식은 cswap의 내부 저장 형식과 경로가 바뀌면 깨진다. 이 작업은 인증·사용량을 건드리지 않는 공식 조회 명령을 cswap에 추가한다.

## 2. 검증된 전제

- `list_accounts`의 JSON 경로는 `_build_accounts_info` 뒤에 `_collect_usage_entries`를 부른다 — src/claude_swap/switcher.py:5821-5822
- 비활성 계정의 사용량을 가져올 때 `refresh_via=self.consume_backup_grant`로 백업 토큰을 갱신할 수 있다. 활성 계정은 `_fetch_active_usage`를 거쳐 만료 토큰을 갱신한다 — src/claude_swap/switcher.py:5159-5163, switcher.py:5081-5082, switcher.py:4325-4329
- `--status --json`도 `_active_account_usage`를 거쳐 같은 수집기로 활성 계정의 사용량을 가져온다 — src/claude_swap/switcher.py:5910, switcher.py:5937
- `_build_accounts_info`는 `sequence` 순서로 행을 돌며 모든 슬롯의 자격을 읽는다(활성은 실제 저장소, 나머지는 백업). 따라서 기존 목록·상태 페이로드 생성기는 재사용할 수 없다 — src/claude_swap/switcher.py:4278-4316, switcher.py:4300-4306
- `_get_sequence_data_migrated`는 조직 필드가 빠진 행이 있으면 `_migrate_org_fields`로 `sequence.json`을 다시 쓴다 — src/claude_swap/switcher.py:3450-3462
- 엄격 읽기(`_read_json(strict=True)`)는 최상위가 객체인지까지만 검사한다 — src/claude_swap/switcher.py:467-497
- `ClaudeAccountSwitcher` 생성자는 이전 백업 폴더 이관, 로그 설정, `run_migrations`를 실행한다 — src/claude_swap/switcher.py:320, switcher.py:331, switcher.py:387
- 활성 슬롯은 실제 설정(`get_global_config_path`)의 `oauthAccount`(email, organizationUuid)와 같은 첫 행이다. 여러 행이 맞아도 구분하지 않고, uuid도 비교하지 않는다 — src/claude_swap/switcher.py:3118-3127, switcher.py:4288-4295
- 목록 JSON의 `activeAccountNumber`도 위의 실제 신원 대조로 정한다. 기록값 `sequence.json.activeAccountNumber`는 쓰지 않는다 — src/claude_swap/switcher.py:5746-5777
- 전환은 `FileLock(self.lock_file)`과 Claude 자격·설정 잠금을 함께 잡는다. 이 잠금 안에서 자격과 설정을 차례로 쓴다 — src/claude_swap/switcher.py:7065
- `FileLock.acquire`는 부모 폴더를 만들고 잠금 파일을 `"w"`로 연다(링크를 따라가고 내용을 비운다). 이어 POSIX에서는 `flock`, Windows에서는 `msvcrt.locking`으로 배타 잠금을 잡는다. 재진입할 수 없고, 기본 대기는 10초다 — src/claude_swap/locking.py:22-58
- 백업 폴더 이관은 대상에 `cache`·로그 밖의 항목이 있으면 실제 데이터로 보고 거부한다 — src/claude_swap/paths.py:112-131
- `purge`는 백업 루트를 통째로 지운다 — src/claude_swap/switcher.py:7686-7696
- `get_global_config_path`는 `CLAUDE_CONFIG_DIR`을 따르고(`<dir>/.claude.json`), `get_default_global_config_path`는 따르지 않는다(`~/.claude.json`) — src/claude_swap/paths.py:42-53, paths.py:66-77
- 백업 루트는 Linux/WSL에서는 XDG 경로이고, 그 밖에서는 `~/.claude-swap-backup`이다 — src/claude_swap/paths.py:90-108
- `main`은 분기 전에 `load_ui_settings`로 테마를 읽는다. 이 함수는 잘못된 테마 값을 경고에 그대로 넣는다. `session`·`login` 분기는 그 뒤에 있다 — src/claude_swap/cli.py:1233-1255, settings.py:234-247
- 업데이트 확인은 주 파서 경로의 끝에서만 돈다 — src/claude_swap/cli.py:1776-1783
- 주 파서의 `--hold`는 값을 요구하므로, 지금도 `cswap active --hold`는 사용법 오류가 된다 — src/claude_swap/cli.py:1568, 실행 기록: 이 세션에서 설치본에 우연히 실행되어 `argument --hold: expected one argument`를 냈다
- 스크립트용 실패 줄은 `command_failure`의 `{schemaVersion, ok:false, error, message}`이다. 기존 `_run_scripted`는 예외 원문을 메시지에 넣는다 — src/claude_swap/json_output.py:376-383, cli.py:334-345
- `SIGHUP`은 Windows에 없어서 기존 코드도 있을 때만 건다 — src/claude_swap/session.py:717
- `[deploy]`가 선언되어 있고, 배포 스크립트는 설치 뒤 `cswap session --help`와 설치 출처만 읽어 확인한다 — repo-ops/config.toml, repo-ops/script/deploy:66-90
- 소비자 Hermes는 지금 `.lock`에 `LOCK_EX`를 잡은 채로 다음을 차례로 한다: `sequence`의 행 대조, `claude auth status`(8초 제한), 카탈로그 조회(기본 40초 제한), 전송 직전 최초 신원과의 재대조, 잠금 파일 동일성 확인 — dotfiles `src/hermes/model-provider-guard/directsdk-identity.patch` @e396e8b92c7b53ed610cd97ed920d89d05c0e201 (`public_identity`·`public_cli`·`discover_account_catalog`)

## 3. 목표와 비목표

목표

1. `cswap active --json`은 공용(기본 프로필) 활성 행의 슬롯 번호, 계정 UUID, 조직 UUID를 한 줄 JSON으로 낸다. 토큰 갱신, 사용량 조회, 자격 저장소 읽기, 네트워크, cswap·Claude 저장 파일 쓰기는 하지 않는다.
2. 조회하는 동안 cswap이 전환 잠금을 직접 쥐고, 소비자가 끝을 알릴 때까지 유지한다. 그 사이 재확인 요청에 답한다. 소비자는 잠금 파일과 `sequence.json`을 다루지 않아도 된다.
3. 후보가 없거나 여럿일 때, 신원이 맞지 않거나 비었을 때, 잠금 중일 때를 고정된 오류 코드로 구분한다.

비목표:
- Hermes를 새 명령으로 바꾸는 소비자 쪽 적용 — dotfiles 소유(출처 dotfiles-00ayg)
- 기존 `list`·`status`·`switch`의 동작과 출력은 바꾸지 않는다.
- 실제 자격이 그 계정 것인지 확인하는 일(`claude auth status` 대조)은 소비자가 맡는다. 이 명령은 자격을 읽지 않는다.

## 4. 설계

### 4.1 명령과 옵션

`cswap active --json [--wait SECONDS] [--hold-timeout SECONDS]`

- 결정: 계약은 잠금 유지 프로토콜(4.4) 하나뿐이다. 단발 확인이 필요하면 첫 줄을 받은 뒤 입력을 닫는다(예: 표준 입력을 `/dev/null`로 준다) — 사용자가 고른 잠금 유지 방식 밖의 별도 모드를 만들지 않는다.
- `--json`은 필수다. 없으면 `active` 전용 파서가 `--json is required` 문구로 종료 코드 2를 낸다. 사람용 출력은 없다.
- `--wait`: 잠금을 기다리는 시간이다. 유한한 0–60초이고 기본값은 0이다.
- `--hold-timeout`: 잠금을 잡은 시점부터 잠금을 유지하는 상한이다. 유한한 0 초과 300초 이하이고 기본값은 60이다. 소비자는 잠금 안에서 할 일 전체(계정 확인·카탈로그 조회 등)의 시간을 기준으로 값을 고른다. 범위 밖 값이나 숫자가 아닌 값(`nan`·`inf` 포함)은 종료 코드 2다.
- 분기 위치: 결정: `main`에서 테마·설정을 읽기 전에 `active`를 분기한다 — 설정 값이 경고로 출력되는 경로와 업데이트 확인을 피한다.

### 4.2 판정 (한 번의 확인)

1. 환경: `CLAUDE_CONFIG_DIR`이 비어 있지 않고, `get_global_config_path()`의 실제 경로가 `get_default_global_config_path()`의 실제 경로와 다르면 `environment`로 실패한다. 결정: 기본 프로필만 공용 활성으로 본다 — 세션 프로필의 독립 로그인 계열은 공용 계정이 아니다(ADR 0001).
2. 목록 존재: 백업 루트나 `sequence.json`이 없으면 `no_roster`로 실패한다. 결정: 이때 폴더도 `.lock`도 만들지 않는다 — 빈 루트에 `.lock`이 생기면 이후 백업 폴더 이관이 실제 데이터로 오인해 거부된다.
3. 잠금: 백업 루트의 `.lock`(전환의 `FileLock`과 같은 파일)을 링크를 따라가지 않고 비우지도 않고 연다. 없으면 링크를 따라가지 않는 배타 생성(0600)으로 만든다. 폴더는 만들지 않는다. 열 수 없거나 링크이면 `lock_unavailable`로 실패한다. 배타 잠금은 `FileLock`과 같은 플랫폼별 방식(POSIX `flock`, Windows `msvcrt.locking`)으로 `--wait` 안에서 비차단 재시도한다. 잡지 못하면 `busy`로 실패한다. 잡은 뒤 열린 파일과 현재 경로의 파일이 같은지(같은 장치·inode) 확인하고, 다르거나 없으면 `lock_replaced`로 실패한다. 예: `locking.py`에 링크·자르기·폴더 생성이 없는 열기 도우미를 두고, 플랫폼별 잠금 호출은 `FileLock`과 공유한다.
4. 실제 신원: 기본 설정(`get_default_global_config_path`)의 `oauthAccount`를 한 번 읽는다. 파일이 없거나 깨졌거나 email이 없으면 `no_live_login`이다. `accountUuid`가 없거나 UUID 형식(8-4-4-4-12 16진)이 아니면 `identity_incomplete`다. 실제 `organizationUuid`도 UUID 형식이거나 빈 값(개인 계정)이어야 하며, 아니면 `identity_incomplete`다.
5. 목록: `sequence.json`을 마이그레이션 없이 엄격하게 읽는다. 사이에 사라졌으면 `no_roster`다. 깨졌거나 구조가 맞지 않으면 `roster_unreadable`이다. 맞는 구조란 `sequence`가 중복 없는 양의 정수 목록이고, `accounts`의 키 집합이 `sequence`의 각 번호의 문자열과 정확히 같으며, 각 행이 객체인 것이다.
6. 후보: `sequence` 순서의 행 가운데 email과 `organizationUuid`(키는 있어야 하며 값은 빈 문자열 허용)가 실제 신원과 같은 행을 모두 고른다. 실제 email과 같은데 `organizationUuid` 키가 없는 행이 있으면 `identity_incomplete`다. 후보가 0개면 `unmanaged`, 2개 이상이면 `ambiguous`다.
7. 유일 후보의 `uuid`가 비었거나 UUID 형식이 아니면 `identity_incomplete`이고, 실제 `accountUuid`와 다르면 `identity_mismatch`다.
8. 기록값 `activeAccountNumber`는 판정에 쓰지 않는다. 목록 JSON의 기준과 같다.

결정: 새 경로는 `ClaudeAccountSwitcher`를 만들지 않는다 — 생성자의 이관·마이그레이션이 저장소에 쓴다. 경로 계산은 `paths`의 기존 함수를 쓴다. 쓰기는 3의 `.lock` 생성 하나뿐이며, 목록이 있는 루트에서만 일어난다.

### 4.3 출력

- 성공: `{"schemaVersion":1,"ok":true,"active":{"number":N,"accountUuid":"…","organizationUuid":"…","isOrganization":bool,"kind":"oauth"|"api_key"}}`. `isOrganization`은 조직 UUID가 비어 있지 않은지다. `kind`가 없는 행은 `oauth`로 낸다. 4.2의 형식 검사를 통과한 UUID만 출력한다.
- 실패: `command_failure(code, message)`, 종료 코드 1. 코드는 `environment`·`no_roster`·`lock_unavailable`·`busy`·`lock_replaced`·`no_live_login`·`roster_unreadable`·`unmanaged`·`ambiguous`·`identity_incomplete`·`identity_mismatch`·`hold_expired`·`protocol_error`·`output_closed`·`internal_error`다.
- 결정: 메시지는 코드별 고정 문장이고, 외부 입력·파일 내용·예외 원문을 넣지 않는다. 이메일·별칭·토큰·경로도 넣지 않는다 — 소비자는 UUID로 대조한다. 예상하지 못한 예외는 `internal_error` 줄을 내고, 오류 출력에는 예외 형식 이름만 쓴다.
- 표준 출력에는 JSON 줄만 쓴다. 한 줄은 들여쓰기 없는 JSON 하나다. `SCHEMA_VERSION`은 올리지 않는다(새 페이로드 추가일 뿐 기존 모양 변경이 아니다).

### 4.4 잠금 유지 프로토콜

1. 4.2를 수행한다. 실패하면 실패 줄을 내고 잠금을 풀고 종료 코드 1로 끝낸다.
2. 성공하면 성공 줄을 내고 잠금을 계속 쥔다. 이때 확인한 (슬롯, 계정 UUID, 조직 UUID)와 잠금 파일의 정체를 기억한다.
3. 마감 시각은 잠금을 잡은 시점에 `--hold-timeout`을 더한 값이다. 이후 연장하지 않는다.
4. 표준 입력을 한 줄씩 읽는다.
   - `check`: 같은 잠금 안에서 잠금 파일 동일성(4.2-3의 마지막 확인)과 4.2의 4–7을 다시 하고, 결과를 2에서 기억한 값과 비교한다. 같으면 같은 성공 줄을 낸다. 다르면 `identity_mismatch`, 그 밖의 실패는 그 코드로 실패 줄을 내고 잠금을 풀고 종료 코드 1로 끝낸다.
   - EOF(소비자가 입력을 닫거나 죽음): 덜 끝난 줄이 없으면 잠금을 풀고 종료 코드 0으로 끝낸다. 덜 끝난 줄이 있으면 `protocol_error`다.
   - 그 밖의 줄: `protocol_error`로 실패한다.
5. 마감 시각에는 입력·출력 어느 쪽을 기다리고 있든 잠금이 풀리고 프로세스가 끝난다(예: 감시 타이머가 잠금을 풀고 프로세스를 끝낸다). 막힘 없이 쓸 수 있을 때만 `hold_expired` 줄을 내고, 종료 코드는 1이다.
6. 출력이 닫히거나 쓰기에 실패하면 줄을 더 쓰지 않고 잠금을 푼 뒤 종료 코드 1(`output_closed`)로 끝낸다.
7. SIGINT·SIGTERM, 그리고 플랫폼에 있으면 SIGHUP을 받으면 잠금을 풀고 끝낸다. 운영체제는 프로세스가 끝나면 잠금을 푼다. 지울 임시 파일은 없다.

소비자가 `.lock`을 직접 잡은 채로 이 명령을 부르면 `busy`가 된다. 교착은 생기지 않는다. 잠금을 쥔 동안 cswap 전환·자동 전환은 자기 `FileLock` 대기(고정 10초) 안에 잠금이 풀리지 않으면 기존처럼 잠금 오류로 실패한다. 이 동작은 지금 Hermes가 잠금을 직접 쥘 때와 같다.

## 5. 수용 기준과 시험

모든 시험은 autouse 가짜 Keychain과 real-store guard 위에서 돈다. 잠금 유지는 표준 입출력을 주입한 프로세스 안 시험으로 확인한다(POSIX `flock`은 열린 파일 단위라 같은 프로세스의 다른 열기와도 충돌한다). 신호 시험은 지원하는 플랫폼에서만 돈다. 새 `active` 시험은 `active` 전용 파서와 출력이 없어서 구현 전에 실패한다. 배포 시험은 배포 스크립트가 `active --help`를 부르지 않아서 구현 전에 실패한다.

| 기준 | 시험 (예: `tests/test_cli.py`·`tests/test_switcher.py`·`tests/test_json_output.py`·`tests/test_repo_ops_deploy.py`) |
| --- | --- |
| 유일 후보면 성공 줄의 필드와 값이 맞다. 이메일·별칭·토큰·잘못된 테마 값 같은 비공개 표지가 표준 출력과 오류 출력 어디에도 없다(성공·실패·사용법 오류 모두) | `test_active_success_fields`, `test_active_never_prints_private_values` |
| 부수 효과가 없다: 성공 줄을 낸 뒤, 백업 루트의 `.lock` 밖 파일 목록과 바이트(`sequence.json`·`configs/`·`credentials/`·`cache/`·로그)와 기본 설정 파일이 그대로다. 자격 저장소 읽기와 네트워크(oauth 호출 대체)가 0회다 | `test_active_has_no_side_effects` |
| 루트나 목록이 없으면 `no_roster`이고 폴더·`.lock`을 만들지 않는다. 그 뒤 기존 백업 폴더 이관이 그대로 성공한다 | `test_active_no_roster_creates_nothing`, `test_active_no_roster_keeps_migration_possible` |
| `.lock`이 다른 파일을 가리키는 링크이면 `lock_unavailable`이고 가리킨 파일은 그대로다 | `test_active_lock_symlink_refused` |
| 각 실패 코드가 정해진 조건에서 나온다: environment(다른 폴더 / `~/.claude`를 가리켜 다른 설정 파일을 읽게 되는 경우), roster_unreadable(깨진 JSON·`sequence`와 `accounts` 불일치·중복 번호), no_live_login, unmanaged, ambiguous, identity_incomplete(행 uuid 없음·실제 accountUuid 없음·조직 키 없음·UUID 자리에 이메일이나 토큰 모양 값), identity_mismatch | `test_active_failure_codes` (매개변수화, 각 코드도 단언) |
| 다른 열기가 잠금을 쥐면 `--wait 0`에서 `busy`가 나고, `--wait` 안에 풀리면 성공한다 | `test_active_busy_and_wait` |
| 유지하는 동안 `FileLock(lock_file)` 획득이 실패하고, `check`에 같은 줄로 답하며, EOF 뒤에는 종료 코드 0을 내고 잠금이 풀린다 | `test_active_hold_holds_until_eof` |
| 유지 중 실제 로그인이 정상 등록된 다른 계정으로 바뀌면 `check`가 `identity_mismatch`를 내고 잠금을 푼다 | `test_active_check_detects_switch_between_registered_accounts` |
| 유지 중 `.lock`이 지워지거나 교체되면 `check`가 `lock_replaced`를 낸다(같은 신원으로 목록을 복원한 경우 포함) | `test_active_check_detects_lock_replacement` |
| 입력이 없을 때, 덜 끝난 줄만 보냈을 때, 출력을 읽지 않을 때 모두 마감 시각에 잠금이 풀린다. 출력이 닫히면 잠금을 풀고 끝난다. 알 수 없는 줄과 EOF 직전의 덜 끝난 줄은 `protocol_error`다 | `test_active_hold_deadline_releases_lock`, `test_active_output_closed_releases_lock`, `test_active_protocol_error` |
| SIGTERM(그리고 있으면 SIGHUP) 뒤 잠금이 풀린다 | `test_active_signal_releases_lock` |
| `--json`이 없으면 `--json is required` 문구로 종료 코드 2다. `--wait`·`--hold-timeout`의 범위 밖 값과 `nan`·`inf`도 종료 코드 2다 | `test_active_usage_errors` |
| 배포 스크립트가 설치본의 `cswap active --help`를 확인하고, 이 확인이 실패하면 배포가 실패한다 | `test_success_installs_non_editable_and_reads_back`(갱신), `test_installed_cswap_active_help_failure_fails` |
| 기존 목록·상태·전환·배포 동작 보존 (보존 검사) | `uv run pytest` 전체 |

## 6. 착지 뒤 확인

1. 머지 뒤 Worker가 실행하는 `[deploy]`의 `repo-ops/script/deploy`가 설치본을 갱신하고, 같은 스크립트의 읽기 확인에서 설치본 `cswap active --help`를 확인한다. 이 확인은 blocking으로 분류한다. 이번 배포가 바꾼 것을 확인하는 단계이기 때문이다(repo-onboarding `references/repo-ops-steps.md`). 확인: 배포 결과 `repo-ops deploy ok`와 notify 결과.
2. 중단되면 배포 스크립트 전체를 기존 배포 복구 절차와 재시도 한도대로 다시 실행한다. 설치와 확인은 같은 실행 안에 있어서, 이전 설치본만 검사하는 재개 지점은 없다.

## 7. 경계·후속

- 관찰: Hermes 소비자 전환 — 이 계약이 착지한 뒤 dotfiles가 별도 작업으로 `sequence.json`·`.lock` 직접 접근을 `cswap active --json`으로 바꾼다. Bead 설명이 소비자 적용을 dotfiles 몫으로 정했다.

## 결정 (ADR 후보)

- 전제: ADR 0001 — 공용 활성은 기본 프로필만 보며, 독립 로그인 세션 프로필의 계열은 읽지 않는다.
- 외부 소비자의 공용 활성 행 확인은 `cswap active`가 전환 잠금을 직접 쥐는 읽기 전용 계약으로만 하고, 소비자는 cswap의 잠금 파일과 `sequence.json`을 다루지 않는다. ① 되돌리려면 dotfiles Hermes의 계정 확인 경로를 함께 바꿔야 한다. ② 장수 하위 프로세스가 잠금을 쥐는 형태는 맥락 없이 보면 의외다. ③ 대안으로 소비자가 잡은 잠금의 파일 서술자를 넘기는 방식(구현이 가장 작음)과 1회 조회 뒤 재조회하는 방식을 검토했다. 앞의 것은 소비자가 잠금 위치와 방식에 계속 의존해 졌고, 뒤의 것은 조회와 전송 사이에 전환이 끼어들어 졌다. ④ 두 저장소에 걸친 근거라 코드 한 곳에 둘 수 없다. `summary`: "외부 소비자의 공용 활성 행 확인은 cswap active가 전환 잠금을 직접 쥐는 읽기 전용 계약으로 하고 소비자는 잠금 파일·sequence.json을 다루지 않는다" → ADR
- 출력에서 이메일·별칭·토큰을 빼는 선택 — 필드 구성은 기본 제외(키 이름·표시 형식)에 들고, 필드를 더하면 되돌릴 수 있다 → ADR 아님
