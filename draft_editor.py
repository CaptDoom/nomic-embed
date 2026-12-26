"""Session-local editing for generated replies, without changing the source letter."""
import hashlib
import streamlit as st
from reply_document import build_reply_docx
from reply_cleanup import clean_reply


def render_draft_editor(item):
    if not item.get("clean_heading_format"):
        item["reply"] = clean_reply(item["reply"])
        item["edited_reply"] = clean_reply(item.get("edited_reply", item["reply"]))
        item["editor_source"] = item["reply"]
        item["reply_docx"] = build_reply_docx(item["edited_reply"])
        item["clean_heading_format"] = True
    original = item["reply"]
    revision = hashlib.sha256(original.encode()).hexdigest()[:16]
    key = f"reply_editor_v2_{item['email_id']}_{revision}"
    if item.get("editor_source") != original:
        item["edited_reply"] = original
        item["editor_source"] = original
        item["reply_docx"] = build_reply_docx(original)
    st.markdown("#### Edit draft reply")
    st.caption("Edit the text, then click Save draft changes before downloading. Edits are kept in this session; the original letter is unchanged.")
    with st.form(f"{key}_form"):
        edited = st.text_area("Reply draft", value=item["edited_reply"], height=400, key=key)
        saved = st.form_submit_button("Save draft changes")
    if saved:
        if not edited.strip():
            st.warning("The draft cannot be empty. Your previous saved version is unchanged.")
        else:
            document = build_reply_docx(edited)
            item["edited_reply"] = edited
            item["reply_docx"] = document
            st.success("Draft changes saved. The Word download now contains your edits.")
    st.download_button(
        "Download saved Word reply", data=item["reply_docx"],
        file_name=item["reply_download_name"],
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        key=f"download_reply_docx_{item['email_id']}",
    )
