import streamlit as st
import requests
import json
import base64
import uuid
import pandas as pd

from datetime import datetime, date
from zoneinfo import ZoneInfo


# ============================================================
# CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Family Tablet Tracker",
    page_icon="💊",
    layout="wide"
)

st.title("💊 Family Tablet Tracker")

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

    # Normalize family members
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
            member["id"] = str(member["id"])
            normalized_members.append(member)

    data["members"] = normalized_members

    # Normalize tablet lists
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

            tablet["id"] = str(tablet["id"])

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

    # Normalize record keys to strings
    normalized_records = {}

    for day_key, day_records in data["records"].items():

        if not isinstance(day_records, dict):
            continue

        normalized_day = {}

        for member_id, member_records in day_records.items():

            if isinstance(member_records, dict):
                normalized_day[str(member_id)] = {
                    str(tablet_id): slots
                    for tablet_id, slots in member_records.items()
                    if isinstance(slots, dict)
                }

        normalized_records[str(day_key)] = normalized_day

    data["records"] = normalized_records

    data["schema_version"] = 2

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

        st.error("GitHub Secrets configuration is missing.")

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
# LOAD FROM GITHUB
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

        raw_content = base64.b64decode(
            file_info["content"]
        ).decode("utf-8")

        loaded_data = json.loads(raw_content)

        return normalize_data(loaded_data), file_info["sha"]

    except Exception as error:

        st.error(f"GitHub loading error: {error}")

        return None, None


# ============================================================
# SAVE TO GITHUB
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
                "GitHub data has changed since this app loaded it. "
                "Reload the app before trying again."
            )

        content = json.dumps(
            normalize_data(data),
            ensure_ascii=False,
            indent=2
        )

        encoded = base64.b64encode(
            content.encode("utf-8")
        ).decode("utf-8")

        payload = {
            "message": "Update family tablet tracker",
            "content": encoded,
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

    success, new_sha, error = save_to_github(
        st.session_state.tracker_data,
        st.session_state.github_sha
    )

    if success:

        st.session_state.github_sha = new_sha
        st.session_state.save_message = "Saved successfully to GitHub."
        st.session_state.save_error = ""

        return True

    st.session_state.save_message = ""
    st.session_state.save_error = error

    return False


# ============================================================
# TIME HELPERS
# ============================================================

def current_timestamp():

    return datetime.now(TIMEZONE).isoformat(
        timespec="seconds"
    )


def format_timestamp(value):

    if not value:
        return "Time unavailable"

    try:

        parsed = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TIMEZONE)
        else:
            parsed = parsed.astimezone(TIMEZONE)

        return parsed.strftime(
            "%d-%b-%Y %I:%M:%S %p"
        )

    except Exception:
        return str(value)


def timestamp_sort_value(value):

    if not value:
        return ""

    try:

        parsed = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TIMEZONE)

        return parsed.timestamp()

    except Exception:
        return 0


# ============================================================
# STATUS RECORD HELPERS
# ============================================================

