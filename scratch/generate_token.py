from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

# The required Gmail API scopes for reading, sending, and modifying emails.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
]


def main() -> None:
    client_secrets_file = (
        Path(__file__).resolve().parent
        / "client_secret_766015602050-mhc04vm122qcua3ln39952bep61k3r4v.apps.googleusercontent.com.json"
    )
    print(f"Loading client secrets from: {client_secrets_file}")

    # Initialize the OAuth flow
    flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets_file), SCOPES)

    # Run the local server to authorization
    print("Opening browser for OAuth2 authorization... please grant permissions.")
    creds = flow.run_local_server(port=0)

    # Save token.json
    with open("token.json", "w") as token:
        token.write(creds.to_json())

    print("\nSuccess! 'token.json' has been created in your ar-service directory.")


if __name__ == "__main__":
    main()
