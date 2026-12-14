# The blesta_sdk-dev session: two workspaces, Alt+1..2.
#
#   1 orchestrate  Hermes plans and delegates   hermes │ claude, brief   master left
#   2 code         you edit and commit          nvim │ lazygit, shell    master right
#
# Start it with `.tuios/mode up`, or cd into the repo inside tuios and trust .tuios.tape.
# Into a session you already have attached:
#   tuios tape exec -s blesta_sdk-dev .tuios/tapes/blesta_sdk.tape
EnableTiling
Notify "blesta_sdk-dev: building orchestrate · code" info

Source "orchestrate.tape"
Source "code.tape"

SwitchWorkspace 1
FocusWindow "orch-hermes"
Expect workspace 1
Notify "blesta_sdk-dev is up · Alt+1..2 orchestrate · code" success
