"""Where the farms meet the step engine (2.1): the switch, and running a flow on a farm.

Both windows (the 2.0 window and the 1.9 one) start the same farm objects, so the engine sits
inside the farms, not the windows: a farm asks on() and either runs a flow (flow.py) or its 1.9
code. The switch is "engine" in ui_settings.json (Settings > Step engine in either window, on
by default); TACMONKEY_ENGINE=0 / 1 overrides it (tests).

run(farm, flow) runs a flow with the farm as the client (its elements, tap, sleep, stop, lag,
pause and popup handling), records it in the traces folder for a replay, and puts a failed
flow's last steps in errors.log.
"""
import json
import os
import time

import app_config
import flow as flowlib

SETTINGS_FILE = app_config.APP_DIR / "ui_settings.json"
KEY = "engine"


def on():
    env = os.environ.get("TACMONKEY_ENGINE")
    if env in ("0", "1"):
        return env == "1"
    try:
        d = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return bool(d.get(KEY, True)) if isinstance(d, dict) else True
    except (OSError, ValueError):
        return True


def recorder(farm, name):
    """One recording per farm job (all its flows in one file)."""
    rec = getattr(farm, "_flow_rec", None)
    if rec is None:
        try:
            rec = flowlib.recorder_for(name)
        except OSError:
            rec = False
        farm._flow_rec = rec
    return rec or None


def close(farm):
    rec = getattr(farm, "_flow_rec", None)
    if rec:
        rec.close()
    farm._flow_rec = None


def run(farm, flow, data=None, record=True):
    """Run `flow` on `farm`; returns the end step's name. FlowError (a RuntimeError) when it
    can't go on, Stop on Stop / F9. data: the Run's starting state, for the flow's actions."""
    rec = recorder(farm, type(farm).__name__) if record else None
    r = flowlib.Run(farm, flow, recorder=rec)
    if data:
        r.data.update(data)
    try:
        return r.run()
    except flowlib.FlowError as e:
        write_trace(str(e), e.trace)
        raise


def write_trace(msg, trace):
    """The failed flow's last steps, under the traceback app_config.log_error writes."""
    try:
        with app_config.ERROR_LOG.open("a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} step engine: {msg} "
                    f"(TACMonkey {app_config.VERSION}) ---\n")
            for ev in trace[-20:]:
                f.write(f"  {ev.get('kind', ''):9} {ev.get('step', ''):24} {ev.get('why', '')}\n")
            f.write("\n")
    except OSError:
        pass
