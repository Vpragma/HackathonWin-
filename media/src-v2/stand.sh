#!/bin/bash
# Учебный стенд (заглушка модели) из worktree codex/night: выбирает свободные порты, выполняет команду, гасит стенд.
# Команда получает адрес интерфейса в WEB_PORT.
WT=/home/claude/hackathonwin-/.cache/wt-night
V=/home/claude/hackathonwin-/.cache/vid2
BASE=$(python3 - <<'PY'
import socket
for b in range(8600, 9000, 10):
    ok = True
    for p in range(b, b + 6):
        s = socket.socket()
        try: s.bind(("127.0.0.1", p))
        except OSError: ok = False
        finally: s.close()
    if ok: print(b); break
PY
)
cd "$WT"
export HW_PORT_BASE=$BASE HW_TZ_DATA_DIR=work/tz/data-v2 HW_TZ_CLOUD_MODEL=0 HW_STAFF_NO_PASSWORD=1 AGENT_LLM_PROVIDER=stub PYTHONUTF8=1
export HW_DATA_DIR=$V/data-run
rm -rf "$HW_DATA_DIR"; mkdir -p "$HW_DATA_DIR"
setsid /home/claude/hackathonwin-/.venv/bin/python -u scripts/dev.py --stub --dev --no-browser > $V/stand.log 2>&1 &
PID=$!
trap 'kill -TERM -$PID 2>/dev/null; for i in 1 2 3 4 5 6; do kill -0 $PID 2>/dev/null || break; sleep 1; done; kill -KILL -$PID 2>/dev/null' EXIT
for i in $(seq 1 120); do
  if curl -sf "http://127.0.0.1:$((BASE+1))/health" >/dev/null && curl -sf "http://127.0.0.1:$((BASE+4))/health" >/dev/null && curl -sf "http://127.0.0.1:$((BASE+5))/tz" >/dev/null; then echo "stand up on $BASE after ${i}s"; break; fi
  if ! kill -0 $PID 2>/dev/null; then echo "stand died"; tail -20 $V/stand.log; exit 1; fi
  sleep 1
done
export WEB_PORT=$((BASE+5))
"$@"
