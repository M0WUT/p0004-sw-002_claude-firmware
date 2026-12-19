# When something doesn't work as expected, stop and ask

When a tool, command, service, documented procedure or piece of existing code doesn't behave as it should, stop and ask the user before going on another way. This includes a small failure with an easy alternative, and a step that was declined or is missing a permission.

1. Find out why it failed, with read-only checks.
2. Tell the user what you expected, what happened, the cause (or that it's unknown), and the options, with the one you recommend.
3. Wait for the answer. Fixing the cause comes before going around it, and a workaround needs the user's approval.

Carry on without asking when the failure is your own mistake (a typo, a wrong path or argument: correct it and rerun) or is the thing you were asked to work on (the bug being debugged, a test that's meant to fail first). If what you were asked to fix turns out to have a second, separate fault, that one is a new stop.

Subagents can't ask the user: they stop and report points 1 and 2 to the agent that started them, which asks.

# Questions for the user

Whenever you need the user to decide something, show every open question in your reply. Number them in one sequence, and keep the same numbers everywhere you show them, so an answer like "4: yes" points to one question only. A question posted only on an issue or in a file still goes in the reply. Treat a question as answered only once the user has answered it; until then, its proposal is still a proposal.

# Releases

Releasing is always a GitHub Release made by [scripts/release.py](scripts/release.py), never just a pushed tag ([README](README.md#releasing)). Don't push a version tag without running it, and run it only when the user asks: a Release is public at once.

# Hardware test docstrings

Writing or changing a test in hardware_tests/: its docstring is the hardware test report's "What it checks" text, so follow the rules in the module docstring of [hardware_tests/gte_report.py](hardware_tests/gte_report.py).

# Instrument coverage

Marking a test `test_app` takes it out of every Instrument's run. Whenever you mark one, write its Instrument version in the same change, so no coverage is lost on the firmware that ships ([APPLICATION_SOFTWARE_GUIDE.md](APPLICATION_SOFTWARE_GUIDE.md#what-runs)).

# Machine setup

[docs/machine-setup.md](docs/machine-setup.md) lists every change this PC needs beyond a fresh Ubuntu and T3 Code install. Read it when a tool or test fails for a reason outside the repo. When the user makes or approves a machine change (a package, group, udev or polkit rule, service, or network profile), add it there in the same change.
