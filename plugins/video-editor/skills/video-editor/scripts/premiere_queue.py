#!/usr/bin/env python3
"""Premiere queue: one Claude chat (or the editor) uses Premiere at a time; the rest wait in line.
State lives in ~/.editing-kit/premiere_queue.json (machine-local, not in git). Plain python3 (3.9), no venv needed.

AUTOMATIC (hooks in ~/.claude/settings.json, every chat on this Mac):
  hook-pre    PreToolUse on mcp__premiere-pro__*: takes Premiere for this chat if it's free (or already ours),
              otherwise DENIES the call, puts the chat in line and tells it to run `wait` in the background.
  hook-stop   Stop (end of every turn): if this chat holds Premiere, release it and hand it to the next in line.
  Chat ids are the Claude Code session_id the hooks receive. The editor's hold ("editor") is never released by a hook.

MANUAL:
  premiere_queue.py status                         who holds Premiere, who is waiting
  premiere_queue.py acquire <id> "<job>"           take Premiere if free, else join the line (HOLDER / WAITING #n)
  premiere_queue.py release <id>                   give it up; prints NEXT <id> "<job>" or FREE
  premiere_queue.py leave <id>                     drop out of the line without holding
  premiere_queue.py wait <id> [max_minutes=240]    block until <id> is the holder (run it in the BACKGROUND:
                                                   the chat is woken when it exits); exits 0 = your turn, 3 = gave up
  premiere_queue.py editor-hold ["<job>"]             the editor is working in Premiere by hand (holder = editor)
  premiere_queue.py editor-release                    the editor is done; prints NEXT ... or FREE
  premiere_queue.py handoff <from> <to> ["<job>"]  <from> holds it: pass it straight to <to> without giving it to the line
                                                   (the editor gave one chat priority: handoff <chat> editor at the end of a turn,
                                                   handoff editor <chat> to start the next one; editor-release when they're done)

A chat holder that hasn't touched Premiere for 30 min is treated as gone (crashed or abandoned) and skipped.
The editor's hold never expires on its own; after 12 h it is shown as STALE."""
import fcntl, json, os, sys, time
P = os.environ.get("PREMIERE_QUEUE_FILE") or os.path.expanduser("~/.editing-kit/premiere_queue.json")  # env override for tests
IDLE_S = 30 * 60

def load_lock():
    os.makedirs(os.path.dirname(P), exist_ok=True)
    f = open(P, "a+"); fcntl.flock(f, fcntl.LOCK_EX); f.seek(0); txt = f.read()
    st = json.loads(txt) if txt.strip() else {}
    st.setdefault("holder", None); st.setdefault("queue", [])
    return f, st

def save(f, st):
    f.seek(0); f.truncate(); json.dump(st, f, indent=1); f.flush(); fcntl.flock(f, fcntl.LOCK_UN); f.close()

def ago(t): m = int((time.time() - t) / 60); return f"{m // 60}h{m % 60:02d}m ago"

def idle(h):  # a chat holder that stopped touching Premiere long ago
    return h and h["id"] != "editor" and time.time() - h.get("touched", h["since"]) > IDLE_S

def promote(st):
    """Holder leaves: next in line becomes holder. Returns the new holder or None."""
    st["holder"] = None
    if st["queue"]:
        n = st["queue"].pop(0); n["since"] = n["touched"] = time.time(); st["holder"] = n
    return st["holder"]

def show(st):
    h = st["holder"]
    if h:
        note = "  STALE (>12h, ask the editor)" if time.time() - h["since"] > 12 * 3600 else ("  IDLE (>30 min, will be skipped)" if idle(h) else "")
        print(f"HOLDER {h['id']} \"{h['job']}\" since {ago(h['since'])}{note}")
    else: print("FREE")
    for i, q in enumerate(st["queue"], 1): print(f"WAITING #{i} {q['id']} \"{q['job']}\" since {ago(q['since'])}")

def acquire(st, sid, job):
    """Returns (True, None) if sid now holds Premiere, else (False, position)."""
    if idle(st["holder"]) and st["holder"]["id"] != sid: promote(st)
    h = st["holder"]
    if h is None or h["id"] == sid:
        now = time.time()
        st["holder"] = {"id": sid, "job": job or (h or {}).get("job", ""), "since": h["since"] if h else now, "touched": now}
        st["queue"] = [q for q in st["queue"] if q["id"] != sid]
        return True, None
    if all(q["id"] != sid for q in st["queue"]): st["queue"].append({"id": sid, "job": job, "since": time.time()})
    return False, [q["id"] for q in st["queue"]].index(sid) + 1

