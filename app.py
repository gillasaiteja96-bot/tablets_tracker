import base64
import json
import uuid
from datetime import date, datetime, timedelta

import pandas as pd
import requests
import streamlit as st

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

st.set_page_config(
    page_title="Daily Tablet Tracker",
    page_icon="💊",
    layout="wide"
)

API = "https://api.github.com"
DATA_PATH = "data/tablet_tracker.json"
SLOTS = ["Morning", "Afternoon", "Night"]


# --------------------------------------------------
# GITHUB CONFIGURATION
# --------------------------------------------------

def github_config():
    try:
        cfg = st.secrets["github"]

        return {
            "owner": cfg["owner"],
            "repo": cfg["repo"],
            "branch": cfg.get("branch", "main"),
            "token": cfg["token"]
        }

    except Exception:
        st.error("GitHub Secrets configuration is missing.")
        st.stop()


def headers(cfg):
    return {
        "Authorization": f"Bearer {cfg['token']}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }


def github_url(cfg):
    return (
        f"{API}/repos/{cfg['owner']}/"
        f"{cfg['repo']}/contents/{DATA_PATH}"
    )


# --------------------------------------------------
# DEFAULT DATA
# --------------------------------------------------

def empty_data():
    return {
        "version": 1,
        "members": [],
        "tablets": {},
        "records": {}
    }


# --------------------------------------------------
# LOAD DATA FROM GITHUB
# --------------------------------------------------

def load_data(cfg):

    response = requests.get(
        github_url(cfg),
        headers=headers(cfg),
        params={"ref": cfg["branch"]},
        timeout=30
    )

    if response.status_code == 404:
        return empty_data(), None

    if not response.ok:
        raise Exception(
            f"GitHub loading failed: {response.status_code} "
            f"{response.text[:300]}"
        )

    result = response.json()

    content = base64.b64decode(
        result["content"]
    ).decode("utf-8")

    return json.loads(content), result["sha"]


# --------------------------------------------------
# SAVE DATA TO GITHUB
# --------------------------------------------------

def save_data(cfg, data, expected_sha):

    # Check latest GitHub version before saving.
    latest_data, latest_sha = load_data(cfg)

    if latest_sha != expected_sha:
        raise Exception(
            "The GitHub file was changed by another session. "
            "Please reload the latest data before saving."
        )

    content = json.dumps(
        data,
        ensure_ascii=False,
        indent=4
    )

    encoded = base64.b64encode(
        content.encode("utf-8")
    ).decode("ascii")

    payload = {
        "message": (
            "Update tablet tracker - "
            + datetime.now().strftime("%Y-%m-%d %H:%M")
        ),
        "content": encoded,
        "branch": cfg["branch"]
    }

    if expected_sha:
        payload["sha"] = expected_sha

    response = requests.put(
        github_url(cfg),
        headers=headers(cfg),
        json=payload,
        timeout=30
    )

    if not response.ok:
        raise Exception(
            f"GitHub save failed: {response.status_code} "
            f"{response.text[:400]}"
        )

    new_sha = response.json()["content"]["sha"]

    st.session_state["data"] = data
    st.session_state["file_sha"] = new_sha

    return new_sha


# --------------------------------------------------
# SAVE HELPER
# --------------------------------------------------

def commit(data, cfg):

    sha = st.session_state.get("file_sha")

    save_data(cfg, data, sha)


# --------------------------------------------------
# TABLET HELPERS
# --------------------------------------------------

def get_tablets(data, person_id, active=True):

    tablets = data.get("tablets", {}).get(
        person_id, []
    )

    if active:
        return [
            t for t in tablets
            if t.get("active", True)
        ]

    return tablets


def get_status(data, person_id, day, tablet_id, slot):

    return (
        data.get("records", {})
        .get(day.isoformat(), {})
        .get(person_id, {})
        .get(tablet_id, {})
        .get(slot, False)
    )


def update_status(
    data,
    person_id,
    day,
    tablet_id,
    slot,
    status
):

    data.setdefault("records", {})
    data["records"].setdefault(day.isoformat(), {})
    data["records"][day.isoformat()].setdefault(
        person_id, {}
    )
    data["records"][day.isoformat()][person_id].setdefault(
        tablet_id, {}
    )

    data["records"][day.isoformat()][person_id][tablet_id][slot] = (
        status
    )


# --------------------------------------------------
# LOAD APPLICATION
# --------------------------------------------------

st.title("💊 Daily Tablet Tracker")

st.caption(
    "Manage family members and track daily tablets."
)

cfg = github_config()

if "data" not in st.session_state:

    with st.spinner("Loading records from GitHub..."):

        try:
            data, sha = load_data(cfg)

            st.session_state["data"] = data
            st.session_state["file_sha"] = sha

        except Exception as e:
            st.error(f"Unable to load data: {e}")
            st.stop()


data = st.session_state["data"]


# --------------------------------------------------
# SIDEBAR - ADD PERSON
# --------------------------------------------------

with st.sidebar:

    st.header("👨‍👩‍👧 Family Management")

    with st.expander("➕ Add New Person", expanded=False):

        person_name = st.text_input(
            "Person name",
            key="add_person_name"
        )

        if st.button("Add Person", use_container_width=True):

            name = person_name.strip()

            if not name:
                st.warning("Please enter a name.")

            elif any(
                p["name"].casefold() == name.casefold()
                for p in data["members"]
            ):
                st.warning("This person already exists.")

            else:

                data["members"].append({
                    "id": str(uuid.uuid4()),
                    "name": name,
                    "active": True
                })

                try:
                    commit(data, cfg)
                    st.success("Person added!")
                    st.rerun()

                except Exception as e:
                    st.error(str(e))

    st.divider()

    if st.button(
        "🔄 Reload Latest Data",
        use_container_width=True
    ):

        try:
            latest, sha = load_data(cfg)

            st.session_state["data"] = latest
            st.session_state["file_sha"] = sha

            st.rerun()

        except Exception as e:
            st.error(str(e))

    st.divider()

    st.subheader("💾 Backup")

    st.download_button(
        "Download JSON Backup",
        data=json.dumps(
            data,
            indent=4,
            ensure_ascii=False
        ),
        file_name="tablet_tracker_backup.json",
        mime="application/json",
        use_container_width=True
    )

    backup = st.file_uploader(
        "Restore JSON Backup",
        type=["json"]
    )

    if backup is not None:

        if st.button("Restore Backup"):

            try:
                restored = json.loads(
                    backup.getvalue().decode("utf-8")
                )

                if not all(
                    key in restored
                    for key in ["members", "tablets", "records"]
                ):
                    raise ValueError("Invalid backup file.")

                # Get the latest SHA before replacing the file.
                _, latest_sha = load_data(cfg)

                st.session_state["file_sha"] = latest_sha

                save_data(cfg, restored, latest_sha)

                st.session_state["data"] = restored

                st.success("Backup restored successfully!")

                st.rerun()

            except Exception as e:
                st.error(str(e))


# --------------------------------------------------
# MAIN PAGE - PERSON SELECTION
# --------------------------------------------------

active_people = [
    p for p in data["members"]
    if p.get("active", True)
]

if not active_people:

    st.info(
        "No family members found. "
        "Please add a person using the sidebar."
    )

    st.stop()


st.subheader("👤 Select Family Member")

person_lookup = {
    p["id"]: p["name"]
    for p in active_people
}

person_ids = list(person_lookup.keys())

if (
    "selected_person" not in st.session_state
    or st.session_state["selected_person"] not in person_ids
):
    st.session_state["selected_person"] = person_ids[0]

selected_person = st.selectbox(
    "Choose person",
    options=person_ids,
    format_func=lambda x: person_lookup[x],
    key="selected_person"
)

person = next(
    p for p in active_people
    if p["id"] == selected_person
)

st.divider()


# --------------------------------------------------
# TABS
# --------------------------------------------------

daily_tab, manage_tab, history_tab = st.tabs([
    "📅 Daily Checklist",
    "💊 Manage Tablets",
    "📊 History"
])


# --------------------------------------------------
# DAILY CHECKLIST
# --------------------------------------------------

with daily_tab:

    st.subheader("Daily Tablet Checklist")

    date_col, info_col = st.columns([1, 2])

    with date_col:

        selected_date = st.date_input(
            "Select Date",
            value=date.today(),
            key="selected_date"
        )

    with info_col:

        st.write("")
        st.markdown(
            f"**Person:** {person['name']}"
        )

    tablets = get_tablets(
        data,
        selected_person
    )

    doses = [
        (t, slot)
        for t in tablets
        for slot in t.get("slots", [])
        if slot in SLOTS
    ]

    total = len(doses)

    completed = sum(
        get_status(
            data,
            selected_person,
            selected_date,
            tablet["id"],
            slot
        )
        for tablet, slot in doses
    )

    pending = total - completed

    # --------------------------------------------------
    # PROGRESS SUMMARY
    # --------------------------------------------------

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "✅ Taken",
        completed
    )

    c2.metric(
        "⏳ Pending",
        pending
    )

    percentage = (
        round(completed / total * 100)
        if total else 0
    )

    c3.metric(
        "📈 Completion",
        f"{percentage}%"
    )

    if total:
        st.progress(completed / total)

    st.divider()

    # --------------------------------------------------
    # TIME SLOT CHECKLISTS
    # --------------------------------------------------

    for slot in SLOTS:

        slot_tablets = [
            t for t in tablets
            if slot in t.get("slots", [])
        ]

        with st.container(border=True):

            st.subheader(f"🕒 {slot}")

            if not slot_tablets:

                st.caption(
                    "No tablets scheduled for this time."
                )

            for tablet in slot_tablets:

                tablet_id = tablet["id"]

                old_status = get_status(
                    data,
                    selected_person,
                    selected_date,
                    tablet_id,
                    slot
                )

                checkbox_key = (
                    f"check_{selected_person}_"
                    f"{selected_date}_{tablet_id}_{slot}"
                )

                new_status = st.checkbox(
                    tablet["name"],
                    value=old_status,
                    key=checkbox_key
                )

                if new_status != old_status:

                    try:

                        update_status(
                            data,
                            selected_person,
                            selected_date,
                            tablet_id,
                            slot,
                            new_status
                        )

                        # Save immediately to GitHub.
                        commit(data, cfg)

                        # Recalculate progress immediately.
                        st.rerun()

                    except Exception as e:

                        st.error(
                            f"Unable to save this change: {e}"
                        )

                if tablet.get("instructions"):

                    st.caption(
                        tablet["instructions"]
                    )

    if not doses:

        st.info(
            "Please add tablets in the Manage Tablets section."
        )


