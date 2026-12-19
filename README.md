# Daily Tablet Tracker — GitHub JSON storage

This Streamlit app reads and writes one plain-text JSON file in a GitHub repository:
`data/tablet_tracker.json`.

It does not use a database. Every successful save creates a Git commit, so GitHub keeps file history and earlier versions can be restored.

## 1. Create a GitHub repository
1. Create a **private** repository on GitHub (recommended because this contains personal medication records).
2. Add `app.py` and `requirements.txt` from this project.
3. You do not need to create the `data` folder manually; the app creates the JSON file through GitHub's Contents API on first save.

## 2. Create a GitHub token
1. GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens.
2. Generate a token limited to this repository.
3. Under Repository permissions, set **Contents: Read and write**.
4. Copy the token. Do not put it in `app.py` or commit it to GitHub.

## 3. Deploy to Streamlit Cloud
1. Go to https://share.streamlit.io/ and deploy the repository.
2. Select `app.py` as the main file.
3. Open the deployed app's Settings → Secrets.
4. Add the following, replacing the values:

```toml
[github]
owner = "YOUR_GITHUB_USERNAME_OR_ORG"
repo = "YOUR_REPOSITORY_NAME"
branch = "main"
token = "github_pat_REPLACE_WITH_YOUR_TOKEN"
```

5. Save secrets and reboot the app.

## How it works
- Family member profiles are separate.
- Each tablet gets a permanent unique ID.
- Renaming or archiving a tablet does not delete old marks.
- Morning, Afternoon and Night can be selected for each tablet.
- Daily marks are saved in `data/tablet_tracker.json` in GitHub.
- Each save is a Git commit; use the repository's file history to view or restore earlier versions.
- The sidebar provides JSON backup download and restore.

## Important limitations and privacy
- GitHub is being used as file storage, not as a database. The JSON file is still hosted by GitHub, so this is not offline/local-only storage.
- A private repository is strongly recommended. Anyone with access to the deployed app can view and edit the shared family records; the app's person selector is not authentication.
- If two people save at almost exactly the same time, GitHub can reject one update as a conflict. Reload the latest data and re-enter that change. Avoid simultaneous editing.
- GitHub commits retain history, but do not rely on that as your only backup. Download the JSON backup regularly and store it somewhere safe.
- Do not commit the token to the repository or expose it in app code. Keep it only in Streamlit Secrets.
- This app is a record-keeping checklist, not a medication reminder or medical advice system.
