import streamlit as st
import requests
import json
import base64
import uuid
import pandas as pd

from datetime import datetime, date
from zoneinfo import ZoneInfo


# ============================================================
# PAGE CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Family Tablet Tracker",
    page_icon="💊",
    layout="wide"
)

st.title("💊 Family Tablet Tracker")
st.caption("Manage family tablets and track daily status updates.")

SLOTS = ["Morning", "Afternoon", "Night"]
TIMEZONE = ZoneInfo("Asia/Kolkata")
GITHUB_FILE_PATH = "data/tablet_tracker.json"


# ============================================================
# DEFAULT DATA
# ============================================================

def empty_data():
    return {
        "schema_version": 2,
        "members": [],
        "tablets": {},
        "records": {}
    }


# ============================================================
# NORMALIZE DATA
# Supports older JSON files without descriptions.
# ============================================================

def normalize_data(data):

    if not isinstance(data, dict):
        data = empty_data()

    data.setdefault("schema_version", 2)
    data.setdefault("members", [])
    data.setdefault("tablets", {})
    data.setdefault("records", {})

    if not isinstance(data["members"], list):
        data["members"] = []

    if not isinstance(data["tablets"], dict):
        data["tablets"] = {}

    if not isinstance(data["records"], dict):
        data["records"] = {}

    normalized_members = []

    for member in data["members"]:

        if isinstance(member, str):
            normalized_members.append({
                "id": str(uuid.uuid4()),
                "name": member
            })

        elif isinstance(member, dict):
            member.setdefault("id", str(uuid.uuid4()))
            member.setdefault("name", "Unnamed")
            normalized_members.append(member)

    data["members"] = normalized_members

    for member in data["members"]:

        member_id = str(member["id"])

        if not isinstance(data["tablets"].get(member_id), list):
            data["tablets"][member_id] = []

        for tablet in data["tablets"][member_id]:

            if not isinstance(tablet, dict):
                continue

            tablet.setdefault("id", str(uuid.uuid4()))
            tablet.setdefault("name", "Unnamed tablet")
            tablet.setdefault("description", "")
            tablet.setdefault("active", True)

            schedule = tablet.get("schedule", {})

            if isinstance(schedule, list):
                schedule = {
                    slot: slot in schedule
                    for slot in SLOTS
                }

            if not isinstance(schedule, dict):
                schedule = {}

            tablet["schedule"] = {
                slot: bool(schedule.get(slot, False))
                for slot in SLOTS
            }

    return data


# ============================================================
# GITHUB CONFIGURATION
# ============================================================

def github_settings():

    try:
        settings = st.secrets["github"]

        return {
            "owner": settings["owner"],
            "repo": settings["repo"],
            "branch": settings.get("branch", "main"),
            "token": settings["token"]
        }

    except Exception:

        st.error("GitHub configuration is missing.")

        st.code(
            '[github]\n'
            'owner = "YOUR_GITHUB_USERNAME"\n'
            'repo = "YOUR_REPOSITORY_NAME"\n'
            'branch = "main"\n'
            'token = "YOUR_GITHUB_TOKEN"'
        )

        st.stop()


