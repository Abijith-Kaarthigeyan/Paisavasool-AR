import os
from google_auth_oauthlib.flow import InstalledAppFlow

# The required Gmail API scopes for reading, sending, and modifying emails.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
]


def main() -> None:
    # Resolve paths relative to this script
    script_dir = os.path.dirname(os.path.abspath(__file__))
    client_secrets_file = os.path.abspath(
        os.path.join(
            script_dir,
            "..",
            "client_secret_766015602050-hqquqututl36p1b91vg9pl9vv4d4vtvq.apps.googleusercontent.com.json",
        )
    )
    print(f"Loading client secrets from: {client_secrets_file}")

    # Initialize the OAuth flow
    flow = InstalledAppFlow.from_client_secrets_file(client_secrets_file, SCOPES)

    # Run the local server to authorization
    print("Opening browser for OAuth2 authorization... please grant permissions.")
    creds = flow.run_local_server(port=0)

    # Save token.json in the parent directory (ar-service)
    token_file = os.path.abspath(os.path.join(script_dir, "..", "token.json"))
    with open(token_file, "w") as token:
        token.write(creds.to_json())

    print(f"\nSuccess! 'token.json' has been created at: {token_file}")


if __name__ == "__main__":
    main()