def get_status_entry(day, member_id, tablet_id, slot):

    entry = (
        st.session_state.tracker_data
        .get("records", {})
        .get(str(day), {})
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

    records.setdefault(str(day), {})
    records[str(day)].setdefault(str(member_id), {})
    records[str(day)][str(member_id)].setdefault(str(tablet_id), {})

    records[str(day)][str(member_id)][str(tablet_id)][slot] = {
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

    value = bool(st.session_state.get(widget_key, False))

    set_status(
        day,
        member_id,
        tablet_id,
        slot,
        value
    )


# ============================================================
# SIDEBAR
# ============================================================

st.sidebar.title("⚙️ Settings")

with st.sidebar.expander("➕ Add Family Member"):

    with st.form("add_member_form"):

        member_name = st.text_input("Family member name")

        if st.form_submit_button("Add Member"):

            if not member_name.strip():

                st.warning("Enter a member name.")

            else:

                existing = [
                    m["name"].strip().lower()
                    for m in st.session_state.tracker_data["members"]
                ]

                if member_name.strip().lower() in existing:

                    st.warning("Member already exists.")

                else:

                    new_id = str(uuid.uuid4())

                    st.session_state.tracker_data["members"].append({
                        "id": new_id,
                        "name": member_name.strip()
                    })

                    st.session_state.tracker_data["tablets"][new_id] = []

                    if commit_data():
                        st.rerun()


if st.sidebar.button(
    "🔄 Reload Latest Data",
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
    "Restore JSON Backup",
    type=["json"]
)

if uploaded_backup is not None:

    if st.sidebar.button("Restore Backup"):

        try:

            restored = normalize_data(
                json.load(uploaded_backup)
            )

            _, latest_sha = load_from_github()

            st.session_state.tracker_data = restored
            st.session_state.github_sha = latest_sha

            if commit_data():
                st.sidebar.success("Backup restored.")
                st.rerun()
            else:
                st.sidebar.error(st.session_state.save_error)

        except Exception as error:

            st.sidebar.error(f"Restore failed: {error}")


# ============================================================
# SAVE MESSAGES
# ============================================================

if st.session_state.save_message:
    st.success(st.session_state.save_message)

if st.session_state.save_error:
    st.error(st.session_state.save_error)


# ============================================================
# MAIN MEMBER SELECTION
# ============================================================

data = st.session_state.tracker_data
members = data["members"]

if not members:

    st.info("Add a family member using the sidebar.")
    st.stop()


# Use IDs internally, so duplicate names do not mix records.
member_labels = [
    f"{member['name']} ({str(member['id'])[:6]})"
    for member in members
]

member_by_label = {
    label: member
    for label, member in zip(member_labels, members)
}

if "selected_member_label" not in st.session_state:
    st.session_state.selected_member_label = member_labels[0]

if st.session_state.selected_member_label not in member_labels:
    st.session_state.selected_member_label = member_labels[0]

selected_label = st.selectbox(
    "Select Family Member",
    member_labels,
    key="selected_member_label"
)

selected_member = member_by_label[selected_label]
selected_member_id = str(selected_member["id"])
selected_person_name = selected_member["name"]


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

    st.subheader(f"Daily Checklist — {selected_person_name}")

    selected_day = st.date_input(
        "Select date",
        value=date.today(),
        key="daily_selected_date"
    )

    day_key = selected_day.isoformat()

    tablets = data["tablets"].get(selected_member_id, [])

    active_tablets = [
        tablet for tablet in tablets
        if tablet.get("active", True)
    ]

    total = 0
    taken_count = 0

    for tablet in active_tablets:

        for slot in SLOTS:

            if tablet["schedule"].get(slot, False):

                total += 1

                taken, _ = get_status_entry(
                    day_key,
                    selected_member_id,
                    tablet["id"],
                    slot
                )

                if taken:
                    taken_count += 1

    pending_count = total - taken_count

    col1, col2, col3 = st.columns(3)

    col1.metric("Total", total)
    col2.metric("Taken", taken_count)
    col3.metric("Pending", pending_count)

    percentage = (
        taken_count / total * 100
        if total else 0
    )

    st.progress(
        percentage / 100,
        text=f"Completion: {percentage:.1f}%"
    )

    st.divider()

    if not active_tablets:

        st.info("No active tablets. Add tablets in Manage Tablets.")

    for tablet in active_tablets:

        tablet_id = str(tablet["id"])

        scheduled = [
            slot for slot in SLOTS
            if tablet["schedule"].get(slot, False)
        ]

        if not scheduled:
            continue

        with st.container(border=True):

            st.markdown(f"### 💊 {tablet['name']}")

            description = tablet.get("description", "").strip()

            if description:
                st.caption(f"📝 {description}")

            columns = st.columns(len(scheduled))

            for index, slot in enumerate(scheduled):

                taken, updated_at = get_status_entry(
                    day_key,
                    selected_member_id,
                    tablet_id,
                    slot
                )

                widget_key = (
                    f"status_{day_key}_"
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
                            "Updated: " + format_timestamp(updated_at)
                        )


# ============================================================
# MANAGE TABLETS
# ============================================================

with manage_tab:

    st.subheader(f"Manage Tablets — {selected_person_name}")

    st.markdown("### ➕ Add New Tablet")

    with st.form("add_tablet_form"):

        new_name = st.text_input(
            "Tablet name",
            placeholder="Example: Vitamin D"
        )

        new_description = st.text_area(
            "Tablet description",
            placeholder="Purpose, dosage notes or other details"
        )

        new_schedule = st.multiselect(
            "Schedule",
            SLOTS,
            default=["Morning"]
        )

        add_clicked = st.form_submit_button("Add Tablet")

        
        if add_clicked:

            if not new_name.strip():
                st.warning("Enter a tablet name.")

            elif not new_schedule:
                st.warning("Select at least one schedule.")

            else:
                new_tablet = {
                    "id": str(uuid.uuid4()),
                    "name": new_name.strip(),
                    "description": new_description.strip(),
                    "active": True,
                    "schedule": {
                        slot: slot in new_schedule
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
                    st.success("Tablet added successfully.")
                    st.rerun()
                else:
                    st.error(st.session_state.save_error)
                    
