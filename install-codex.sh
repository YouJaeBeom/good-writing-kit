#!/usr/bin/env bash
# Install or update Writing Guard from the GitHub marketplace.
set -euo pipefail

repo="https://github.com/YouJaeBeom/good-writing-kit.git"
marketplace="good-writing-kit-codex"

die() { printf '[good-writing-kit] 오류: %s\n' "$*" >&2; exit 1; }

codex_cli="$(command -v codex || true)"
if [ -z "$codex_cli" ] || ! "$codex_cli" --version >/dev/null 2>&1; then
  codex_cli="/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
  "$codex_cli" --version >/dev/null 2>&1 || die "현재 버전의 Codex CLI가 필요합니다."
fi
command -v git >/dev/null 2>&1 || die "git이 필요합니다."
python3 -c 'import fcntl, sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null ||
  die "macOS, Linux 또는 WSL에서 Python 3.8 이상이 필요합니다."

"$codex_cli" plugin add --help >/dev/null 2>&1 ||
  die "이 Codex는 plugin add를 지원하지 않습니다. Codex를 업데이트한 뒤 다시 실행하세요."

if "$codex_cli" plugin marketplace list --help 2>/dev/null | grep -q -- '--json'; then
  catalog="$("$codex_cli" plugin marketplace list --json)" ||
    die "마켓플레이스 조회에 실패했습니다. 위 Codex 오류를 확인하세요."
  source="$(python3 -c '
import json, sys
try:
    for entry in json.load(sys.stdin)["marketplaces"]:
        if entry["name"] == sys.argv[1]:
            print(entry["marketplaceSource"]["source"] or "unknown")
            break
except (KeyError, TypeError, ValueError):
    sys.exit("Codex 마켓플레이스 목록의 형식을 확인하세요.")
' "$marketplace" <<< "$catalog")"

  case "$source" in
    "") "$codex_cli" plugin marketplace add "$repo" --ref main ;;
    "$repo"|"${repo%.git}"|YouJaeBeom/good-writing-kit)
      "$codex_cli" plugin marketplace upgrade "$marketplace"
      ;;
    *)
      die "같은 이름의 마켓플레이스가 이미 등록돼 있습니다. GitHub로 전환하려면 codex plugin marketplace remove $marketplace 후 다시 실행하세요. 기존 소스: $source"
      ;;
  esac
else
  # Older CLIs accept repeated adds for the same source but lack list --json.
  "$codex_cli" plugin marketplace add "$repo" --ref main
  "$codex_cli" plugin marketplace upgrade "$marketplace"
fi

"$codex_cli" plugin add "writing-guard@$marketplace"
printf '[good-writing-kit] 설치 완료. 새 Codex 세션의 /hooks에서 Writing Guard 훅을 검토하고 신뢰하면 자동 점검이 켜집니다.\n'
