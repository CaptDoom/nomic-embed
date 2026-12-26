"""Small independent UI fragments; never trigger document processing."""
import base64
from datetime import timezone, timedelta
import html

import streamlit as st
from presence import heartbeat, list_activity, save_photo, remove_photo


def _avatar(person):
    if person["photo"]:
        encoded = base64.b64encode(person["photo"]).decode("ascii")
        return f'<img alt="Profile photo" width="48" height="48" style="border-radius:50%;object-fit:cover" src="data:image/jpeg;base64,{encoded}">'
    initials = "".join(word[0] for word in person["name"].split()[:2]).upper()
    return f'<span style="font-size:24px">{html.escape(initials)}</span>'


@st.fragment
def render_profile(token, user_id):
    try:
        person = next(row for row in list_activity(token) if row["user_id"] == user_id)
        st.markdown(_avatar(person) + " &nbsp; " + html.escape(person["name"]), unsafe_allow_html=True)
        if st.session_state.pop("profile_photo_saved", False):
            st.success("Profile photo saved. The upload selection has been cleared.")
        if st.session_state.pop("profile_photo_removed", False):
            st.success("Profile photo removed. Your initials are shown instead.")
        with st.expander("Change profile photo" if person["photo"] else "Add profile photo"):
            upload_version = st.session_state.get("profile_photo_upload_version", 0)
            if person["photo"] and st.button("Remove current photo", key="remove_profile_photo"):
                remove_photo(token)
                st.session_state["profile_photo_upload_version"] = upload_version + 1
                st.session_state["profile_photo_removed"] = True
                st.rerun(scope="fragment")
            st.caption("Choose a new photo below to replace your current one." if person["photo"] else "Upload a photo for your account.")
            with st.form("profile_photo_form"):
                uploaded = st.file_uploader(
                    "JPG or PNG · maximum 5 MB", type=["jpg", "jpeg", "png"],
                    key=f"profile_photo_upload_{upload_version}",
                )
                submitted = st.form_submit_button("Save profile photo")
            if submitted:
                if uploaded is None:
                    st.warning("Choose a photo first.")
                else:
                    save_photo(token, uploaded.getvalue())
                    # A new widget identity clears only the selection, not the saved photo.
                    # Keep the original selection when validation or saving fails.
                    st.session_state["profile_photo_upload_version"] = upload_version + 1
                    st.session_state["profile_photo_saved"] = True
                    st.rerun(scope="fragment")
    except ValueError as error:
        st.error(str(error))


@st.fragment(run_every="30s")
def render_activity(token):
    st.subheader("Users and Login Status")
    st.caption("Your office · Indian Standard Time · updates every 30 seconds")
    try:
        heartbeat(token)
        people = list_activity(token)
    except ValueError:
        st.session_state.clear()
        st.rerun()
    st.markdown('''<style>
    @keyframes presence-blink {50% {opacity:.35}}
    .presence-online {color:#16803c;animation:presence-blink 1.5s infinite}
    .presence-offline {color:#dc2626}
    @media (prefers-reduced-motion: reduce) {.presence-online {animation:none}}
    </style>''', unsafe_allow_html=True)
    for person in people:
        status = "Online" if person["online"] else "Offline"
        css = "presence-online" if person["online"] else "presence-offline"
        last = person["last_login"]
        stamp = (last.replace(tzinfo=timezone.utc).astimezone(timezone(timedelta(hours=5, minutes=30)))
                 .strftime("%d-%m-%Y %I:%M:%S %p") if last else "Not logged in yet")
        with st.container(border=True):
            st.markdown(f'{_avatar(person)} <strong>{html.escape(person["name"])}</strong><br>'
                        f'{html.escape(person["appointment"])}<br>'
                        f'🖥️ <span class="{css}">●</span> {status}<br>'
                        f'<small>Last login: {stamp}</small>', unsafe_allow_html=True)
    st.caption("Online means recent app contact. Closed browsers may take up to 2½ minutes to appear offline.")
