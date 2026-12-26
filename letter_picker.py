"""Local double-click letter picker; no external scripts or document uploads."""
from pathlib import Path
import streamlit.components.v1 as components

_picker = components.declare_component(
    "letter_double_click_picker", path=str(Path(__file__).parent / "letter_picker")
)


def pick_letter(rows, key, recipients=None):
    fields = ("key", "subject", "letter_no", "date", "from_user", "to_user", "sent_at", "saved_at")
    return _picker(rows=[{field: str(row.get(field) or "") for field in fields} for row in rows], recipients=recipients, key=key, default=None)
