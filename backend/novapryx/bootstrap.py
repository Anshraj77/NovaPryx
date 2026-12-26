from argparse import ArgumentParser
from getpass import getpass

from fastapi import HTTPException
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy.dialects.postgresql import insert

from novapryx.db import api_engine, set_identity, transaction
from novapryx.identity import create_workspace, new_password_hash, normalize_email
from novapryx.models import LeadSettings, User
from novapryx.schemas import CreateWorkspace
from novapryx.workflows.leads import Intake, intake


def main() -> None:
    parser = ArgumentParser(description="Create an initial NovaPryx administrator and workspace.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument(
        "--seed-demo", action="store_true", help="Queue synthetic leads with delivery disabled."
    )
    args = parser.parse_args()
    try:
        email = normalize_email(TypeAdapter(EmailStr).validate_python(args.email))
        workspace = CreateWorkspace(name=args.workspace)
    except ValidationError:
        parser.error("Enter a valid email and a workspace name between 1 and 80 characters.")
    password = getpass("New password: ")
    if password != getpass("Confirm password: "):
        parser.error("Passwords do not match.")
    try:
        password_hash = new_password_hash(password)
    except HTTPException as exc:
        raise SystemExit(exc.detail) from None
    engine = api_engine()
    try:
        with transaction(engine) as db:
            user_id = db.scalar(
                insert(User)
                .values(email=email, password_hash=password_hash)
                .on_conflict_do_nothing(index_elements=[User.email])
                .returning(User.id)
            )
            if user_id is None:
                parser.error("That email already has an account.")
            set_identity(db, user_id)
            created = create_workspace(db, workspace.name, user_id)
            if args.seed_demo:
                db.add(
                    LeadSettings(workspace_id=created.id, slack_enabled=False, email_enabled=False)
                )
                for lead in (
                    Intake(
                        name="Morgan Ellis",
                        email="morgan@example.org",
                        company="Example Design Studio",
                        consent=True,
                        fit=True,
                        budget=True,
                        timing=True,
                        specificity=True,
                        notes="We have approval for a pilot this month to review inquiries.",
                    ),
                    Intake(
                        name="Sam Rivera",
                        email="sam@example.org",
                        company="Example Workshop",
                        notes="We're gathering information for a future project.",
                    ),
                ):
                    intake(db, created.id, user_id, lead, "demo")
    finally:
        engine.dispose()
    print(f"Administrator created for {workspace.name}.")
    if args.seed_demo:
        print(
            "Two synthetic leads queued. Slack and email delivery are disabled in this workspace."
        )


if __name__ == "__main__":
    main()