def github_headers():

    config = github_settings()

    return {
        "Authorization": f"Bearer {config['token']}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }


def github_api_url():

    config = github_settings()

    return (
        f"https://api.github.com/repos/"
        f"{config['owner']}/{config['repo']}/contents/"
        f"{GITHUB_FILE_PATH}"
    )


# ============================================================
# LOAD DATA FROM GITHUB
# ============================================================

def load_from_github():

    try:

        config = github_settings()

        response = requests.get(
            github_api_url(),
            headers=github_headers(),
            params={"ref": config["branch"]},
            timeout=30
        )

        if response.status_code == 404:
            return empty_data(), None

        response.raise_for_status()

        file_info = response.json()

        decoded_content = base64.b64decode(
            file_info["content"]
        ).decode("utf-8")

        loaded_data = json.loads(decoded_content)

        return normalize_data(loaded_data), file_info["sha"]

    except Exception as error:

        st.error(f"Unable to load GitHub data: {error}")

        return None, None


# ============================================================
# SAVE DATA TO GITHUB
# ============================================================

def save_to_github(data, expected_sha):

    try:

        config = github_settings()
        headers = github_headers()

        latest = requests.get(
            github_api_url(),
            headers=headers,
            params={"ref": config["branch"]},
            timeout=30
        )

        if latest.status_code == 404:
            latest_sha = None
        else:
            latest.raise_for_status()
            latest_sha = latest.json().get("sha")

        if latest_sha != expected_sha:

            return (
                False,
                None,
                "The GitHub file was changed by another user. "
                "Reload the app before making another update. "
                "Your unsaved change was not written."
            )

        content = json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        )

        encoded_content = base64.b64encode(
            content.encode("utf-8")
        ).decode("utf-8")

        payload = {
            "message": "Update family tablet tracker",
            "content": encoded_content,
            "branch": config["branch"]
        }

        if latest_sha:
            payload["sha"] = latest_sha

        response = requests.put(
            github_api_url(),
            headers=headers,
            json=payload,
            timeout=30
        )

        response.raise_for_status()

        new_sha = response.json()["content"]["sha"]

        return True, new_sha, None

    except Exception as error:

        return False, None, str(error)


# ============================================================
# SESSION STATE
# ============================================================

if "tracker_data" not in st.session_state:

    loaded_data, loaded_sha = load_from_github()

    if loaded_data is None:
        st.stop()

    st.session_state.tracker_data = loaded_data
    st.session_state.github_sha = loaded_sha

if "save_message" not in st.session_state:
    st.session_state.save_message = ""

if "save_error" not in st.session_state:
    st.session_state.save_error = ""


# ============================================================
# SAVE HELPER
# ============================================================

def commit_data():

    current_data = st.session_state.tracker_data
    expected_sha = st.session_state.github_sha

    success, new_sha, error = save_to_github(
        current_data,
        expected_sha
    )

    if success:

        st.session_state.github_sha = new_sha
        st.session_state.save_message = "Changes saved successfully."
        st.session_state.save_error = ""

        return True

    st.session_state.save_error = error
    st.session_state.save_message = ""

    return False


# ============================================================
# TIMESTAMP HELPERS
# ============================================================

def current_timestamp():

    return datetime.now(TIMEZONE).isoformat(
        timespec="seconds"
    )


def format_timestamp(timestamp):

    if not timestamp:
        return "Time unavailable"

    try:

        parsed = datetime.fromisoformat(
            str(timestamp).replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TIMEZONE)
        else:
            parsed = parsed.astimezone(TIMEZONE)

        return parsed.strftime(
            "%d-%b-%Y %I:%M:%S %p"
        )

    except Exception:
        return str(timestamp)


# ============================================================
# STATUS RECORD HELPERS
# ============================================================

def get_status_entry(day, member_id, tablet_id, slot):

    entry = (
        st.session_state.tracker_data
        .get("records", {})
        .get(day, {})
        .get(str(member_id), {})
        .get(str(tablet_id), {})
        .get(slot, False)
    )

    if isinstance(entry, dict):

        return (
            bool(entry.get("taken", False)),
            entry.get("updated_at")
        )

    return bool(entry), None


def set_status(day, member_id, tablet_id, slot, taken):

    records = st.session_state.tracker_data["records"]

    records.setdefault(day, {})
    records[day].setdefault(str(member_id), {})
    records[day][str(member_id)].setdefault(str(tablet_id), {})

    records[day][str(member_id)][str(tablet_id)][slot] = {
        "taken": bool(taken),
        "updated_at": current_timestamp()
    }

    commit_data()


def checkbox_changed(
    day,
    member_id,
    tablet_id,
    slot,
    widget_key
):

    new_value = bool(
        st.session_state.get(widget_key, False)
    )

    set_status(
        day,
        member_id,
        tablet_id,
        slot,
        new_value
    )


# ============================================================
# SIDEBAR
# ============================================================

