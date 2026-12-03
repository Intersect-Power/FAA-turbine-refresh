#!/usr/bin/env python3
"""Run the FAA pull for every state, record per-state success/failure in data/status.json,
then rebuild dashboard.html. Schedule THIS (via run_pull.ps1) instead of calling the pull directly.
Exit code is 1 if any state failed."""
import csv, json, os, re, smtplib, subprocess, sys, time, urllib.request
from datetime import date, datetime
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATES = ["NM", "TX"]          # edit to add/remove states
PAUSE_BETWEEN_STATES = 30      # seconds
TIMEOUT = 900                  # seconds per state


def main():
    data = HERE / "data"; data.mkdir(exist_ok=True)
    sp = data / "status.json"
    try:
        status = json.loads(sp.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        status = {}
    failed = False
    for i, st in enumerate(STATES):
        if i:
            time.sleep(PAUSE_BETWEEN_STATES)
        now = datetime.now().isoformat(timespec="minutes")
        e = status.setdefault(st, {})
        e["last_run"] = now
        try:
            cmd = [sys.executable, str(HERE / "faa_dnh_pull.py"), st, "--out", str(data)]
            if (data / "baseline.csv").exists():   # your existing GIS data (ASN, STATUS); see faa_dnh_pull.py
                cmd += ["--baseline", str(data / "baseline.csv")]
            p = subprocess.run(cmd,
                               capture_output=True, text=True, timeout=TIMEOUT, cwd=HERE)
            out, rc = (p.stdout + p.stderr).strip(), p.returncode
        except subprocess.TimeoutExpired:
            out, rc = f"Timed out after {TIMEOUT}s", 1
        m = re.search(r"pulled (\d+), new/changed (\d+), master total (\d+)", out)
        if rc == 0 and m:
            e.update(ok=True, last_success=now, pulled=int(m[1]), changed=int(m[2]), total=int(m[3]), error=None)
            if int(m[1]) == 0:
                e["warning"] = "FAA returned 0 cases - possible endpoint change"
            else:
                e.pop("warning", None)
        else:
            failed = True
            e.update(ok=False, error=out[-600:] or f"exit code {rc}")
        with (HERE / "pull.log").open("a", encoding="utf-8") as f:
            f.write(f"{now} {st} {'OK' if e['ok'] else 'FAILED'}: {out[-300:]}\n")
    sp.write_text(json.dumps(status, indent=1), encoding="utf-8")
    subprocess.run([sys.executable, str(HERE / "build_dashboard.py")], cwd=HERE)
    lines = []
    for st in STATES:
        e = status[st]
        if not e["ok"]:
            lines.append(f":x: {st}: pull FAILED - {e['error'][:300]}")
        elif e.get("warning"):
            lines.append(f":warning: {st}: {e['warning']}")
        else:
            newf = data / f"{st}_new_{date.today().isoformat()}.csv"
            if newf.exists():
                with newf.open(newline="", encoding="utf-8") as f:
                    haz = [r for r in csv.DictReader(f)
                           if "hazard" in r["STATUS_LABEL"].lower() and "no hazard" not in r["STATUS_LABEL"].lower()]
                if haz:
                    lines.append(f":rotating_light: {st}: {len(haz)} new/changed HAZARD case(s): " +
                                 ", ".join(f"{r['ASN']} ({r['COUNTY']})" for r in haz[:10]))
        if e["ok"] and not e.get("warning") and os.environ.get("FAA_NOTIFY_SUMMARY") == "1":
            lines.append(f":white_check_mark: {st}: {e['changed']} new/changed cases ({e['total']} total)")
    if lines:
        notify("FAA turbine pull\n" + "\n".join(lines))
    sys.exit(1 if failed else 0)


def notify(text):
    """Optional alerts. Configure with environment variables (never put secrets in this file):
      FAA_SLACK_WEBHOOK                       Slack incoming-webhook URL
      FAA_SMTP_HOST, FAA_MAIL_FROM, FAA_MAIL_TO   (+ FAA_SMTP_PORT [587], FAA_SMTP_USER, FAA_SMTP_PASS)
      FAA_NOTIFY_SUMMARY=1                    also message after successful runs (default: only on problems)
    A notification failure is logged but never fails the run."""
    try:
        hook = os.environ.get("FAA_SLACK_WEBHOOK")
        if hook:
            req = urllib.request.Request(hook, json.dumps({"text": text}).encode(),
                                         {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=30).read()
        host = os.environ.get("FAA_SMTP_HOST")
        if host and os.environ.get("FAA_MAIL_TO"):
            msg = EmailMessage()
            msg["Subject"], msg["From"], msg["To"] = "FAA turbine pull", os.environ["FAA_MAIL_FROM"], os.environ["FAA_MAIL_TO"]
            msg.set_content(text)
            with smtplib.SMTP(host, int(os.environ.get("FAA_SMTP_PORT", 587)), timeout=30) as s:
                s.starttls()
                if os.environ.get("FAA_SMTP_USER"):
                    s.login(os.environ["FAA_SMTP_USER"], os.environ.get("FAA_SMTP_PASS", ""))
                s.send_message(msg)
    except Exception as ex:
        with (HERE / "pull.log").open("a", encoding="utf-8") as f:
            f.write(f"notification failed: {ex}\n")


if __name__ == "__main__":
    main()
