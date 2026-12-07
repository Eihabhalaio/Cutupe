"""Cutupe AI launcher.

Cutupe AI is a desktop control panel for managing a YouTube live stream from
OBS, with an AI assistant that coaches the broadcast in real time.

Setup (first run):
  1. pip install -r requirements.txt
  2. Enable OBS WebSocket:  OBS > Tools > WebSocket Server Settings > Enable.
     Set a password there and copy it into the app's Settings tab.
  3. Create YouTube OAuth credentials (Desktop app) in Google Cloud Console and
     download the JSON as  data/client_secret.json  next to this file.
     Enable the "YouTube Data API v3" for that project.
  4. Run:  python main.py
"""

from app import CutupeApp


def main() -> None:
    CutupeApp().mainloop()


if __name__ == "__main__":
    main()
