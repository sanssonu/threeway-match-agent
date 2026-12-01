"""Streamlit review queue.  Run:  uv run streamlit run app/review_app.py

Reads a queue built by ``python -m threeway.review build`` and writes reviewer actions to an
append-only log next to it. Showing a case never changes the system's decision; the reviewer's
action is recorded separately.
"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from threeway.extract.base import image_bytes
from threeway.review import ACTIONS, latest_actions, load_queue, pending, record_action

st.set_page_config(page_title="3-way match review", layout="wide")
st.title("3-way match: review queue")

queue_path = Path(
    st.sidebar.text_input("Queue file", os.environ.get("REVIEW_QUEUE", "data/review/queue.json"))
)
reviewer = st.sidebar.text_input("Reviewer", "")
if not queue_path.exists():
    st.error(f"No queue at {queue_path}. Build one with `python -m threeway.review build`.")
    st.stop()

log = queue_path.with_name("actions.jsonl")
cases = load_queue(queue_path)
done = latest_actions(log)

status_filter = st.sidebar.multiselect("Status", ["EXCEPTION", "NEEDS_REVIEW"], default=[])
codes = sorted({c for case in cases for c in case.reason_codes})
code_filter = st.sidebar.multiselect("Reason code", codes)
show_done = st.sidebar.checkbox("Show already-reviewed cases", value=False)
show_expected = st.sidebar.checkbox("Show expected status (synthetic data only)", value=False)

visible = cases if show_done else pending(cases, log)
if status_filter:
    visible = [c for c in visible if c.status.value in status_filter]
if code_filter:
    visible = [c for c in visible if set(code_filter) & set(c.reason_codes)]

c1, c2, c3 = st.columns(3)
c1.metric("In queue", len(cases))
c2.metric("Reviewed", len(done))
c3.metric("Pending", len(pending(cases, log)))

if not visible:
    st.success("Nothing to review with these filters.")
    st.stop()

labels = {
    f"{c.case_id}  [{c.status.value}]  {', '.join(c.reason_codes)}"
    + (f"  - {done[c.case_id].action}" if c.case_id in done else ""): c
    for c in visible
}
case = labels[st.selectbox("Case", list(labels))]

st.subheader(f"{case.case_id}: {case.status.value}")
if case.audit:
    st.warning("Audit sample: the system APPROVED this. Check it; Reject if it should not be paid.")
st.markdown(case.explanation or "_No explanation._")
if show_expected and case.expected_status:
    st.caption(f"Expected (ground truth): {case.expected_status.value}")

with st.expander("Evidence from the rules engine", expanded=False):
    st.json(case.evidence)

cols = st.columns(3)
for col, key in zip(cols, ("po", "grn", "invoice"), strict=True):
    col.markdown(f"**{key.upper()}**")
    path = Path(case.files.get(key, ""))
    if path.exists():
        col.image(image_bytes(path, dpi=110)[0], width="stretch")
    else:
        col.warning("file not found")

st.divider()
note = st.text_input("Note (optional)", key=f"note-{case.case_id}")
buttons = st.columns(len(ACTIONS))
for col, action in zip(buttons, ACTIONS, strict=True):
    if col.button(action.title(), key=f"{action}-{case.case_id}"):
        record_action(log, case.case_id, action, note, reviewer)
        st.rerun()
if case.case_id in done:
    a = done[case.case_id]
    st.info(f"Last action: {a.action} by {a.reviewer or 'unknown'} at {a.at}. {a.note}")