# --------------------------------------------------
# MANAGE TABLETS
# --------------------------------------------------

with manage_tab:

    st.subheader(
        f"💊 Tablets - {person['name']}"
    )

    st.caption(
        "You can change tablet names and schedules anytime. "
        "Previous records are preserved."
    )

    all_tablets = get_tablets(
        data,
        selected_person,
        active=False
    )

    for tablet in all_tablets:

        with st.container(border=True):

            status = (
                "Active"
                if tablet.get("active", True)
                else "Archived"
            )

            st.markdown(
                f"**{tablet['name']}** · {status}"
            )

            st.caption(
                " | ".join(tablet.get("slots", []))
            )

            with st.expander("Edit Tablet"):

                new_name = st.text_input(
                    "Tablet name",
                    value=tablet["name"],
                    key=f"name_{tablet['id']}"
                )

                new_slots = st.multiselect(
                    "Time schedule",
                    SLOTS,
                    default=tablet.get("slots", []),
                    key=f"slots_{tablet['id']}"
                )

                new_instructions = st.text_input(
                    "Instructions",
                    value=tablet.get("instructions", ""),
                    key=f"note_{tablet['id']}"
                )

                col1, col2 = st.columns(2)

                if col1.button(
                    "Save Changes",
                    key=f"save_{tablet['id']}"
                ):

                    if not new_name.strip():

                        st.error(
                            "Tablet name is required."
                        )

                    elif not new_slots:

                        st.error(
                            "Select at least one time slot."
                        )

                    else:

                        tablet["name"] = new_name.strip()
                        tablet["slots"] = new_slots
                        tablet["instructions"] = (
                            new_instructions.strip()
                        )
                        tablet["active"] = True

                        try:
                            commit(data, cfg)
                            st.success("Updated!")
                            st.rerun()

                        except Exception as e:
                            st.error(str(e))

                if col2.button(
                    "Archive Tablet",
                    key=f"archive_{tablet['id']}"
                ):

                    tablet["active"] = False

                    try:
                        commit(data, cfg)
                        st.rerun()

                    except Exception as e:
                        st.error(str(e))

    st.divider()

    st.subheader("➕ Add New Tablet")

    with st.form("add_tablet_form", clear_on_submit=True):

        tablet_name = st.text_input(
            "Tablet name"
        )

        tablet_slots = st.multiselect(
            "Select schedule",
            SLOTS
        )

        instructions = st.text_input(
            "Instructions (Optional)"
        )

        submitted = st.form_submit_button(
            "Add Tablet",
            type="primary"
        )

        if submitted:

            if not tablet_name.strip():

                st.error("Enter tablet name.")

            elif not tablet_slots:

                st.error("Select at least one time slot.")

            else:

                new_tablet = {
                    "id": str(uuid.uuid4()),
                    "name": tablet_name.strip(),
                    "slots": tablet_slots,
                    "instructions": instructions.strip(),
                    "active": True,
                    "created_at": datetime.now().isoformat()
                }

                data.setdefault(
                    "tablets", {}
                ).setdefault(
                    selected_person, []
                ).append(new_tablet)

                try:

                    commit(data, cfg)

                    st.success("Tablet added successfully!")

                    st.rerun()

                except Exception as e:
                    st.error(str(e))


