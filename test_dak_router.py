from dak_router import classify_branch, filename_title, originator, suggest_recipient


def test_each_branch():
    assert classify_branch("12/1/A", "ANNUAL LEAVE PLAN", "")[0] == "A"
    assert classify_branch("2158/G", "TRAINING EXERCISE", "")[0] == "G"
    assert classify_branch("77/Q", "DEMAND OF RATION AND CLOTHING", "")[0] == "Q"


def test_unclear_letter_goes_to_review():
    assert classify_branch(None, "GENERAL INSTRUCTIONS", "")[0] is None
    assert classify_branch(None, "LEAVE AND VEHICLE", "")[0] is None


def test_originator_drops_contact_lines():
    assert originator("Tele: 1234, HQ 1 Inf Bde, PIN 900001") == "HQ 1 Inf Bde, PIN 900001"


def test_recipient_must_be_unambiguous():
    users = [{"user_id": 1, "section": "G Ops", "appointment": "GSO2"},
             {"user_id": 2, "section": "Q", "appointment": "DAQMG"}]
    assert suggest_recipient("Q", users)["user_id"] == 2
    assert suggest_recipient("A", users) is None


def test_reference_list_is_not_a_sender():
    junk = "1 . Ref fwg, 1.1. This HQ letter No 7012/Q2 dt 23 Dec 2025."
    assert originator(junk).startswith("Not identified")


def test_abbreviations_and_q2_suffix():
    assert classify_branch("7012/101/Q2", "ATT OF VEHS", "")[0] == "Q"


def test_run_together_file_name_still_scores():
    name = "03ATTOFVEHSFORTHEPDFROM01JAN2026_Q2_searchable.pdf"
    assert classify_branch(None, filename_title(name), "")[0] == "Q"
