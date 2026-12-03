#!/bin/bash
cd /home/claude/hackathonwin-/.cache/wt-merge && PYTHONUTF8=1 timeout 300 /home/claude/hackathonwin-/.venv/bin/python scripts/seed_admin_demo.py --port $WEB_PORT && node /home/claude/hackathonwin-/.cache/vid2/v3/capture3.mjs
