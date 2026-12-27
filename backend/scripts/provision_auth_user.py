"""Provision a local client or administrator account from a backend shell."""

import argparse
from getpass import getpass

from backend.app.core.config import settings
from backend.app.services.authentication import AuthenticationService


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", choices=("ADMIN", "CLIENT_ADMIN", "CLIENT_USER"), required=True)
    parser.add_argument("--client-name", required=True)
    parser.add_argument(
        "--client-id",
        help="Add a client account to an existing client instead of creating one.",
    )
    args = parser.parse_args()
    password = getpass("Password (12+ characters): ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        parser.error("passwords do not match")
    service = AuthenticationService(settings.database_url)
    try:
        user_id = service.provision_user(
            email=args.email,
            password=password,
            role=args.role,
            client_name=args.client_name,
            client_id=args.client_id,
        )
    finally:
        service.close()
    print(f"Provisioned {args.role} account {args.email} (user {user_id}).")


if __name__ == "__main__":
    main()
