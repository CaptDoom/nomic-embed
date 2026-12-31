"""Create the first Super Admin from the local machine only.

Set DAAK_SETUP_TOKEN to a local secret, run this script, and enter the token
when asked. Passwords are read with getpass and are never printed.
"""
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import auth
from database import create_database


def main():
    create_database()
    if len(os.environ.get("DAAK_SETUP_TOKEN", "")) < 8:
        raise SystemExit("Set DAAK_SETUP_TOKEN to at least 8 characters first.")
    username = input("Super Admin username: ").strip()
    password = getpass.getpass("Password: ")
    display_name = input("Display name: ").strip() or username
    appointment = input("Appointment: ").strip()
    section = input("Section/branch: ").strip()
    print("Security questions:")
    for index, question in enumerate(auth.SECURITY_QUESTIONS, 1):
        print(f"  {index}. {question}")
    number = input("Choose question number: ").strip()
    question = auth.SECURITY_QUESTIONS[int(number) - 1]
    answer = getpass.getpass("Security answer: ")
    token = getpass.getpass("Setup token: ")
    account = auth.provision_super_admin(
        username, password, question, answer, display_name, appointment, section,
        setup_token=token,
    )
    print(f"Created {account['role']} account: {account['username']}")


if __name__ == "__main__":
    main()