# --------------------------------------------------
# HISTORY
# --------------------------------------------------

with history_tab:

    st.subheader(
        f"📊 Tablet History - {person['name']}"
    )

    col1, col2 = st.columns(2)

    with col1:

        start_date = st.date_input(
            "From Date",
            value=date.today().replace(day=1),
            key="history_start"
        )

    with col2:

        end_date = st.date_input(
            "To Date",
            value=date.today(),
            key="history_end"
        )

    if start_date > end_date:

        st.error(
            "From date cannot be after To date."
        )

    else:

        rows = []

        day = start_date

        while day <= end_date:

            for tablet in get_tablets(
                data,
                selected_person,
                active=False
            ):

                for slot in tablet.get("slots", []):

                    taken = get_status(
                        data,
                        selected_person,
                        day,
                        tablet["id"],
                        slot
                    )

                    rows.append({
                        "Date": day.strftime("%d-%m-%Y"),
                        "Tablet": tablet["name"],
                        "Time": slot,
                        "Status": (
                            "Taken"
                            if taken
                            else "Not marked"
                        )
                    })

            day += timedelta(days=1)

        if rows:

            df = pd.DataFrame(rows)

            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True
            )

            taken_count = sum(
                row["Status"] == "Taken"
                for row in rows
            )

            st.metric(
                "Total doses marked taken",
                taken_count
            )

            st.download_button(
                "Download History CSV",
                df.to_csv(index=False).encode("utf-8"),
                "tablet_history.csv",
                "text/csv"
            )

        else:

            st.info(
                "No historical records available."
            )


# --------------------------------------------------
# FOOTER
# --------------------------------------------------

st.divider()

st.caption(
    "💾 Data is stored in your GitHub JSON file. "
    "This application records the marks entered by users. "
    "Follow the prescribed medication schedule from your doctor."
)
