#!/bin/sh
# Paperwatch demo: one full sweep, end to end, no human touches.
# Deterministic + offline: uses demo/feed.xml and the mock LLM backend.
#   ./demo.sh
# For a real (live arXiv + real LLM) run instead, see README.md.
set -e
cd "$(dirname "$0")"
rm -f STOP
python3 -m paperwatch run --demo --llm mock
echo ""
echo "--- library ---"
find library -name '*.md' | sort
echo "--- quarantine ---"
find quarantine -name '*.txt' | sort
echo "--- brief ---"
ls briefs/
echo "--- status ---"
python3 -m paperwatch status