def hook_pre():
    try: d = json.load(sys.stdin)
    except Exception: return  # can't parse: let the call through rather than break Premiere
    sid = d.get("session_id") or "unknown"
    job = f"chat {sid[:8]} in {os.path.basename(d.get('cwd') or '') or '?'}"
    f, st = load_lock()
    try:
        ok, pos = acquire(st, sid, (st["holder"] or {}).get("job") if (st["holder"] or {}).get("id") == sid else job)
        h = st["holder"]
    finally: save(f, st)
    if ok: return
    me = os.path.abspath(__file__)
    reason = (f"Premiere is in use by {'the editor (working by hand)' if h['id'] == 'editor' else 'another Claude chat'}: \"{h['job']}\" "
              f"(since {ago(h['since'])}). This chat is #{pos} in line (premiere_queue, video-editor skill, 'One Premiere user at a time'). Do NOT retry Premiere tools now. "
              f"Tell the editor you're waiting, do any offline work, then run this with Bash run_in_background=true so you're woken on your turn: "
              f"python3 {me} wait {sid}")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))

def hook_stop():
    try: d = json.load(sys.stdin)
    except Exception: return
    sid = d.get("session_id")
    if not sid: return
    f, st = load_lock()
    try:
        st["queue"] = st["queue"]  # waiting entries stay: a chat in line keeps its place across turns
        if st["holder"] and st["holder"]["id"] == sid: n = promote(st)
        else: return
    finally: save(f, st)
    msg = f"Premiere released; handed to next in line: \"{n['job']}\"" if n else "Premiere released (free)"
    print(json.dumps({"systemMessage": msg}))

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "hook-pre": return hook_pre()
    if cmd == "hook-stop": return hook_stop()
    if cmd == "wait":
        sid = sys.argv[2]; limit = time.time() + 60 * float(sys.argv[3] if len(sys.argv) > 3 else 240)
        while time.time() < limit:
            f, st = load_lock()
            try:
                if idle(st["holder"]) and st["holder"]["id"] != sid: promote(st)
                h = st["holder"]; mine = h and h["id"] == sid
                if mine: h["touched"] = time.time()
            finally: save(f, st)
            if mine: print(f"YOUR TURN: Premiere is yours ({sid}). Go ahead with the Premiere work."); return
            if h is None:  # free and we're not queued anymore: try to take it
                f, st = load_lock()
                try: ok, _ = acquire(st, sid, "")
                finally: save(f, st)
                if ok: print(f"YOUR TURN: Premiere is free and now yours ({sid})."); return
            time.sleep(20)
        print("GAVE UP waiting (time limit); check `premiere_queue.py status` and ask the editor."); sys.exit(3)
    f, st = load_lock()
    try:
        if cmd == "status": show(st)
        elif cmd in ("acquire", "editor-hold"):
            sid = "editor" if cmd == "editor-hold" else sys.argv[2]
            job = (sys.argv[2] if cmd == "editor-hold" and len(sys.argv) > 2 else sys.argv[3] if len(sys.argv) > 3 else "")
            ok, pos = acquire(st, sid, job)
            print(f"HOLDER {sid}" if ok else f"WAITING #{pos}  holder: {st['holder']['id']} \"{st['holder']['job']}\"")
        elif cmd in ("release", "editor-release"):
            sid = "editor" if cmd == "editor-release" else sys.argv[2]
            if st["holder"] and st["holder"]["id"] == sid:
                n = promote(st); print(f"NEXT {n['id']} \"{n['job']}\"  (now holder; its background `wait` wakes it)" if n else "FREE")
            else: print(f"NOT HOLDER (holder is {st['holder']['id'] if st['holder'] else 'nobody'})")
        elif cmd == "handoff":
            frm, to = sys.argv[2], sys.argv[3]
            if st["holder"] and st["holder"]["id"] == frm:
                now = time.time(); st["holder"] = {"id": to, "job": sys.argv[4] if len(sys.argv) > 4 else st["holder"]["job"], "since": now, "touched": now}
                st["queue"] = [q for q in st["queue"] if q["id"] != to]; print(f"HOLDER {to}")
            else: print(f"NOT HOLDER (holder is {st['holder']['id'] if st['holder'] else 'nobody'})")
        elif cmd == "leave":
            st["queue"] = [q for q in st["queue"] if q["id"] != sys.argv[2]]; print("LEFT")
        else: print(__doc__); sys.exit(2)
    finally: save(f, st)

if __name__ == "__main__": main()
