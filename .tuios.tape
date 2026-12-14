# Project tape: cd into the repo inside tuios, review and trust this file (Ctrl+B T t),
# and tuios builds the blesta_sdk-dev session: orchestrate · code, Alt+1..2.
# A project tape cannot switch or name workspaces, so it hands over to `.tuios/mode tape`,
# which plays .tuios/tapes/blesta_sdk.tape in the attached client and closes this pane.
Session "blesta_sdk-dev"
Require "nvim"
Require "lazygit"
Require "claude"
Require "hermes"
Require "jq"

RenameWindow "bootstrap"
Run "mkdir -p $XDG_RUNTIME_DIR/blesta_sdk-dev; setsid -f .tuios/mode tape >$XDG_RUNTIME_DIR/blesta_sdk-dev/tape.log 2>&1; clear"
