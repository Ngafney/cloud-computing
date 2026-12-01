#!/usr/bin/env python3
"""Create (or reset) a StudyPartner sign-in account. Admin only: there is no self sign-up.

    python scripts/create_user.py --email student@example.com
    python scripts/create_user.py --email student@example.com --reset     # set a new password

The password is typed at a hidden prompt (at least 10 characters) and only its
PBKDF2 hash is stored, in the private data bucket at db/users/<email>.json.
The bucket name is read from the deployed stack's outputs (or pass --bucket).

Needs: pip install -r scripts/requirements.txt   and AWS credentials (CloudShell has them).
"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402

_common.use_backend_code()


def ask_password(minimum: int, maximum: int) -> str:
    password = getpass.getpass(f"Password for the new account (at least {minimum} characters): ")
    if len(password) < minimum:
        _common.fail(f"The password must have at least {minimum} characters.")
    if len(password) > maximum:
        _common.fail(f"The password must have at most {maximum} characters.")
    if getpass.getpass("Type it again: ") != password:
        _common.fail("The two passwords are not the same. Nothing was changed.")
    return password


def main() -> int:
    parser = argparse.ArgumentParser(description="Create or reset a StudyPartner sign-in account.")
    parser.add_argument("--email", required=True, help="e-mail address the person signs in with")
    parser.add_argument("--stack", default=_common.default_stack(), help="stack name (default: studypartner)")
    parser.add_argument("--bucket", default=None, help="data bucket name (skips the stack lookup)")
    parser.add_argument("--reset", action="store_true",
                        help="set a new password for an existing account (keeps their courses)")
    _common.add_aws_arguments(parser)
    args = parser.parse_args()

    from studypartner import auth
    from studypartner.repo import S3Repo
    from studypartner.storage import S3Storage

    email = auth.normalise_email(args.email)
    if email is None:
        _common.fail(f"'{args.email}' does not look like an e-mail address.")

    session = _common.make_session(args.profile, args.region)
    bucket = args.bucket or _common.stack_outputs(session, args.stack).get("DataBucketName")
    if not bucket:
        _common.fail(f"The stack '{args.stack}' has no DataBucketName output. Pass --bucket instead.")
    repo = S3Repo(S3Storage(bucket, args.region, client=session.client("s3")))

    try:
        existing = repo.get_user(email)
        if existing and not args.reset:
            _common.fail(f"An account for {email} already exists. Use --reset to set a new password.")
        if args.reset and not existing:
            print(f"No account for {email} yet; creating it.")

        password = ask_password(auth.MIN_PASSWORD_LENGTH, auth.MAX_PASSWORD_LENGTH)
        if existing:
            # Keep the user id: all of this person's courses and lectures are stored under it.
            user = dict(existing, password_hash=auth.hash_password(password))
            repo.save_user(user)
            repo.clear_login_failures(email)
            print(f"\nPassword updated for {email} (user id {user['user_id']}).")
        else:
            user = auth.new_user_record(email, password)
            if not repo.create_user(user):      # conditional write: never overwrites
                _common.fail(f"An account for {email} was created by someone else just now. Nothing was changed.")
            print(f"\nAccount created for {email} (user id {user['user_id']}).")
    except SystemExit:
        raise
    except Exception as exc:
        hint = _common.credential_hint(exc)
        _common.fail(hint or f"Could not write to the bucket '{bucket}': {type(exc).__name__}: {exc}")

    print("Give the e-mail address and the password to that person through a private channel.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
