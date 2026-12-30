Output docs/demo.gif

Set Shell "bash"
Set FontSize 14
Set Width 1080
Set Height 660
Set Padding 20
Set Theme "TokyoNight"
Set TypingSpeed 30ms
Set Framerate 24

Hide
Type `guardrails-harness() { ./.venv/bin/guardrails-harness "$@"; }`
Enter
Type "export PS1='$ '"
Enter
Type "clear"
Enter
Sleep 300ms
Show

Type "# 1. Anonymizer + baseline vs naive candidate behind PolicyEngine"
Enter
Sleep 400ms
Type "guardrails-harness demo | head -n 27"
Enter
Sleep 3500ms

Hide
Type "clear"
Enter
Sleep 150ms
Show

Type "# 2. PolicyEngine blocks delete & untrusted host even when model approves all"
Enter
Sleep 400ms
Type "guardrails-harness demo | tail -n 31"
Enter
Sleep 4500ms
