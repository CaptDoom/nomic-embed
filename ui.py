"""A simple local web interface for the Automatic Mail Management System."""

import base64
import mimetypes
from io import BytesIO
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from app import ingest_email_files
from ask import generate_reply_report
from ai_summary import summarise_letter, VERSION as SUMMARY_VERSION
from summary_display import summary_for_display
from search import search_letters
from auth import (
    SECURITY_QUESTIONS,
    authenticate_account,
    create_account,
    get_security_question,
    replace_account_holder_name,
    reset_password_with_security_answer,
)
from database import (
    create_database,
    get_email_details,
    get_reference_chain_by_letter_no,
    list_emails,
    find_saved_uploads,
    search_emails_by_subject,
)
from embeddings import build_embeddings
from pdf_ocr import is_pdf_encrypted, make_pdf_searchable, searchable_path
from reply_document import build_reply_docx
from draft_editor import render_draft_editor
from workflow import (
    distribute_saved_email,
    list_active_users,
    route_uploaded_email,
)
from workflow_ui import render_file_tracking
from presence import heartbeat, logout
from presence_ui import render_profile, render_activity


UPLOAD_DIR = Path("emails")
APP_LOGO = Path(__file__).resolve().parent / "assets" / "pine-strike-signallers.png"
ALLOWED_TYPES = ["docx", "doc", "pdf", "jpg", "jpeg"]


def show_system_title():
    """Render the application name in the standard centred heading style."""
    if APP_LOGO.is_file():
        logo = base64.b64encode(APP_LOGO.read_bytes()).decode("ascii")
        st.markdown(f'<div style="text-align:center"><img src="data:image/png;base64,{logo}" alt="Pine Strike Signallers" style="width:100px;height:100px;object-fit:contain"></div>', unsafe_allow_html=True)
    st.markdown(
        """
        <h1 style="font-family: Arial, sans-serif; font-weight: 700;
                   text-align: center; text-transform: uppercase;">
            AUTOMATIC MAIL MANAGEMENT SYSTEM
        </h1>
        """,
        unsafe_allow_html=True,
    )


def save_upload(uploaded_file):
    """Save an upload and report whether its source PDF was encrypted."""
    UPLOAD_DIR.mkdir(exist_ok=True)
    original_name = Path(uploaded_file.name).name
    content = uploaded_file.getvalue()

    is_pdf = Path(original_name).suffix.lower() == ".pdf"
    was_encrypted = is_pdf and is_pdf_encrypted(BytesIO(content))
    canonical_name = searchable_path(original_name).name if is_pdf else original_name
    target = UPLOAD_DIR / canonical_name

    if target.exists() and target.read_bytes() == content:
        return False, canonical_name, was_encrypted

    counter = 1
    while target.exists():
        stem = Path(canonical_name).stem
        if is_pdf and stem.lower().endswith("_searchable"):
            stem = stem[:-len("_searchable")]
            target = UPLOAD_DIR / f"{stem}_{counter}_searchable.pdf"
        else:
            target = UPLOAD_DIR / f"{stem}_{counter}{Path(canonical_name).suffix}"
        counter += 1

    if is_pdf:
        source_path = Path(original_name)
        temporary_source = UPLOAD_DIR / f".{source_path.stem}.uploading.pdf"
        temporary_source.write_bytes(content)
        try:
            generated = make_pdf_searchable(temporary_source)
            generated.replace(target)
        finally:
            temporary_source.unlink(missing_ok=True)
            searchable_path(temporary_source).unlink(missing_ok=True)
    else:
        target.write_bytes(content)
    return True, target.name, was_encrypted


def show_original_preview(details):
    """Display the original file when the browser supports that file type."""
    file_path = Path(details["source_filepath"])
    if not file_path.is_file():
        st.warning("The original file is no longer available at its saved location.")
        return

    extension = file_path.suffix.lower()
    content = file_path.read_bytes()
    if extension in {".jpg", ".jpeg"}:
        st.image(content, caption=details["source_filename"])
    elif extension == ".pdf":
        encoded_pdf = base64.b64encode(content).decode("utf-8")
        components.html(
            f'<iframe src="data:application/pdf;base64,{encoded_pdf}" width="100%" height="480"></iframe>',
            height=490,
        )
    else:
        st.caption("Word documents cannot be previewed directly in the browser. The extracted letter text is shown below; download the original file to open it in Word.")
        st.text(details["body"] or "No body text extracted.")

    mime_type = mimetypes.guess_type(details["source_filename"])[0] or "application/octet-stream"
    st.download_button(
        f"Download original {details['source_filename']}",
        data=content,
        file_name=details["source_filename"],
        mime=mime_type,
        key=f"download_{details['email_id']}",
    )


