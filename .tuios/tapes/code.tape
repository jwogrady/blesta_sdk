# code (workspace 2): AstroNvim on the repo, with git and a shell beside it.
#
#   ┌──────────────┬──────────────────────┐
#   │   code-git   │                      │   lazygit
#   ├──────────────┤      code-nvim       │
#   │   code-sh    │  AstroNvim (nvim .)  │   a shell in the repo
#   └──────────────┴──────────────────────┘
#
# nvim is AstroNvim: its config is ~/.dotfiles/nvim.
# Play alone: tuios tape exec -s blesta_sdk-dev .tuios/tapes/code.tape
SwitchWorkspace 2
EnableTiling
SetMasterPosition right
SetMasterCount 1

NewWindow "code-nvim"
Run "nvim ."

NewWindow "code-git"
Run "lazygit"

NewWindow "code-sh"
Run "clear"

FocusWindow "code-nvim"
