"""One approved P8 campaign; scheduled invocations outside its UTC dates do nothing."""
import argparse
import os
from datetime import date, datetime, timedelta, timezone

START = date(2026,11,30)
END = START+timedelta(days=7)

def action(now):
    if now.tzinfo is None or now.utcoffset()!=timedelta(0):
        raise ValueError("P8_SCHEDULE_CLOCK_NOT_UTC")
    day=now.date()
    if START<day<END:
        return "collect"
    if day==END:
        return "audit"
    return "skip"

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--assert-action",choices=["collect","audit"])
    parser.add_argument("--day")
    args=parser.parse_args()
    now=datetime.now(timezone.utc)
    mode=action(now)
    day=now.date().isoformat()
    if args.assert_action:
        if mode!=args.assert_action or day!=args.day:
            raise SystemExit("P8_SCHEDULE_DATE_OR_ACTION_CHANGED")
        print("P8_SCHEDULE_GUARD_PASS")
        return
    if os.environ.get("GITHUB_EVENT_NAME")=="push":
        mode="verify"
    elif os.environ.get("GITHUB_EVENT_NAME")!="schedule":
        mode="skip"
    print("P8_SCHEDULE_ACTION="+mode+" UTC_DAY="+day)
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
        f.write("action="+mode+"\nday="+day+"\n")

if __name__=="__main__":
    main()