@st.dialog("Original letter viewer")
def show_letter_window(letter_no):
    letters = get_reference_chain_by_letter_no(letter_no)
    if not letters:
        st.warning("No letter was found with that letter number.")
        return

    st.caption(f"Showing {len(letters)} linked letter(s), including the selected reference.")
    for index, details in enumerate(letters):
        expanded = index == 0
        with st.expander(f"{details['letter_no']} - {details['date'] or 'Date unavailable'}", expanded=expanded):
            st.write(f"**Subject:** {details['subject'] or 'Unknown'}")
            show_original_preview(details)


@st.dialog("Original letter viewer")
def show_selected_letter_window(email_id):
    details = get_email_details(email_id)
    if not details:
        st.warning("The selected letter was not found.")
        return

    st.write(f"**Letter number:** {details['letter_no']}")
    st.write(f"**Subject:** {details['subject'] or 'Unknown'}")
    st.caption(f"Date: {details['date'] or 'Unknown'}")
    show_original_preview(details)


def show_login_page():
    """Render login and account-creation forms before protected app content."""
    show_system_title()
    _, login_panel, _ = st.columns([1, 1.15, 1])
    with login_panel:
        _show_account_forms()


def _show_account_forms():
    """Keep all authentication fields in the same compact, responsive panel."""
    st.caption("Sign in with an authorised local account to continue")

    account_message = st.session_state.pop("account_created_message", None)
    if account_message:
        st.success(account_message)

    login_tab, create_tab, forgot_tab = st.tabs(
        ["Login", "Create account", "Forgot password"]
    )

    with login_tab:
        with st.form("login_form"):
            username = st.text_input("Username", key="login_username")
            password = st.text_input(
                "Password",
                type="password",
                key="login_password",
            )
            submitted = st.form_submit_button(
                "Login",
                type="primary",
                use_container_width=True,
            )
        if submitted:
            account = authenticate_account(username, password)
            if account:
                st.session_state["presence_token"] = account["session_token"]
                st.session_state["authenticated_user_id"] = account["user_id"]
                st.session_state["authenticated_username"] = account["username"]
                st.session_state["authenticated_display_name"] = account["display_name"]
                st.session_state["authenticated_appointment"] = account["appointment"]
                st.session_state["authenticated_section"] = account["section"]
                st.session_state["authenticated_role"] = account["role"]
                st.rerun()
            else:
                st.error("Invalid username or password.")

    with create_tab:
        with st.form("create_account_form"):
            display_name = st.text_input(
                "Full name",
                key="create_display_name",
            )
            new_username = st.text_input(
                "Create username",
                key="create_username",
            )
            new_password = st.text_input(
                "Create password",
                type="password",
                key="create_password",
            )
            confirm_password = st.text_input(
                "Confirm password",
                type="password",
                key="confirm_password",
            )
            appointment = st.text_input(
                "Appointment/designation",
                placeholder="CO, Q Officer, Adjutant, Dealing Clerk",
                key="create_appointment",
            )
            section = st.text_input(
                "Section/branch",
                placeholder="Command, Q Branch, Administration",
                key="create_section",
            )
            security_question = st.selectbox(
                "Security question",
                SECURITY_QUESTIONS,
                key="create_security_question",
            )
            security_answer = st.text_input(
                "Security answer",
                type="password",
                help="Remember the exact answer. It is stored securely and cannot be displayed later.",
                key="create_security_answer",
            )
            create_submitted = st.form_submit_button(
                "Create account",
                use_container_width=True,
            )
        if create_submitted:
            if new_password != confirm_password:
                st.error("Passwords do not match.")
            else:
                try:
                    account = create_account(
                        new_username,
                        new_password,
                        security_question,
                        security_answer,
                        display_name,
                        appointment,
                        section,
                    )
                    st.session_state["account_created_message"] = (
                        f"Account '{account['username']}' created. You can now log in."
                    )
                    st.rerun()
                except ValueError as error:
                    st.error(str(error))

    with forgot_tab:
        recovery_username = st.text_input(
            "Username",
            key="recovery_username",
        )
        question = (
            get_security_question(recovery_username)
            if recovery_username.strip()
            else None
        )
        if recovery_username.strip() and not question:
            st.info(
                "Recovery is unavailable for this username. The account may not exist "
                "or may have been created before security questions were enabled."
            )
        if question:
            st.write(f"**Security question:** {question}")
            with st.form("forgot_password_form"):
                recovery_answer = st.text_input(
                    "Security answer",
                    type="password",
                    key="recovery_answer",
                )
                replacement_password = st.text_input(
                    "New password",
                    type="password",
                    key="replacement_password",
                )
                replacement_confirmation = st.text_input(
                    "Confirm new password",
                    type="password",
                    key="replacement_confirmation",
                )
                reset_submitted = st.form_submit_button(
                    "Reset password",
                    use_container_width=True,
                )
            if reset_submitted:
                if replacement_password != replacement_confirmation:
                    st.error("Passwords do not match.")
                else:
                    try:
                        was_reset = reset_password_with_security_answer(
                            recovery_username,
                            recovery_answer,
                            replacement_password,
                        )
                        if was_reset:
                            st.success("Password reset successfully. You can now log in.")
                        else:
                            st.error("The security answer is incorrect.")
                    except ValueError as error:
                        st.error(str(error))


