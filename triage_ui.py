"""Review panel for automatic letter triage."""
import streamlit as st

from dak_router import confirm_and_send, correct_fields, get_triage, load_rules, triage_email
from database import get_email_details
from reply_document import build_reply_docx
from workflow import list_active_users


def render_triage(documents, user_id):
    st.markdown("### Inward triage")
    st.caption("Suggestions only. Check branch, recipient and draft before sending.")
    rules = load_rules()
    users = {u["user_id"]: u for u in list_active_users(exclude_user_id=user_id)}
    for doc in documents:
        eid = doc["email_id"]
        item = get_triage(eid)
        if not item:
            # Classify only; the AI draft is created on demand so the page opens fast.
            with st.spinner(f"Classifying: {doc['filename']}"):
                item = triage_email(eid, user_id, draft=False)
        suggested = item.get("suggested_branch") or item["branch"]
        confirmed = item.get("confirmed_branch")
        tag = f"{suggested} Branch" if suggested else "Needs review"
        if confirmed:
            tag += f" (confirmed {confirmed})"
        with st.expander(f"[{tag}] {doc['subject']} - {doc['letter_no']}", expanded=True):
            st.text(f"Received from : {item['received_from']}\n"
                    f"Addressed to  : {item['addressed_to']}\n"
                    f"Reply goes to : {item['received_from']}\n"
                    f"Confidence    : {item['confidence']} ({item['reasons']})")
            details = get_email_details(eid)
            number = "" if details["letter_no"] == "Unknown" else details["letter_no"]
            with st.form(f"triage_fix_{eid}"):
                st.caption("Check against the original. Scans are often misread.")
                sender = st.text_input("Received from (comma-separated lines)", details["sender"])
                letter_no = st.text_input("Letter number", number)
                date = st.text_input("Date", details["date"])
                subject = st.text_input("Subject", details["subject"])
                if st.form_submit_button("Save corrections and redraft"):
                    try:
                        correct_fields(eid, sender, letter_no, date, subject, actor_user_id=user_id)
                        triage_email(eid, user_id, redraft=True)
                        st.rerun()
                    except ValueError as error:
                        st.error(str(error))
            codes = list(rules)
            branch = st.selectbox(
                "Branch", codes,
                index=codes.index(suggested) if suggested else None,
                format_func=lambda c: rules[c]["name"], key=f"triage_branch_{eid}")
            ids = list(users)
            suggested_user = item["suggested_user_id"]
            recipients = st.multiselect(
                "Mark to (one or more accounts)", ids,
                default=[suggested_user] if suggested_user in ids else [],
                format_func=lambda i: users[i]["label"], key=f"triage_to_{eid}")
            if item["draft_error"]:
                st.warning(item["draft_error"])
            if st.button("Regenerate draft" if item["draft"] else "Generate draft",
                         key=f"triage_retry_{eid}"):
                with st.spinner("Creating the AI draft..."):
                    triage_email(eid, user_id, redraft=True)
                st.rerun()
            text = st.text_area("Reply draft", item["draft"] or "", height=320, key=f"triage_text_{eid}_{item['updated_at']}")
            if text.strip():
                st.download_button("Download Word draft", build_reply_docx(text),
                                   file_name=doc["reply_download_name"], key=f"triage_docx_{eid}")
            if st.button("Confirm and send", key=f"triage_send_{eid}",
                         disabled=not (branch and recipients)):
                try:
                    case_ids = confirm_and_send(eid, user_id, recipients, branch, text)
                    st.success("Sent as file(s) #" + ", #".join(str(c) for c in case_ids) + ".")
                except (ValueError, PermissionError) as error:
                    st.error(str(error))
