# orchestrate (workspace 1): Hermes runs the work, Claude does it.
#
#   ┌─────────────────────┬─────────────────────┐
#   │                     │     orch-claude     │   claude, at its prompt
#   │     orch-hermes     │                     │
#   │  hermes chat,       ├─────────────────────┤
#   │  orchestrator brief │     orch-brief      │   branch and recent commits
#   └─────────────────────┴─────────────────────┘
#
# Hermes starts with .tuios/orchestrator.md as its first turn, then waits for John.
# It delegates with: tuios ask-agent -s blesta_sdk-dev -w orch-claude '...'
# Play alone: tuios tape exec -s blesta_sdk-dev .tuios/tapes/orchestrate.tape
SwitchWorkspace 1
EnableTiling
SetMasterPosition left
SetMasterCount 1

NewWindow "orch-hermes"
Run "hermes chat --query-file .tuios/orchestrator.md"

NewWindow "orch-claude"
Run "claude"

NewWindow "orch-brief"
Run "clear; git status -sb; echo; git log --oneline --decorate -8"

FocusWindow "orch-hermes"