def main():
    # Streamlit may be launched from any working directory. Always initialise
    # the schema at the project-absolute database path before rendering tabs.
    create_database()
    st.set_page_config(page_title="Automatic Mail Management System", page_icon=str(APP_LOGO) if APP_LOGO.is_file() else "M", layout="wide")

    if not st.session_state.get("authenticated_user_id") or not st.session_state.get("presence_token"):
        show_login_page()
        st.stop()

    try:
        user_id = heartbeat(st.session_state["presence_token"])
        if user_id != st.session_state["authenticated_user_id"]:
            raise ValueError("Session mismatch")
    except ValueError:
        st.session_state.clear()
        st.rerun()

    with st.sidebar:
        st.caption(
            f"Signed in as **{st.session_state.get('authenticated_display_name', st.session_state['authenticated_username'])}**"
        )
        st.caption(
            f"{st.session_state.get('authenticated_appointment', 'Unassigned')} · "
            f"{st.session_state.get('authenticated_section', 'Unassigned')}"
        )
        render_profile(st.session_state["presence_token"], st.session_state["authenticated_user_id"])
        with st.expander("Change appointment holder"):
            st.caption(
                "Replace the outgoing person's name. The username, password, "
                "appointment and section remain unchanged."
            )
            with st.form("replace_account_holder_form"):
                replacement_name = st.text_input(
                    "New user's full name",
                    placeholder="Enter the incoming appointment holder's name",
                )
                replace_name = st.form_submit_button(
                    "Replace previous name", use_container_width=True
                )
            if replace_name:
                try:
                    updated_account = replace_account_holder_name(
                        st.session_state["authenticated_user_id"],
                        replacement_name,
                    )
                    st.session_state["authenticated_display_name"] = (
                        updated_account["display_name"]
                    )
                    st.success("Appointment holder name updated.")
                    st.rerun()
                except ValueError as error:
                    st.error(str(error))
        if st.button("Logout", use_container_width=True):
            logout(st.session_state["presence_token"])
            for key in list(st.session_state.keys()):
                del st.session_state[key]
            st.rerun()
        st.divider()
        if st.button("📥 Inbox and file tracking", use_container_width=True):
            st.session_state["sidebar_page"] = "inbox"
            st.rerun()
        if st.button("🏠 Main workspace", use_container_width=True):
            st.session_state["sidebar_page"] = "main"
            st.rerun()

    workspace, activity = st.columns([3, 1])
    with activity:
        render_activity(st.session_state["presence_token"])
    with workspace:
        render_workspace()


def safe_letter_summary(email_id, language="English"):
    try:
        with st.spinner("Creating the AI summary (cached summaries open immediately)..."):
            return summary_for_display(email_id, language)
    except (RuntimeError, ValueError) as error:
        return str(error)


