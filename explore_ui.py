"""Searchable saved-letter list using the shared context-menu picker."""
from hashlib import sha256
import streamlit as st
from letter_picker import pick_letter
from letter_mailbox import mailbox_lists, delete_from_my_mailbox
from database import get_email_details
from workflow import list_active_users, distribute_saved_email
from search import search_letters
from presence import heartbeat


def render_explore(summary_callback):
    user_id = heartbeat(st.session_state.get("presence_token"))
    rows = [row for row in mailbox_lists(user_id)["all"] if row.get("email_id")]
    recipients = list_active_users(exclude_user_id=user_id)
    st.subheader("Saved letters")
    with st.expander(f"Total unique files: {len(rows)} — click to search or view", expanded=True):
        query = st.text_input("Search saved letters by subject or letter number", key="explore_letter_search")
        if st.button("Search letters", key="explore_smart_search", disabled=not query.strip()):
            matches, message = search_letters(query, user_id)
            st.session_state["explore_search_result"] = {"query": query, "ids": [r["email_id"] for r in matches], "message": message}
        result = st.session_state.get("explore_search_result", {})
        visible = rows
        if query.strip():
            if result.get("query") == query and "ids" in result:
                visible = [r for r in rows if r["email_id"] in result["ids"]]
                st.caption(result["message"])
            else:
                terms = query.casefold().split()
                visible = [r for r in rows if all(t in (r["subject"]+' '+r["letter_no"]).casefold() for t in terms)]
        st.caption("Double-click to read. Right-click for Properties, Delete, Send to or Summarize letter. Delete removes only your copy from your lists.")
        revision = sha256(str([(r['key'], r['subject']) for r in visible]).encode()).hexdigest()[:16]
        event = pick_letter(visible, key=f"explore_picker_{user_id}_{revision}", recipients=[
            {"user_id": u["user_id"], "label": f"{u['appointment']} — {u['display_name']}"} for u in recipients
        ]) if visible else None
        if not visible:
            st.info("No matching letters found.")
    key = event.get("key") if isinstance(event, dict) else event
    selected = next((r for r in visible if r["key"] == key), None)
    if selected is None:
        return
    action = event.get("action") if isinstance(event, dict) else "read"
    if action == "delete":
        delete_from_my_mailbox(st.session_state.get("presence_token"), [key])
        st.rerun()
    if action == "send":
        if event.get("recipient_id") not in {u["user_id"] for u in recipients}:
            raise PermissionError("Recipient is not available.")
        event_id = event.get("event_id")
        if event_id and st.session_state.get("explore_handled_send") != event_id:
            sent, skipped = distribute_saved_email(selected["email_id"], user_id, [event["recipient_id"]])
            st.session_state["explore_handled_send"] = event_id
            st.session_state["explore_send_message"] = "Letter sent." if sent else "Letter already sent to this user."
        st.success(st.session_state.get("explore_send_message", "Send request handled."))
    elif action == "summarize":
        st.markdown("### AI summary")
        st.caption(selected["subject"])
        language = st.radio("Summary language", ["English", "Hinglish"], horizontal=True, key=f"explore_summary_language_{selected['email_id']}")
        st.text(summary_callback(selected["email_id"]) if language == "English" else summary_callback(selected["email_id"], language="Hinglish"))
    elif action == "read":
        details = get_email_details(selected["email_id"])
        if details:
            st.write(f"**Subject:** {details['subject'] or 'No subject'}")
            st.text(details["body"] or "No body text extracted.")
