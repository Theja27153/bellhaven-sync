"""Review app. Run with:  streamlit run app.py

Shows each pending proposal with its evidence. Approve writes to the CRM (via apply.py).
Reject only records the decision. Nothing else in the app writes anything.
"""
import os

import streamlit as st

import apply
import store
from crm import BASE

TOKEN = os.environ.get("CRM_TOKEN", "")
TYPE_HELP = {
    "UPDATE": "Fix name/address/care type to match the website",
    "REPARENT": "Move to the Bellhaven parent (SOP: no revenue or no AR)",
    "CHOW": "SOP: revenue AND AR, so create a new account and link the old one",
    "CHOW_EXISTING": "SOP: revenue AND AR, so link the old account to the existing new-owner account",
    "DUPLICATE": "Mark the losing copy Inactive and point it to the survivor",
    "CREATE": "On the website, but no CRM account yet",
    "ORPHAN_REVIEW": "Under Bellhaven, but no longer on the website",
}
SHOW_FIELDS = ["name", "parent_name", "billing_street", "billing_city", "billing_state", "billing_zip",
               "care_type", "status", "lifetime_revenue", "outstanding_ar", "chow_current_account",
               "duplicate_of_account", "note"]


def crm_link(account_id):
    return f"{BASE}/crm/{TOKEN}/accounts/{account_id}"


def show_changes(p):
    before = p["crm_before"] or {}
    rows = [{"field": k, "before": str(before.get(k, "")), "after": str(v)}
            for k, v in p["changes"].items()]
    if rows:
        st.markdown("**Changes to this account**")
        st.table(rows)
    if p["create"]:
        st.markdown("**New account to create**" + (" (step 1 of the CHOW)" if p["type"] == "CHOW" else ""))
        st.table([{"field": k, "value": str(v)} for k, v in p["create"].items()])
    if p["move_contacts"]:
        st.markdown(f"**Contacts moved to the survivor:** {', '.join(p['move_contacts'])}")


def show_proposal(p):
    st.markdown(f"### {p['title']}")
    st.caption(f"{p['type']}: {TYPE_HELP.get(p['type'], '')}   ·   key {p['key']}")
    if p.get("last_error"):
        st.error(f"Last attempt failed: {p['last_error']}")

    left, right = st.columns(2)
    with left:
        st.markdown("**Website evidence**")
        w = p["website"]
        if w:
            st.write(f"{w['name']}  \n{w['street']}  \n{w['city']}, {w['state']} {w['zip']}  \n"
                     f"Care: {', '.join(w['care_offerings'])}")
            st.markdown(f"[Open website page]({w['source_url']})")
        else:
            st.write("Not on the Bellhaven website.")
    with right:
        st.markdown("**Current CRM record**")
        a = p["crm_before"]
        if a:
            st.table([{"field": f, "value": str(a.get(f, ""))} for f in SHOW_FIELDS if a.get(f) not in ("", None)])
            st.markdown(f"[Open in CRM browser]({crm_link(a['account_id'])})  ·  `{a['account_id']}`")
        else:
            st.write("No CRM account.")

    show_changes(p)
    st.markdown(f"**Match:** score {p['score'] if p['score'] is not None else 'n/a'}. {p['reason']}")
    st.markdown(f"**SOP:** {p['sop']}")

    approve_col, reject_col, _ = st.columns([1, 1, 4])
    if approve_col.button("✅ Approve", key="a" + p["key"], type="primary"):
        ok, result = apply.approve(p)
        st.session_state["flash"] = (ok, p["title"], result)
        st.rerun()
    if reject_col.button("❌ Reject", key="r" + p["key"]):
        apply.reject(p)
        st.session_state["flash"] = (True, p["title"] + " (rejected)", {})
        st.rerun()
    st.divider()


def main():
    st.set_page_config(page_title="Bellhaven CRM review", layout="wide")
    st.title("Bellhaven ownership sync: review queue")
    st.caption("Nothing is written to the CRM until you click Approve.")

    if "flash" in st.session_state:
        ok, title, result = st.session_state.pop("flash")
        (st.success if ok else st.error)(f"{title}: {result}" if result else title)

    counts = store.counts()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Pending", counts.get("pending", 0))
    c2.metric("Approved", counts.get("approved", 0))
    c3.metric("Rejected", counts.get("rejected", 0))
    c4.metric("Failed (retry)", counts.get("failed", 0))

    view = st.sidebar.radio("Show", ["Pending", "Decided"])
    if view == "Decided":
        for d in reversed(store.decided()):
            st.markdown(f"**{d['decision'].upper()}** · {d['title']} · {d['decided_at']}")
            st.caption(str(d["result"]))
            # A reviewer can undo a reject. Approved changes are already in the CRM, so they can't be reopened.
            if d["decision"] == "rejected" and st.button("↩ Reopen", key="o" + d["key"]):
                store.reopen(d["key"])
                st.session_state["flash"] = (True, d["title"] + " reopened, back in the pending queue", {})
                st.rerun()
        return

    pending = store.pending()
    types = sorted({p["type"] for p in pending})
    chosen = st.sidebar.multiselect("Type", types, default=types)
    for t in types:
        st.sidebar.caption(f"{t}: {TYPE_HELP.get(t, '')}")
    shown = [p for p in pending if p["type"] in chosen]
    if not shown:
        st.info("Queue is empty. Run `python run_pipeline.py` to look for new changes.")
    for p in shown:
        show_proposal(p)


main()