def filter_saved_letters(letters, query):
    terms = (query or "").casefold().split()
    return [
        letter for letter in letters
        if all(term in ((letter.get("subject") or "") + " " +
                        (letter.get("letter_no") or "")).casefold() for term in terms)
    ]


def render_saved_letter_sender(saved_letter):
    """Send only the letter selected in Explore, without a second selector."""
    st.markdown("### Send a letter from the saved database")
    st.caption(f"Selected: {saved_letter['letter_no']} — {saved_letter['subject'] or 'No subject'}")
    saved_recipients = list_active_users(
        exclude_user_id=st.session_state["authenticated_user_id"]
    )
    if saved_recipients:
        st.caption(
            "Press an appointment once to send the letter immediately. "
            "Press additional appointments to send them independent copies."
        )
        saved_recipient_columns = st.columns(min(3, len(saved_recipients)))
        for index, recipient in enumerate(saved_recipients):
            if saved_recipient_columns[
                index % len(saved_recipient_columns)
            ].button(
                (
                    f"{recipient['appointment']}\n\n"
                    f"{recipient['display_name']} · {recipient['section']}"
                ),
                key=(
                    f"send_saved_{saved_letter['email_id']}_"
                    f"{recipient['user_id']}"
                ),
                use_container_width=True,
            ):
                try:
                    sent, skipped = distribute_saved_email(
                        saved_letter["email_id"],
                        st.session_state["authenticated_user_id"],
                        [recipient["user_id"]],
                    )
                    if sent:
                        st.success(
                            f"Letter sent to {recipient['appointment']} "
                            f"({recipient['display_name']}) as file "
                            f"#{sent[0]['case_id']}."
                        )
                    elif skipped:
                        st.warning(
                            "This letter has already been sent to that appointment."
                        )
                except Exception as error:
                    st.error(str(error))
    else:
        st.warning("No other active appointment account is available.")


