"""Run once on your own computer to make YT_ANALYTICS_TOKEN_JSON.

    pip install google-auth-oauthlib
    python scripts/authorize_analytics.py client_secret.json

client_secret.json is the "Desktop app" OAuth client from Google Cloud. Never commit it.
"""
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

from yt_api import SCOPES


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    flow = InstalledAppFlow.from_client_secrets_file(sys.argv[1], SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    print("\nCopy everything below into the GitHub secret YT_ANALYTICS_TOKEN_JSON:\n")
    print(creds.to_json())


if __name__ == "__main__":
    main()
