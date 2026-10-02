"""Єдина точка входу:  python main.py <replay|live|console|explain|check|dashboard|synth> [args]"""
import subprocess
import sys

CMDS = {
    "replay": "tools.replay_cli", "live": "tools.s0_live", "console": "tools.live_console",
    "explain": "tools.explain", "check": "tools.stage_check", "synth": "tools.make_synth_data",
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in {*CMDS, "dashboard"}:
        print(__doc__); return 2
    cmd, rest = sys.argv[1], sys.argv[2:]
    if cmd == "dashboard":
        return subprocess.call([sys.executable, "-m", "streamlit", "run", "dashboard/app.py", *rest])
    return subprocess.call([sys.executable, "-m", CMDS[cmd], *rest])


if __name__ == "__main__":
    raise SystemExit(main())