def render_workspace():
    show_system_title()
    st.caption("Local document ingestion and grounded offline AI answers")

    if st.session_state.get("sidebar_page") == "inbox":
        render_file_tracking(st.session_state["authenticated_user_id"])
        return

    upload_tab, explore_tab, download_tab = st.tabs(
        ["Upload letters", "Explore letters", "Find original file"]
    )

    with upload_tab:
        st.subheader("Upload and send letters")
        summary_language = st.radio("Summary language", ["English", "Hinglish"], horizontal=True, key="upload_summary_language")
        uploader_version = st.session_state.get("uploader_version", 0)
        files = st.file_uploader(
            "Choose DOCX, DOC, PDF, JPG, or JPEG files",
            type=ALLOWED_TYPES,
            accept_multiple_files=True,
            key=f"letter_uploader_{uploader_version}",
        )
        if files:
            progress = st.status("Processing uploaded letters — please wait...", expanded=True)
            try:
                progress.write("Saving files and reading documents (OCR for scanned PDFs)...")
                saved = []
                existing = []
                encrypted_names = []
                for uploaded_file in files:
                    was_saved, filename, was_encrypted = save_upload(uploaded_file)
                    (saved if was_saved else existing).append(filename)
                    if was_encrypted:
                        encrypted_names.append(filename)

                with st.spinner("Applying PDF OCR, extracting metadata, and updating the local search index..."):
                    progress.write("Extracting letter details and updating the search index...")
                    new_paths = [UPLOAD_DIR / filename for filename in saved]
                    result = ingest_email_files(new_paths)
                    processed_ids = [
                        document["email_id"]
                        for document in result.get("processed_documents", [])
                    ]
                    indexed = build_embeddings(processed_ids)

                encrypted_results = []
                for filename in encrypted_names:
                    unlocked_path = UPLOAD_DIR / filename
                    if unlocked_path.is_file():
                        encrypted_results.append({
                            "name": filename,
                            "data": unlocked_path.read_bytes(),
                        })

                uploaded_documents = []
                progress.write("Creating AI summaries of the uploaded letters...")
                uploaded_names = set(saved + existing)
                documents = {item["email_id"]: item for item in result.get("processed_documents", [])}
                for item in find_saved_uploads([UPLOAD_DIR / name for name in existing]):
                    documents.setdefault(item["email_id"], item)
                for document in documents.values():
                    if document["filename"] not in uploaded_names:
                        continue
                    details = get_email_details(document["email_id"])
                    safe_stem = "".join(
                        character
                        if character.isalnum() or character in {"-", "_"}
                        else "_"
                        for character in Path(document["filename"]).stem
                    ).strip("_")
                    uploaded_documents.append({
                        "email_id": document["email_id"],
                        "filename": document["filename"],
                        "letter_no": details["letter_no"],
                        "subject": details["subject"] or "No subject",
                        "ai_summary": safe_letter_summary(document["email_id"], summary_language),
                        "summary_version": SUMMARY_VERSION + ":details-v1:" + summary_language,
                        "reply_download_name": (
                            f"{safe_stem or 'letter'}_draft_reply.docx"
                        ),
                    })

                st.session_state["last_upload_result"] = {
                    "message": (
                        f"Processed {result['emails_found']} supported document(s); "
                        f"indexed {indexed} letter body/bodies."
                    ),
                    "saved": saved,
                    "existing": existing,
                    "encrypted_results": encrypted_results,
                    "uploaded_documents": uploaded_documents,
                    "generated_outputs": [],
                }
                # Changing the widget key creates a fresh empty uploader after
                # successful processing.
                st.session_state["uploader_version"] = uploader_version + 1
                progress.update(label="Upload processing completed", state="complete", expanded=False)
                st.rerun()
            except RuntimeError as error:
                progress.update(label="Processing failed — see the error below", state="error")
                st.error(str(error))

        previous_result = st.session_state.get("last_upload_result")
        if previous_result:
            st.success(previous_result["message"])
            if previous_result["saved"]:
                st.caption("Added: " + ", ".join(previous_result["saved"]))
            if previous_result["existing"]:
                st.caption("Already present: " + ", ".join(previous_result["existing"]))

            encrypted_results = previous_result["encrypted_results"]
            if encrypted_results:
                st.markdown("### Encrypted PDFs")
                st.info(
                    "Encryption was detected. The protected upload was removed after "
                    "processing; download the unlocked searchable copy below."
                )
                for item in encrypted_results:
                    st.download_button(
                        f"Download unlocked {item['name']}",
                        data=item["data"],
                        file_name=item["name"],
                        mime="application/pdf",
                        key=f"encrypted_download_{item['name']}",
                    )

            uploaded_documents = previous_result.get("uploaded_documents", [])
            if uploaded_documents:
                st.markdown("### AI summaries of uploaded letters")
                for document in uploaded_documents:
                    if document.get("summary_version") != SUMMARY_VERSION + ":details-v1:" + summary_language:
                        refreshed = get_email_details(document["email_id"])
                        if refreshed:
                            document["subject"] = refreshed["subject"] or "No subject"
                            document["letter_no"] = refreshed["letter_no"]
                        document["ai_summary"] = safe_letter_summary(document["email_id"], summary_language)
                        document["summary_version"] = SUMMARY_VERSION + ":details-v1:" + summary_language
                    with st.expander(f"{document['subject']} — {document['letter_no']}", expanded=True):
                        st.text(document.get("ai_summary") or "Summary is not available. Retry from Explore Letters.")
                st.markdown("#### Send letter to appointment")
                uploaded_options = {
                    (
                        f"{item['subject']} | {item['letter_no']} | "
                        f"{item['filename']}"
                    ): item
                    for item in uploaded_documents
                }
                selected_upload_label = next(iter(uploaded_options)) if len(uploaded_options) == 1 else st.selectbox(
                    "Choose which uploaded letter to send", uploaded_options,
                    key="selected_uploaded_letter_action")
                selected_upload = uploaded_options[selected_upload_label]

                recipients = list_active_users(
                    exclude_user_id=st.session_state["authenticated_user_id"]
                )
                if recipients:
                    st.caption(
                        "Select the appointment that should receive this letter. "
                        "Every active account is shown below."
                    )
                    recipient_columns = st.columns(min(3, len(recipients)))
                    for index, recipient in enumerate(recipients):
                        button_label = (
                            f"{recipient['appointment']}\n\n"
                            f"{recipient['display_name']} · {recipient['section']}"
                        )
                        if recipient_columns[index % len(recipient_columns)].button(
                            button_label,
                            key=(
                                f"route_upload_{selected_upload['email_id']}_"
                                f"{recipient['user_id']}"
                            ),
                            use_container_width=True,
                        ):
                            try:
                                case_id = route_uploaded_email(
                                    selected_upload["email_id"],
                                    st.session_state["authenticated_user_id"],
                                    recipient["user_id"],
                                )
                                st.success(
                                    f"Letter sent to {recipient['appointment']} "
                                    f"({recipient['display_name']}) as file #{case_id}."
                                )
                            except Exception as error:
                                st.error(str(error))

                else:
                    st.warning(
                        "Create another active account with an appointment before "
                        "sending this letter."
                    )

                if st.button(
                    "Create draft reply",
                    key=f"upload_reply_{selected_upload['email_id']}",
                    use_container_width=True,
                ):
                    outputs = previous_result.setdefault("generated_outputs", [])
                    output = next(
                        (
                            item for item in outputs
                            if item["email_id"] == selected_upload["email_id"]
                        ),
                        None,
                    )
                    if output is None:
                        output = dict(selected_upload)
                        outputs.append(output)
                    output.pop("reply_error", None)
                    try:
                        with st.spinner("Creating the formatted draft reply..."):
                            output["reply"], _ = generate_reply_report(
                                selected_upload["email_id"]
                            )
                            output["reply_docx"] = build_reply_docx(output["reply"])
                    except RuntimeError as error:
                        output["reply_error"] = str(error)
                    st.rerun()

            generated_outputs = [
                item for item in previous_result.get("generated_outputs", [])
                if item.get("reply") or item.get("reply_error")
            ]
            if generated_outputs:
                st.markdown("### Generated outputs")
                st.caption(
                    "AI-generated draft replies should be reviewed before use."
                )
                for item in generated_outputs:
                    with st.expander(
                        f"{item['subject']} - {item['letter_no']}",
                        expanded=True,
                    ):
                        if item.get("reply"):
                            render_draft_editor(item)
                        if item.get("reply_error"):
                            st.warning("Draft reply: " + item["reply_error"])


    with explore_tab:
        from explore_ui import render_explore
        try:
            render_explore(safe_letter_summary)
        except (PermissionError, ValueError) as error:
            st.error(str(error))
    

    with download_tab:
        st.subheader("Find and view original letters")
        search_method = st.radio(
            "Search using",
            ["Letter/reference number", "Subject or meaning"],
            horizontal=True,
        )

        if search_method == "Letter/reference number":
            letter_no = st.text_input(
                "Letter or reference number",
                placeholder="9099/gen/t",
                key="download_letter",
            )
            if st.button(
                "Open original letter viewer",
                disabled=not letter_no.strip(),
                key="open_by_letter_number",
            ):
                show_letter_window(letter_no.strip())
        else:
            subject_query = st.text_input(
                "Subject, keywords or description",
                placeholder="Medical advance",
                key="download_subject",
            )
            if st.button(
                "Search letters",
                disabled=not subject_query.strip(),
                key="search_by_subject",
            ):
                try:
                    with st.spinner("Searching saved letters..."):
                        matches, message = search_letters(subject_query, st.session_state["authenticated_user_id"])
                except PermissionError as error:
                    matches, message = [], str(error)
                st.session_state["subject_search"] = {
                    "query": subject_query.strip(),
                    "results": matches,
                    "message": message,
                }

            previous_subject_search = st.session_state.get("subject_search", {})
            if previous_subject_search.get("query") == subject_query.strip():
                st.caption(previous_subject_search.get("message", ""))
            subject_results = (
                previous_subject_search.get("results", [])
                if previous_subject_search.get("query") == subject_query.strip()
                else []
            )
            if subject_results:
                result_options = {
                    (
                        f"{item['subject']} | {item['letter_no']} | "
                        f"{item['date']} | ID {item['email_id']}"
                    ): item["email_id"]
                    for item in subject_results
                }
                selected_result = st.selectbox(
                    "Matching letters",
                    result_options,
                    key="selected_subject_result",
                )
                if st.button("Open selected original", key="open_subject_result"):
                    show_selected_letter_window(result_options[selected_result])
            elif (
                subject_query.strip()
                and previous_subject_search.get("query") == subject_query.strip()
            ):
                st.info("No letters were found with that subject.")


if __name__ == "__main__":
    main()
