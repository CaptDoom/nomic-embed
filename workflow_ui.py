"""Simple inbox, sent letters and saved-letter register."""
import streamlit as st
from hashlib import sha256
from database import get_email_details
from letter_mailbox import mailbox_lists, delete_from_my_mailbox
from letter_picker import pick_letter


def _show_letters(rows, key, collapse_table=False):
    if not rows:
        st.info("No letters in this list yet.")
        return
    columns = ("letter_no", "subject", "date", "from_user", "to_user", "sent_at", "saved_at")
    table_rows = [{field: row.get(field, "") for field in columns} for row in rows]
    if collapse_table:
        # Reset positional selection when the visible records or their order change.
        revision = sha256("|".join(row["key"] for row in rows).encode()).hexdigest()[:16]
        with st.expander(f"Total unique files: {len(rows)} — click to view list", expanded=False):
            st.caption("Double-click a subject to read. Right-click for Delete or Properties. Keyboard: Enter to read; Shift+F10 for the menu.")
            event = pick_letter(rows, key=f"mailbox_table_{key}_{revision}")
        delete_requested = isinstance(event, dict) and event.get("action") == "delete"
        selected_key = event.get("key") if delete_requested else event
        selected = next((row for row in rows if row["key"] == selected_key), None)
        if selected is None:
            st.info("Open Total unique files and double-click a letter to read its contents here.")
            return
        if delete_requested:
            try:
                delete_from_my_mailbox(st.session_state.get("presence_token"), [selected["key"]])
                st.session_state["mailbox_deleted_message"] = "Letter removed from your lists. Other users' copies are unchanged."
                st.rerun()
            except (ValueError, PermissionError) as error:
                st.error(str(error))
            return
    else:
        st.dataframe(table_rows, use_container_width=True, hide_index=True)
        options = {f"{row['letter_no']} — {row['subject']} | {row['key']}": row for row in rows}
        label = st.selectbox("Select a letter to read", options, key=f"mailbox_{key}")
        selected = options[label]
    if selected["email_id"]:
        details = get_email_details(selected["email_id"])
        if details:
            st.write(f"**Subject:** {details['subject'] or 'No subject'}")
            st.text(details["body"] or "No readable letter text is available.")
    else:
        st.caption("Legacy manual file record; no uploaded letter is linked.")
    if collapse_table:
        return
    st.caption("Delete removes this letter from all your mailbox lists only. Other users and the original document are unaffected.")
    confirmed = st.checkbox("Confirm removal from my lists", key=f"mailbox_confirm_{key}_{selected['key']}")
    if st.button("Delete from my lists", disabled=not confirmed,
                 key=f"mailbox_delete_{key}_{selected['key']}"):
        try:
            delete_from_my_mailbox(st.session_state.get("presence_token"), [selected["key"]])
            st.session_state["mailbox_deleted_message"] = "Letter removed from your lists. Other users' copies are unchanged."
            st.rerun()
        except (ValueError, PermissionError) as error:
            st.error(str(error))


def render_file_tracking(user_id):
    st.subheader("Letters")
    message = st.session_state.pop("mailbox_deleted_message", None)
    if message:
        st.success(message)
    try:
        lists = mailbox_lists(user_id)
    except PermissionError as error:
        st.error(str(error))
        return
    st.caption(
        "My Inbox shows letters received by you; Files Sent shows letters you sent. "
        "All Files includes the shared office's saved letters and your sent/received records. "
        "Each letter is counted once in each list, even if it was sent several times."
    )
    inbox, sent, all_files = st.tabs([
        f"My Inbox ({len(lists['inbox'])})",
        f"Files Sent ({len(lists['sent'])})",
        f"All Files ({len(lists['all'])})",
    ])
    with inbox:
        _show_letters(lists["inbox"], "inbox", collapse_table=True)
    with sent:
        _show_letters(lists["sent"], "sent", collapse_table=True)
    with all_files:
        _show_letters(lists["all"], "all", collapse_table=True)


def render_workflow(user_id):
    render_file_tracking(user_id)
