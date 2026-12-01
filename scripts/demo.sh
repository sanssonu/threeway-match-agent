#!/usr/bin/env bash
# A paced walk-through for a screen recording (about 2 minutes). Press Enter between steps.
#   AWS_PROFILE=<profile> bash scripts/demo.sh
# Needs data/eval150 (see README "Try it") and, for step 4, `uv sync --extra app`.
set -u
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib AWS_REGION=${AWS_REGION:-ap-southeast-2}
D=data/eval150
say()  { printf '\n\033[1;36m# %s\033[0m\n' "$1"; }
step() { printf '\033[1;33m$ %s\033[0m\n' "$*"; read -r -p "" _; "$@"; }
agent() { uv run python -m threeway.agent --invoice "$D/$1/invoice.pdf" --pos "$D/$1/po.pdf" \
          --grns "$D/$1/grn.pdf" --engine nova-lite; }

clear
say "Models read, rules decide: a vision model extracts the three documents; a tested rules engine decides."
say "1/4  A clean triplet: PO + goods receipt + invoice agree"
step agent T0042-00000
say "2/4  An invoice that bills more than was received"
step agent T0042-00021
say "3/4  An invoice with a line that is not on the purchase order"
step agent T0042-00033
say "4/4  Everything uncertain goes to a person: the review queue (Ctrl+C to stop when done)"
step uv run python -m threeway.review build --data "$D" --engine nova-lite --audit 0.1
step uv run streamlit run app/review_app.py
