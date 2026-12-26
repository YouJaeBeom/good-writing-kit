# good-writing-kit

한국어 채팅 답변과 보고서·논문에 각각의 문체 기준을 적용하고 프로젝트 용어를 통일합니다. Claude Code와 로컬 Codex에서는 한글(.hwpx)과 워드(.docx) 문서도 자동으로 점검합니다. ChatGPT와 claude.ai에서는 스킬로 글쓰기 기준을 적용할 수 있습니다.

## 2.1 문체 선택과 윤문

- **보고서 개조식**은 상위 항목에 적용 조건과 결과를 요약하고 하위에 근거를 씁니다. **서술식**은 현황에서 수치를, 검토 의견에서 제안을 먼저 씁니다. 초안과 참조 양식이 없으면 같은 예문의 끝맺음을 비교해 선택합니다.
- **논문**은 국문을 윤문한 뒤 영문으로 옮깁니다. LaTeX 본문은 영문 문단 뒤에 %와 국문 원문을 같은 줄에 둡니다. 문단 사이는 빈 줄과 %% 한 줄, 빈 줄로 구분합니다. 출처 미확인 문장은 국문으로 남깁니다.
- **채팅**은 대화가 길어져도 지금 설명하는 동작과 확인 결과를 구체적으로 씁니다. 두 항목도 같은 기준으로 비교하면 표를 씁니다.
- 기존 앱 사용자는 앱별 지침과 스킬 파일을 함께 갱신하세요. 원본은 [문서 규칙](plugins/writing-guard/rules/doc-rules.md)과 [채팅 규칙](plugins/writing-guard/rules/chat-rules.md)에 있습니다.

앱 계정용 요약 원본은 [account.txt](plugins/writing-guard/rules/account.txt)입니다. 두 앱의 전체 기준은 스킬 묶음에도 포함됩니다.

## Claude Code 설치

```bash
curl -fsSL https://raw.githubusercontent.com/YouJaeBeom/good-writing-kit/main/install.sh | bash
```

You can also install from inside Claude Code:

```
/plugin marketplace add YouJaeBeom/good-writing-kit
/plugin install writing-guard@good-writing-kit
/plugin install humanizer@good-writing-kit
```

`humanize-korean` (im-not-ai) is no longer part of this kit. It rewrites Korean toward column and essay style and undoes the formal vocabulary and bulleted endings that reports and papers need. If an earlier version installed it, remove it with `claude plugin uninstall humanize-korean@good-writing-kit`.

Requirements: Claude Code (installed and logged in), git, and Python 3.8 or later. The plugins load in the next Claude Code session.

## Codex 설치

Codex가 실행되는 컴퓨터나 SSH 서버에서 한 줄로 설치합니다. 현재 Codex CLI, Git, Python 3.8 이상이 필요합니다(macOS, Linux 또는 WSL).

```bash
curl -fsSL https://raw.githubusercontent.com/YouJaeBeom/good-writing-kit/main/install-codex.sh | bash
```

같은 명령을 다시 실행하면 GitHub 마켓플레이스를 갱신하고 최신 Writing Guard를 설치합니다. 로컬 저장소에서 설치하려면 저장소 루트에서 `codex plugin marketplace add "$PWD"`와 `codex plugin add writing-guard@good-writing-kit-codex`를 차례로 실행합니다.