st.sidebar.title("⚙️ Settings")

with st.sidebar.expander("➕ Add Family Member"):

    with st.form("add_member_form"):

        new_member_name = st.text_input(
            "Family member name"
        )

        add_member_clicked = st.form_submit_button(
            "Add Member"
        )

        if add_member_clicked:

            if not new_member_name.strip():

                st.warning("Please enter a name.")

            else:

                existing_names = [
                    member["name"].strip().lower()
                    for member in st.session_state.tracker_data["members"]
                ]

                if new_member_name.strip().lower() in existing_names:

                    st.warning("This family member already exists.")

                else:

                    new_member_id = str(uuid.uuid4())

                    st.session_state.tracker_data["members"].append({
                        "id": new_member_id,
                        "name": new_member_name.strip()
                    })

                    st.session_state.tracker_data["tablets"][new_member_id] = []

                    if commit_data():
                        st.rerun()


if st.sidebar.button(
    "🔄 Reload Latest GitHub Data",
    use_container_width=True
):

    loaded_data, loaded_sha = load_from_github()

    if loaded_data is not None:

        st.session_state.tracker_data = loaded_data
        st.session_state.github_sha = loaded_sha
        st.session_state.save_error = ""
        st.session_state.save_message = "Latest data loaded."

        st.rerun()


# ============================================================
# BACKUP AND RESTORE
# ============================================================

st.sidebar.divider()
st.sidebar.subheader("💾 Backup and Restore")

backup_json = json.dumps(
    st.session_state.tracker_data,
    ensure_ascii=False,
    indent=2
)

st.sidebar.download_button(
    "Download JSON Backup",
    data=backup_json,
    file_name="tablet_tracker_backup.json",
    mime="application/json",
    use_container_width=True
)

uploaded_backup = st.sidebar.file_uploader(
    "Restore from JSON backup",
    type=["json"]
)

if uploaded_backup is not None:

    if st.sidebar.button(
        "Restore Backup",
        use_container_width=True
    ):

        try:

            restored_data = json.load(uploaded_backup)
            restored_data = normalize_data(restored_data)

            latest_data, latest_sha = load_from_github()

            if latest_data is None:

                st.sidebar.error(
                    "Could not check the latest GitHub data."
                )

            else:

                st.session_state.tracker_data = restored_data
                st.session_state.github_sha = latest_sha

                if commit_data():
                    st.sidebar.success("Backup restored.")
                    st.rerun()
                else:
                    st.sidebar.error(
                        st.session_state.save_error
                    )

        except Exception as error:

            st.sidebar.error(
                f"Invalid backup file: {error}"
            )


# ============================================================
# SAVE STATUS
# ============================================================

if st.session_state.save_message:
    st.success(st.session_state.save_message)

if st.session_state.save_error:
    st.error(st.session_state.save_error)


# ============================================================
# MAIN DATA
# ============================================================

data = st.session_state.tracker_data
members = data["members"]

if not members:

    st.info(
        "Add your first family member using the sidebar."
    )

    st.stop()


# ============================================================
# MAIN MEMBER SELECTION
# ============================================================

member_options = {
    member["name"]: str(member["id"])
    for member in members
}

member_names = list(member_options.keys())

if "selected_person" not in st.session_state:
    st.session_state.selected_person = member_names[0]

if st.session_state.selected_person not in member_names:
    st.session_state.selected_person = member_names[0]

selected_person_name = st.selectbox(
    "Select Family Member",
    member_names,
    key="selected_person"
)

selected_member_id = member_options[selected_person_name]


# ============================================================
# TABS
# ============================================================

daily_tab, manage_tab, history_tab = st.tabs([
    "📅 Daily Checklist",
    "💊 Manage Tablets",
    "📜 History"
])


# ============================================================
# DAILY CHECKLIST
# ============================================================

