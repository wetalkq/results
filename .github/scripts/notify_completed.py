import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
import urllib.error
import time
from pathlib import PurePosixPath

MARKER = "WT_COMPLETE_V1"

def metadata(row):
    fragment = str(row.get("page") or "").partition("#")[2]
    q = urllib.parse.parse_qs(fragment, keep_blank_values=True)
    def val(field, short):
        return str(row.get(field) or (q.get(short) or [""])[0])
    return val("visitId", "wt_v"), val("attemptId", "wt_a"), val("eventId", "wt_e"), val("questionId", "wt_q")

def grade(row):
    v = str(row.get("correct", "")).strip().lower()
    if v in ("верно", "true", "correct"): return True
    if v in ("неверно", "не верно", "false", "incorrect", "ошибка"): return False
    return None

def completions(before, after):
    """Only explicit new completion rows, corroborated by saved graded answers."""
    notified = {(metadata(r)[0], metadata(r)[1]) for r in before
                if isinstance(r, dict) and r.get("kind") == MARKER}
    seen_ids = set()
    answers = {}
    for row in after:
        if not isinstance(row, dict): continue
        visit, attempt, event, question = metadata(row)
        if not visit or not attempt or not event or event in seen_ids: continue
        seen_ids.add(event)
        key = (visit, attempt)
        if row.get("kind") != MARKER:
            value = grade(row)
            if question and value is not None and str(row.get("chosen") or "").strip():
                fragment = urllib.parse.parse_qs(str(row.get("page") or "").partition("#")[2])
                try: revision = int((fragment.get("wt_r") or ["1"])[0])
                except ValueError: continue
                if revision > 0: answers.setdefault(key, {}).setdefault(question, {})[revision] = value
            continue
        if key in notified: continue
        # A completion marker must agree with the actual preceding stored answers.
        try:
            claim = json.loads(row["chosen"])
            total, correct, incorrect = claim["total"], claim["correct"], claim["incorrect"]
        except (ValueError, KeyError, TypeError): continue
        versions = claim.get("versions", {})
        if not isinstance(versions, dict) or any(type(v) is not int or v < 1 for v in versions.values()): continue
        history = answers.get(key, {})
        if not set(versions).issubset(history): continue
        actual = {q: revisions[versions.get(q, 1)] for q, revisions in history.items() if versions.get(q, 1) in revisions}
        if any(type(x) is not int for x in (total, correct, incorrect)): continue
        if not 0 < total <= 1000 or len(actual) != total: continue
        if sum(actual.values()) != correct or total - correct != incorrect: continue
        notified.add(key)
        yield row, total, correct, incorrect

def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL).decode("utf-8")

def rows_at(commit, path):
    try:
        value = json.loads(git("show", f"{commit}:{path}"))
        if not isinstance(value, list): raise ValueError("Non-list results")
        return value
    except subprocess.CalledProcessError:
        # A new lesson file does not exist in the previous commit.
        return []

def send(text):
    token = os.environ["BOT_TOKEN"].strip()
    chat = os.environ["CHAT_ID"].strip()
    if not token or not chat: raise SystemExit("Missing Telegram secrets.")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id":chat,"text":text[:4000]}).encode(),
        headers={"Content-Type":"application/json"})
    for n in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                if not json.load(r).get("ok"): raise SystemExit("Telegram API rejected notification.")
            print("Completion notification sent.", flush=True)
            return
        except urllib.error.HTTPError as e:
            if e.code == 429 and n < 2:
                retry = e.headers.get("Retry-After", "5")
                try: delay = min(45, max(1, int(retry)))
                except ValueError: delay = 5
                time.sleep(delay); continue
            raise SystemExit(f"Telegram HTTP {e.code}")
        except Exception:
            raise SystemExit("Telegram delivery could not be confirmed.")

def main():
    before, after = os.environ["BEFORE"], os.environ["AFTER"]
    if not before or before == "0"*40: raise SystemExit("Missing previous commit; refusing historical notifications.")
    git("rev-parse","--verify",before+"^{commit}")
    git("rev-parse","--verify",after+"^{commit}")
    files = git("diff","--name-only","-z","--diff-filter=AM",before,after,"--","results/").split("\0")
    count = 0
    for path in files:
        p = PurePosixPath(path).parts
        if len(p) != 3 or not path.endswith(".json"): continue
        older, newer = rows_at(before,path), rows_at(after,path)
        for row, total, good, bad in completions(older,newer):
            # QA fixtures must never message the teacher.
            if str(row.get("name","")).strip().casefold() in {"test","test123","cloudflaretest","system qa","wt qa"}: continue
            send("WE TALK — LESSON COMPLETED\n\n"
                 f"Student: {row.get('name',p[1])}\n"
                 f"Lesson: {row.get('lesson',p[2])}\n"
                 f"Date: {row.get('time','')}\n"
                 f"Answers: {total}/{total}\n"
                 f"Correct: {good}\nIncorrect: {bad}\nAccuracy: {good/total*100:.0f}%\n\n"
                 "https://results.we-talk.ru/")
            count += 1
    print(f"New verified completions: {count}", flush=True)

def self_test():
    def row(attempt, event, question="", correct=True, kind="Exercise", chosen="answer"):
        return {"kind":kind,"correct":correct,"chosen":chosen,
                "page":f"/lesson.html#wt_v=visit&wt_a={attempt}&wt_e={event}&wt_q={question}"}
    def marker(attempt,event,total,good,bad):
        return row(attempt,event,kind=MARKER,correct="",chosen=json.dumps(dict(total=total,correct=good,incorrect=bad)))
    a=row("a","e1","q1"); b=row("a","e2","q2",False); m=marker("a","e3",2,1,1)
    visit=row("","","",kind="WT_VISIT_V1")
    assert list(completions([], [visit])) == []
    assert list(completions([], [a])) == []
    assert list(completions([], [a,m])) == []
    assert list(completions([], [a,b,marker("a","bad",2,2,0)])) == []
    assert len(list(completions([a,b],[a,b,m]))) == 1
    assert list(completions([a,b,m],[a,b,m,marker("a","dup",2,1,1)])) == []
    assert len(list(completions([], [a,b,m,m,marker("a","dup",2,1,1)]))) == 1
    c=row("b","e4","q1"); d=marker("b","e5",1,1,0)
    assert len(list(completions([a,b,m],[a,b,m,c,d]))) == 1
    assert len(list(completions([], [a,b,m,c,d]))) == 2
    assert list(completions([], [a,row("b","other","q2"),m])) == []
    assert list(completions([], [row("a","blank","q1",chosen=""),b,m])) == []
    revised = row("a","e6","q1",False)
    revised["page"] += "&wt_r=2"
    revised_marker = marker("a","e7",2,0,2)
    revised_marker["chosen"] = json.dumps(dict(total=2,correct=0,incorrect=2,versions={"q1":2}))
    assert len(list(completions([], [revised,a,b,revised_marker]))) == 1
    assert len(list(completions([], [a,revised,b,m]))) == 1
    print("All 13 isolated completion checks passed; no Telegram calls made.")

if __name__ == "__main__":
    if "--self-test" in sys.argv: self_test()
    else: main()
