"""Єдина точка входу:  python main.py <replay|live|console|explain|levels|check|dashboard|synth> [args]"""
import subprocess
import sys

CMDS = {
    "replay": "tools.replay_cli", "live": "tools.s0_live", "console": "tools.live_console",
    "explain": "tools.explain", "levels": "tools.levels_cli", "check": "tools.stage_check", "synth": "tools.make_synth_data",
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in {*CMDS, "dashboard"}:
        print(__doc__); return 2
    cmd, rest = sys.argv[1], sys.argv[2:]
    args = [sys.executable, "-m", "streamlit", "run", "dashboard/app.py", *rest] if cmd == "dashboard" \
        else [sys.executable, "-m", CMDS[cmd], *rest]
    try:
        return subprocess.call(args)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