with daily_tab:

    st.subheader(
        f"Daily Checklist — {selected_person_name}"
    )

    selected_day = st.date_input(
        "Select date",
        value=date.today(),
        key="daily_selected_date"
    )

    day_key = selected_day.isoformat()

    member_tablets = data["tablets"].get(
        selected_member_id,
        []
    )

    active_tablets = [
        tablet for tablet in member_tablets
        if tablet.get("active", True)
    ]

    if not active_tablets:

        st.info(
            "No active tablets. Add a tablet in Manage Tablets."
        )

    else:

        total_slots = 0
        taken_slots = 0
        pending_slots = 0

        for tablet in active_tablets:

            for slot in SLOTS:

                if tablet["schedule"].get(slot, False):

                    total_slots += 1

                    taken, _ = get_status_entry(
                        day_key,
                        selected_member_id,
                        tablet["id"],
                        slot
                    )

                    if taken:
                        taken_slots += 1
                    else:
                        pending_slots += 1

        completion = (
            (taken_slots / total_slots) * 100
            if total_slots else 0
        )

        col1, col2, col3 = st.columns(3)

        col1.metric("Total", total_slots)
        col2.metric("Taken", taken_slots)
        col3.metric("Pending", pending_slots)

        st.progress(
            completion / 100,
            text=f"Completion: {completion:.1f}%"
        )

        st.divider()

        for tablet in active_tablets:

            tablet_id = str(tablet["id"])
            tablet_name = tablet["name"]
            description = tablet.get("description", "").strip()

            scheduled_slots = [
                slot for slot in SLOTS
                if tablet["schedule"].get(slot, False)
            ]

            if not scheduled_slots:
                continue

            with st.container(border=True):

                st.markdown(f"### 💊 {tablet_name}")

                if description:
                    st.caption(f"📝 {description}")

                columns = st.columns(len(scheduled_slots))

                for index, slot in enumerate(scheduled_slots):

                    taken, updated_at = get_status_entry(
                        day_key,
                        selected_member_id,
                        tablet_id,
                        slot
                    )

                    widget_key = (
                        f"check_{day_key}_"
                        f"{selected_member_id}_"
                        f"{tablet_id}_{slot}"
                    )

                    with columns[index]:

                        st.checkbox(
                            slot,
                            value=taken,
                            key=widget_key,
                            on_change=checkbox_changed,
                            args=(
                                day_key,
                                selected_member_id,
                                tablet_id,
                                slot,
                                widget_key
                            )
                        )

                        if updated_at:
                            st.caption(
                                "Updated: "
                                + format_timestamp(updated_at)
                            )


# ============================================================
# MANAGE TABLETS
# ============================================================

with manage_tab:

    st.subheader(
        f"Manage Tablets — {selected_person_name}"
    )

    
    # --------------------------------------------------------
    # ADD TABLET
    # --------------------------------------------------------

    st.markdown("### ➕ Add New Tablet")

    with st.form("add_tablet_form"):

        tablet_name = st.text_input(
            "Tablet name",
            placeholder="Example: Vitamin D"
        )

        tablet_description = st.text_area(
            "Tablet description",
            placeholder="Enter tablet purpose or other details.",
            help="Optional. You can edit this description later."
        )

        tablet_schedule = st.multiselect(
            "Select schedule",
            SLOTS,
            default=["Morning"]
        )

        add_tablet_clicked = st.form_submit_button(
            "➕ Add Tablet"
        )

        if add_tablet_clicked:

            if not tablet_name.strip():
                st.warning("Please enter the tablet name.")

            elif not tablet_schedule:
                st.warning("Please select at least one schedule.")

            else:

                new_tablet = {
                    "id": str(uuid.uuid4()),
                    "name": tablet_name.strip(),
                    "description": tablet_description.strip(),
                    "active": True,
                    "schedule": {
                        slot: slot in tablet_schedule
                        for slot in SLOTS
                    }
                }

                data["tablets"].setdefault(
                    selected_member_id,
                    []
                )

                data["tablets"][selected_member_id].append(
                    new_tablet
                )

                if commit_data():
                    st.success(
                        f"{tablet_name.strip()} added successfully."
                    )
                    st.rerun()
                else:
                    st.error(st.session_state.save_error)

    st.divider()
    
