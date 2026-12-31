"""Create the first KnowledgeGuard administrator account interactively."""
import getpass

from database import create_user, initialize_database


def main():
    initialize_database()
    print("Create the first KnowledgeGuard administrator")
    username = input("Username: ").strip()
    full_name = input("Full name: ").strip()
    password = getpass.getpass("Password (minimum 12 characters): ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        raise SystemExit("Passwords do not match. No account was created.")
    try:
        user_id = create_user(
            username=username,
            full_name=full_name,
            password=password,
            role="administrator",
        )
    except Exception as exc:
        raise SystemExit(f"Could not create administrator: {exc}")
    print(f"Administrator account created. User ID: {user_id}")


if __name__ == "__main__":
    main()