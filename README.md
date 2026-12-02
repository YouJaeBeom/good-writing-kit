# good-writing-kit

Claude Code가 쓰는 보고서·논문에서 AI 말투를 걷어내고, 프로젝트 용어를 통일하고, 답변의 약어를 풀어 쓰게 하는 플러그인 묶음입니다. 한글(.hwpx)과 워드(.docx) 문서도 점검합니다. 아래 명령 한 줄로 설치합니다.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/YouJaeBeom/good-writing-kit/main/install.sh | bash
```

You can also install from inside Claude Code:

```
/plugin marketplace add YouJaeBeom/good-writing-kit
/plugin install writing-guard@good-writing-kit
/plugin install humanize-korean@good-writing-kit
/plugin install humanizer@good-writing-kit
```

Requirements: Claude Code (installed and logged in), git, and Python 3.8 or later. The plugins load in the next Claude Code session.

## What gets installed

| Plugin | What it does | Source |
|---|---|---|
| `writing-guard` | Hooks that check reports, papers and chat replies (including `.hwpx` and `.docx`), plus the `academic-style`, `term-unify` and `clear-explain` skills | this repository |
| `humanize-korean` | Rewrites Korean text that reads as machine-written (im-not-ai) | [epoko77-ai/im-not-ai](https://github.com/epoko77-ai/im-not-ai) |
| `humanizer` | Rewrites English text that reads as machine-written | [blader/humanizer](https://github.com/blader/humanizer) |

The marketplace points to the original repositories for `humanize-korean` and `humanizer`, so their updates come from their authors. If one of them is already installed from another marketplace, `install.sh` leaves it alone.

## How writing-guard works

| When | What the hook does |
|---|---|
| A session starts | Adds the writing rules in `plugins/writing-guard/rules/writing-rules.md` to the session. Skips this if `~/.claude/CLAUDE.md` already contains them. |
| You send a message | Shows the explanation rules on the first turn, and what the previous reply got wrong. Saves a text snapshot of the project's documents (`.md`, `.tex`, `.txt`, `.hwpx`, `.docx` and similar) so the end of the reply can see what changed. A message such as "그대로 써줘" or "원문 유지" turns off the document check for that turn. |
| Claude edits a file | Checks the new lines of `.md`, `.tex`, `.txt`, `.rst`, `.org` and `.adoc` files for report and paper style (`scripts/style_check.py`) and against the project glossary, and counts new prose. |
| A skill runs | Marks the Korean or English text as checked. |
| Claude finishes a reply | Compares the project's documents with the snapshot, which catches `.hwpx` and `.docx` files changed by scripts and files written by shell commands, and runs the same checks on the new text. It stops Claude from finishing, at most twice, when a style violation or glossary violation is still in the file, or when one reply added more than 300 Korean characters or 60 English words without running `academic-style` (reports and papers), `humanize-scan` (other Korean text) or `humanizer` (English). It also scans the chat reply for unexplained abbreviations, references such as "위 2번" that need earlier context, and chat filler. Everything runs locally with regular expressions and uses no tokens. |

### Report and paper style

`.tex`, `.docx` and `.hwpx` files use the `academic` profile; other files use `general` unless the project sets `"profile": "academic"`.

- Violations (block until fixed): colloquial Korean in academic text (잰다, 따져 본다, 엄청, 근데), polite endings mixed into a `~다` or `~함` document, double passives (되어진다), stock hype (새로운 지평, 게임 체인저). `general` checks only the last two.
- Review items (reported, not blocking): inflated modifiers (획기적, 혁신적), translationese (~에 있어서, ~하는 것이 가능하다), chains of `의`, sentences over 200 characters, repeated "A가 아니라 B", repeated summaries.
- Not flagged: formal Sino-Korean verbs (측정한다, 분석한다), bulleted `~함/~임` endings, and commas after connective endings. These are normal in Korean academic writing.

Run the checker by hand with `python3 plugins/writing-guard/scripts/style_check.py <file>`.

Files the hook does not check: anything under `.claude/`, `node_modules/` or temporary folders, backups (`_backup/`, `old/`, `*.bak*`), Office lock files, `CLAUDE.md`, `SKILL.md`, `AGENTS.md`, and the `skills`, `rules`, `agents`, `commands` and `hooks` folders of a plugin. The snapshot covers up to 300 documents within four folder levels of the project. It never scans the home folder itself or collection folders directly under it (`~/Desktop`, `~/Documents`, `~/Downloads` and so on); open Claude Code in the project folder. Snapshots hold the documents' text and stay on this computer under `~/.claude/state/writing-guard/` for three days.

## Skills

- `academic-style`: the standard for reports, papers and research proposals. It lists what to keep (formal vocabulary, the document's ending style, long sentences that carry logic) and what to fix, with before-and-after examples, and edits `.hwpx`/`.docx` files through `term_tool.py office-replace`.
- `term-unify`: say "용어 통일 스킬 적용해줘" while working in a project. It reads `.hwpx` and `.docx` files and can replace terms in them, keeping a backup of the original. Claude collects spelling variants, synonyms and undefined abbreviations from the documents, asks you which form to keep, and writes `glossary.json` with a readable `glossary.md`. It fixes the text only after you confirm the number of changes, then registers the glossary so the hook checks new writing against it.
- `clear-explain`: rules for explanations. Expand abbreviations you have not used yourself, use the project's own terms, give each thing one name, and write each reply so it makes sense without the earlier conversation.

## Settings

| File | Effect |
|---|---|
| `~/.claude/writing-guard.off` | Turns off every writing-guard hook |
| `~/.claude/writing-guard-chat.off` | Turns off the chat reply check |
| `~/.claude/writing-guard-reminder.off` | Turns off the first-turn explanation reminder |
| `~/.claude/writing-guard-known-terms.txt` | Names that are not treated as abbreviations, such as project or conference names, separated by spaces |
| `<project>/.claude/writing-guard.json` | Per-project options: `{"humanize": false}` (no skill requirement), `{"style": false}` (no style check), `{"profile": "academic"}` (hold every document to report and paper style), `{"exclude": ["drafts/**"]}`, `{"glossary": "docs/glossary.json"}` |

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
claude plugin uninstall humanize-korean@good-writing-kit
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

`writing-guard` is released under the MIT License. `humanize-korean` (im-not-ai, by epoko77-ai) and `humanizer` (by blader) are separate projects under their own MIT licenses. This repository only links to them.