새 Codex 세션을 열고 CLI의 `/hooks` 또는 데스크톱 **Settings → Hooks**에서 Writing Guard 훅을 검토하고 신뢰로 표시하면 자동 점검이 활성화됩니다. [Codex 플러그인 설치](https://developers.openai.com/plugins/build/plugins) · [훅 검토](https://learn.chatgpt.com/docs/hooks#plugin-bundled-hooks)

Codex는 세션 시작 시 채팅 기준을 불러오고, 턴이 끝날 때 그 턴에 새로 썼거나 수정한 문서의 문체와 용어를 검사합니다. 채팅 답변 점검 결과는 다음 턴에 전달합니다. 프로젝트 문서 폴더와 용어집 설정은 Claude Code와 같은 `.claude/writing-guard.json`을 읽으므로 각 환경에 따로 등록할 필요가 없습니다. Codex의 임시 스냅숏과 점검 기록은 Codex 플러그인 데이터 폴더에 저장됩니다.

## ChatGPT 앱에서 사용

1. [good-writing-kit.zip](chatgpt/good-writing-kit.zip)을 내려받습니다.
2. [ChatGPT 웹의 Plugins](https://chatgpt.com/plugins)에서 **Add ZIP file**을 선택하고 업로드합니다. 업로드 메뉴는 계정이나 워크스페이스 권한에 따라 달라집니다. [ChatGPT ZIP 업로드 안내](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt)
3. 새 채팅에서 **Good Writing Kit**를 선택하거나 “논문 문체로 다듬어줘”처럼 요청합니다. 이 패키지의 채팅·학술 문체 스킬은 답변을 내보내기 전에 기준을 직접 점검합니다.

네 문체의 계정용 요약을 적용하려면 [맞춤 지침](chatgpt/custom-instructions.txt)을 **설정 → 개인화 → 맞춤 지침**에 붙여 넣습니다. ZIP 업로드 메뉴가 없으면 [프로젝트 지침](chatgpt/project-instructions.md)을 ChatGPT 프로젝트 설정의 지침에 붙여 넣어 채팅과 문서 기준을 함께 쓸 수 있습니다.

공통 규칙을 수정한 뒤 `python3 build-openai.py`를 실행하면 ChatGPT ZIP과 두 지침 파일을 다시 만듭니다. 공개 배포용 스킬 패키지는 ChatGPT와 Codex가 공유하는 디렉터리에 한 번 제출하며, 스킬 전용 패키지는 제출 자격이 있는 계정에서 제출할 수 있습니다. [공개 제출 안내](https://developers.openai.com/plugins/deploy/submission)

## What gets installed

| Plugin | What it does | Source |
|---|---|---|
| `writing-guard` | Separate rules for chat replies and for reports and papers, hooks that check both (including `.hwpx` and `.docx`), plus the `chat-style`, `academic-style` and `term-unify` skills | this repository |
| `humanizer` | Rewrites English text that reads as machine-written. Use it after translating a finished Korean draft into English. | [blader/humanizer](https://github.com/blader/humanizer) |

`writing-guard` never forces a rewriting skill to run. The marketplace points to their original repositories, so their updates come from their authors. If one of them is already installed from another marketplace, `install.sh` leaves it alone.

## How writing-guard works

writing-guard treats chat replies and documents differently.

- Chat replies follow `rules/chat-rules.md`: the conclusion first (a short "핵심 요약" for longer replies), bullets, polite `해요체`, sentences under about 80 characters, domain terms kept in English, abbreviations spelled out. The hook only reports problems on the next turn.
- Reports and papers follow `rules/doc-rules.md`: the document's own ending style, formal vocabulary, the project glossary. Style and glossary violations block the reply until fixed.

| When | What the hook does |
|---|---|
| A session starts | Adds the chat rules (`rules/chat-rules.md`). Skips this if `~/.claude/CLAUDE.md` already contains them. In a project with document folders declared by `doc-start`, it also adds the document rules (`rules/doc-rules.md`) right away. |
| You send a message | Reports what the previous reply got wrong, and names the project glossary on the first turn. Saves a text snapshot of the project's documents (`.md`, `.tex`, `.txt`, `.hwpx`, `.docx` and similar) so the end of the reply can see what changed. A message such as "그대로 써줘" or "원문 유지" turns off the document check for that turn. |
| Claude edits a file | Checks the new lines of `.md`, `.tex`, `.txt`, `.rst`, `.org` and `.adoc` files for style (`scripts/style_check.py`) and against the project glossary. The first time a report or paper is edited in a session, it adds the document rules (`rules/doc-rules.md`). |
| Claude finishes a reply | Compares the project's documents with the snapshot, which catches `.hwpx` and `.docx` files changed by scripts and files written by shell commands, and runs the same checks. It stops Claude from finishing, at most twice, while a style or glossary violation is still in the file. It also scans the chat reply for unexplained abbreviations, references such as "위 2번" that need earlier context, chat filler, sentences over 80 characters and `합니다체` endings, and reports them on the next turn. Everything runs locally with regular expressions and uses no tokens. |

### Report and paper style

These files use the `academic` profile: `.tex`, `.docx` and `.hwpx`, and Markdown files whose front matter says `type: paper`, `type: report` or `type: proposal` (also 논문, 보고서, 제안서, 계획서, 연구계획서). Other files use `general` unless the project sets `"profile": "academic"`.

```markdown
---
title: 2027 연구계획서
type: proposal
---
```

`type: proposal` is held to bulleted `~함/~임` endings; a `~다` sentence in it is reported for review.

- Violations (block until fixed):
  - colloquial Korean in academic text (잰다, 따져 본다, 엄청, 근데)
  - verbs the field does not use (결과를 센다 → 집계한다, 실험을 돌린다 → 수행한다); the full list is in `rules/doc-rules.md`
  - polite endings mixed into a `~다` or `~함` document
  - double passives (되어진다) and stock hype (새로운 지평, 게임 체인저). `general` checks only these two.
- Review items (reported, not blocking): inflated modifiers (획기적, 혁신적), vague metaphors (초석, 청사진, 마중물), stacked hedges (~로 보이며 ~일 수 있음), translationese (~에 있어서, ~하는 것이 가능하다), chains of `의`, sentences over 200 characters, repeated "A가 아니라 B", repeated summaries.
- Not flagged: formal Sino-Korean verbs (측정한다, 분석한다), bulleted `~함/~임` endings, sentences that end in a noun (단위는 토큰 수), and commas after connective endings. These are normal in Korean academic writing.
- Not detectable by regular expressions, so left to the `academic-style` skill: noun strings with an unclear relation (에이전트 리뷰 → 에이전트가 작성한 리뷰).

Run the checker by hand with `python3 plugins/writing-guard/scripts/style_check.py <file>`.

Files the hook does not check: anything under `.claude/`, `node_modules/` or temporary folders, backups (`_backup/`, `old/`, `*.bak*`), Office lock files, `CLAUDE.md`, `SKILL.md`, `AGENTS.md`, and the `skills`, `rules`, `agents`, `commands` and `hooks` folders of a plugin. The snapshot covers up to 300 documents within four folder levels of the project. It never scans the home folder itself or collection folders directly under it (`~/Desktop`, `~/Documents`, `~/Downloads` and so on); open Claude Code in the project folder. Snapshots hold the documents' text and stay on this computer under `~/.claude/state/writing-guard/` for three days.

## Skills

- `doc-start`: start report, paper or proposal work. Say `/doc-start proposal plan/` or "제안서 작업할게, plan 폴더야". It records the folder and type in `.claude/writing-guard.json` (`"documents": [{"path": "plan", "type": "proposal"}]`), reads the document rules and glossary, reports the current violation and review counts with up to three examples, and then starts the work you asked for: sentence edits, logic edits, or a first draft. Files in a declared folder are checked as that type even without front matter, including `.hwpx` and `.docx`. From the next session on, the document rules are loaded as soon as Claude Code opens in that project.
- `academic-style`: the standard for reports, papers and research proposals. It lists what to keep (formal vocabulary, the document's ending style, long sentences that carry logic) and what to fix, with before-and-after examples, and edits `.hwpx`/`.docx` files through `term_tool.py office-replace`.
- `term-unify`: say "용어 통일 스킬 적용해줘" while working in a project. It reads `.hwpx` and `.docx` files and can replace terms in them, keeping a backup of the original. Claude collects spelling variants, synonyms and undefined abbreviations from the documents, asks you which form to keep, and writes `glossary.json` with a readable `glossary.md`. It fixes the text only after you confirm the number of changes, then registers the glossary so the hook checks new writing against it.
- `chat-style`: the detailed chat standard behind `rules/chat-rules.md`, with a before-and-after example and a checklist to run before sending. Use it when you ask Claude to explain something again more simply.

## Settings

| File | Effect |
|---|---|
| `~/.claude/writing-guard.off` | Turns off every writing-guard hook |
| `~/.claude/writing-guard-chat.off` | Turns off the chat reply check |
| `~/.claude/writing-guard-known-terms.txt` | Names that are not treated as abbreviations, such as project or conference names, separated by spaces |
| `<project>/.claude/writing-guard.json` | Per-project options: `{"style": false}` (no style check), `{"profile": "academic"}` (hold every document to report and paper style), `{"exclude": ["drafts/**"]}`, `{"glossary": "docs/glossary.json"}`, `{"documents": [{"path": "plan", "type": "proposal"}]}` (written by `doc-start`) |

## claude.ai (web, desktop app, mobile)

Hooks do not run in claude.ai chats, so the same rules ship as two pieces built from `plugins/writing-guard/rules/`:

- `claude-ai/personal-preferences.txt`: the chat rules. Paste it into the personal preferences field in claude.ai settings.
- `claude-ai/good-writing.zip`: the report, paper and proposal rules as one skill, with a checklist Claude runs itself before sending. Upload it as a skill.

Skills uploaded to claude.ai also sync into Claude Code. The skill says not to use it when `writing-guard` is installed, so the two do not overlap. After changing the rules, run `python3 claude-ai/build.py` to rebuild both files.

## Update

Run the install command again, or:

```
claude plugin marketplace update good-writing-kit
claude plugin update writing-guard@good-writing-kit
```

## Uninstall

Use the names shown by `claude plugin list`:

```
claude plugin uninstall writing-guard@good-writing-kit
claude plugin uninstall humanizer@good-writing-kit
claude plugin marketplace remove good-writing-kit
```

## Moving from a manual install

If these files were copied into `~/.claude` by hand, `install.sh` moves the old copies to `~/.claude/backups/good-writing-kit-<time>/` and removes the old hook entries from `settings.json`. Other hooks stay as they are. If `~/.claude/CLAUDE.md` still holds the writing rules, the plugin does not add them a second time; delete that section from `CLAUDE.md` to use the plugin's copy, which is updated along with the plugin.

## Tests

```
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q plugins/writing-guard
```

## License

`writing-guard` is released under the MIT License. `humanizer` (by blader) is a separate project under its own MIT license. This repository only links to it.
