import base64
import json
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="Daily Tablet Tracker", page_icon="💊", layout="wide")

DATA_PATH = "data/tablet_tracker.json"
SLOTS = ["Morning", "Afternoon", "Night"]
API = "https://api.github.com"


def blank_data():
    return {"version": 1, "members": [], "tablets": {}, "records": {}}


def github_settings():
    try:
        cfg = st.secrets["github"]
        return {
            "token": cfg["token"],
            "owner": cfg["owner"],
            "repo": cfg["repo"],
            "branch": cfg.get("branch", "main"),
        }
    except Exception:
        st.error(
            "GitHub settings are missing. Add token, owner, repo and branch under "
            "[github] in Streamlit Cloud → App settings → Secrets."
        )
        st.stop()


def gh_headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def load_from_github(cfg):
    url = f"{API}/repos/{cfg['owner']}/{cfg['repo']}/contents/{DATA_PATH}"
    response = requests.get(
        url,
        headers=gh_headers(cfg["token"]),
        params={"ref": cfg["branch"]},
        timeout=30,
    )
    if response.status_code == 404:
        return blank_data(), None
    if not response.ok:
        raise RuntimeError(f"GitHub read failed ({response.status_code}): {response.text[:500]}")
    result = response.json()
    raw = base64.b64decode(result["content"]).decode("utf-8")
    return json.loads(raw), result["sha"]


def save_to_github(cfg, data, old_sha):
    url = f"{API}/repos/{cfg['owner']}/{cfg['repo']}/contents/{DATA_PATH}"
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    payload = {
        "message": f"Update tablet tracker data ({datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')})",
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        "branch": cfg["branch"],
    }
    if old_sha:
        payload["sha"] = old_sha

    response = requests.put(
        url,
        headers=gh_headers(cfg["token"]),
        json=payload,
        timeout=30,
    )
    if response.status_code == 409:
        raise RuntimeError(
            "GitHub reports a file conflict. Another user may have saved at the same time. "
            "Reload the app and reapply the last change."
        )
    if not response.ok:
        raise RuntimeError(f"GitHub save failed ({response.status_code}): {response.text[:700]}")
    return response.json()["content"]["sha"]


def member_tablets(data, member_id, active_only=True):
    return [
        t for t in data.get("tablets", {}).get(member_id, [])
        if t.get("active", True) or not active_only
    ]


def get_mark(data, member_id, day, tablet_id, slot):
    return (
        data.get("records", {})
        .get(day.isoformat(), {})
        .get(member_id, {})
        .get(tablet_id, {})
        .get(slot, False)
    )


def set_mark(data, member_id, day, tablet_id, slot, taken):
    data.setdefault("records", {}).setdefault(day.isoformat(), {}).setdefault(
        member_id, {}
    ).setdefault(tablet_id, {})[slot] = bool(taken)


def commit_data(cfg, data, sha):
    new_sha = save_to_github(cfg, data, sha)
    st.session_state["github_file_sha"] = new_sha
    st.session_state["tracker_data"] = data
    st.toast("Saved to GitHub.")


st.title("💊 Daily Tablet Tracker")
st.caption("Daily checklist for multiple family members. Data is stored as a JSON text file in your GitHub repository.")

cfg = github_settings()

# Load once per app session; refresh button reloads the latest repository version.
if "tracker_data" not in st.session_state:
    with st.spinner("Loading tracker data from GitHub..."):
        try:
            data, sha = load_from_github(cfg)
            st.session_state["tracker_data"] = data
            st.session_state["github_file_sha"] = sha
        except Exception as exc:
            st.error(f"Could not load data from GitHub: {exc}")
            st.stop()

data = st.session_state["tracker_data"]
sha = st.session_state.get("github_file_sha")

with st.sidebar:
    st.header("Family members")
    active_members = [m for m in data.get("members", []) if m.get("active", True)]
    member_lookup = {m["id"]: m["name"] for m in active_members}

    if member_lookup:
        selected_member_id = st.selectbox(
            "Choose person",
            list(member_lookup.keys()),
            format_func=lambda key: member_lookup[key],
        )
    else:
        selected_member_id = None
        st.info("Add a family member to start.")

    with st.expander("➕ Add family member", expanded=not bool(member_lookup)):
        person_name = st.text_input("Person's name")
        if st.button("Add person", use_container_width=True):
            name = person_name.strip()
            if not name:
                st.warning("Enter a name.")
            elif any(m["name"].casefold() == name.casefold() for m in data["members"]):
                st.warning("A person with that name already exists.")
            else:
                data["members"].append({"id": str(uuid.uuid4()), "name": name, "active": True})
                try:
                    commit_data(cfg, data, sha)
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    if selected_member_id:
        person = next(m for m in data["members"] if m["id"] == selected_member_id)
        with st.expander("Rename / archive person"):
            new_person_name = st.text_input("Person's name", value=person["name"], key="person_rename")
            if st.button("Save person name"):
                if new_person_name.strip():
                    person["name"] = new_person_name.strip()
                    try:
                        commit_data(cfg, data, sha)
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            if st.button("Archive person"):
                person["active"] = False
                try:
                    commit_data(cfg, data, sha)
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    st.divider()
    if st.button("🔄 Reload latest from GitHub", use_container_width=True):
        try:
            latest, latest_sha = load_from_github(cfg)
            st.session_state["tracker_data"] = latest
            st.session_state["github_file_sha"] = latest_sha
            st.rerun()
        except Exception as exc:
            st.error(f"Reload failed: {exc}")

    st.download_button(
        "⬇️ Download JSON backup",
        data=json.dumps(data, ensure_ascii=False, indent=2),
        file_name=f"tablet_tracker_backup_{date.today().isoformat()}.json",
        mime="application/json",
        use_container_width=True,
    )

    backup_file = st.file_uploader("Restore JSON backup", type=["json"])
    if backup_file and st.button("Restore backup to GitHub", use_container_width=True):
        try:
            restored = json.loads(backup_file.getvalue().decode("utf-8"))
            if not all(k in restored for k in ("members", "tablets", "records")):
                raise ValueError("Backup does not have the expected tracker structure.")
            # Fetch current SHA immediately before writing.
            _, latest_sha = load_from_github(cfg)
            commit_data(cfg, restored, latest_sha)
            st.success("Backup restored to GitHub.")
            st.rerun()
        except Exception as exc:
            st.error(f"Restore failed: {exc}")

if not selected_member_id:
    st.info("Use the sidebar to add the first family member.")
    st.stop()

person = next(m for m in data["members"] if m["id"] == selected_member_id)
today_tab, manage_tab, history_tab = st.tabs(["Daily checklist", "Manage tablets", "History"])

with today_tab:
    date_col, person_col = st.columns([1, 2])
    with date_col:
        chosen_day = st.date_input("Date", value=date.today())
    with person_col:
        st.write("")
        st.markdown(f"**Person:** {person['name']}")

    tablets = member_tablets(data, selected_member_id)
    planned = [(t, slot) for t in tablets for slot in t.get("slots", []) if slot in SLOTS]
    done = sum(get_mark(data, selected_member_id, chosen_day, t["id"], slot) for t, slot in planned)
    total = len(planned)
    c1, c2, c3 = st.columns(3)
    c1.metric("Taken", done)
    c2.metric("Not marked", total - done)
    c3.metric("Completion", f"{round(done / total * 100) if total else 0}%")
    if total:
        st.progress(done / total)

    pending_changes = False
    for slot in SLOTS:
        with st.container(border=True):
            st.subheader(slot)
            slot_tablets = [t for t in tablets if slot in t.get("slots", [])]
            if not slot_tablets:
                st.caption("No tablets scheduled.")
            for tablet in slot_tablets:
                old_value = get_mark(data, selected_member_id, chosen_day, tablet["id"], slot)
                new_value = st.checkbox(
                    tablet["name"],
                    value=old_value,
                    key=f"mark_{selected_member_id}_{chosen_day}_{tablet['id']}_{slot}",
                )
                if new_value != old_value:
                    set_mark(data, selected_member_id, chosen_day, tablet["id"], slot, new_value)
                    pending_changes = True
                if tablet.get("instructions"):
                    st.caption(tablet["instructions"])

    if pending_changes:
        try:
            # Re-read latest SHA to avoid using a stale file SHA. Simultaneous writes can still conflict.
            _, fresh_sha = load_from_github(cfg)
            commit_data(cfg, data, fresh_sha)
        except Exception as exc:
            st.error(f"Could not save your marks to GitHub: {exc}")
            st.warning("Your changes remain in this browser session. Reloading may discard unsaved changes.")

with manage_tab:
    st.subheader("Manage tablets")
    st.caption("Rename or archive tablets without deleting their historical marks.")
    all_tablets = member_tablets(data, selected_member_id, active_only=False)

    for tablet in all_tablets:
        with st.container(border=True):
            state = "Active" if tablet.get("active", True) else "Archived"
            st.markdown(f"**{tablet['name']}** · {state}")
            st.caption(", ".join(tablet.get("slots", [])) or "No time slots")
            with st.expander("Edit tablet"):
                edited_name = st.text_input("Tablet name", value=tablet["name"], key=f"editname_{tablet['id']}")
                edited_slots = st.multiselect(
                    "Time of day", SLOTS, default=tablet.get("slots", []), key=f"editslots_{tablet['id']}"
                )
                edited_note = st.text_input(
                    "Optional instruction", value=tablet.get("instructions", ""), key=f"editnote_{tablet['id']}"
                )
                a, b = st.columns(2)
                if a.button("Save changes", key=f"save_{tablet['id']}"):
                    if not edited_name.strip():
                        st.error("Tablet name cannot be empty.")
                    else:
                        tablet["name"] = edited_name.strip()
                        tablet["slots"] = edited_slots
                        tablet["instructions"] = edited_note.strip()
                        tablet["active"] = True
                        try:
                            _, fresh_sha = load_from_github(cfg)
                            commit_data(cfg, data, fresh_sha)
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))
                if b.button("Archive", key=f"archive_{tablet['id']}"):
                    tablet["active"] = False
                    try:
                        _, fresh_sha = load_from_github(cfg)
                        commit_data(cfg, data, fresh_sha)
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))

    st.divider()
    with st.form("new_tablet", clear_on_submit=True):
        st.subheader("Add new tablet")
        new_name = st.text_input("Tablet name")
        new_slots = st.multiselect("Schedule", SLOTS)
        new_instruction = st.text_input("Optional instruction (e.g. after food)")
        add = st.form_submit_button("Add tablet", type="primary")
        if add:
            if not new_name.strip():
                st.error("Enter a tablet name.")
            elif not new_slots:
                st.error("Select at least one time slot.")
            else:
                data.setdefault("tablets", {}).setdefault(selected_member_id, []).append({
                    "id": str(uuid.uuid4()),
                    "name": new_name.strip(),
                    "slots": new_slots,
                    "instructions": new_instruction.strip(),
                    "active": True,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                })
                try:
                    _, fresh_sha = load_from_github(cfg)
                    commit_data(cfg, data, fresh_sha)
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

with history_tab:
    st.subheader("Dose history")
    left, right = st.columns(2)
    with left:
        from_day = st.date_input("From date", value=date.today().replace(day=1), key="hist_from")
    with right:
        to_day = st.date_input("To date", value=date.today(), key="hist_to")

    if from_day > to_day:
        st.error("From date must not be after To date.")
    else:
        history_rows = []
        day = from_day
        for tablet in member_tablets(data, selected_member_id, active_only=False):
            pass
        while day <= to_day:
            for tablet in member_tablets(data, selected_member_id, active_only=False):
                for slot in tablet.get("slots", []):
                    history_rows.append({
                        "Date": day.strftime("%d %b %Y"),
                        "Tablet": tablet["name"],
                        "Time": slot,
                        "Status": "Taken" if get_mark(data, selected_member_id, day, tablet["id"], slot) else "Not marked",
                    })
            day += timedelta(days=1)

        if history_rows:
            frame = pd.DataFrame(history_rows)
            st.dataframe(frame, use_container_width=True, hide_index=True)
            st.download_button(
                "Download history CSV",
                frame.to_csv(index=False).encode("utf-8"),
                "tablet_history.csv",
                "text/csv",
            )
        else:
            st.info("No tablet schedules found in this period.")

st.divider()
st.caption(
    "This app only records the marks entered by users. It does not set medication schedules or provide medical advice. "
    "Follow the prescribing clinician's instructions."
)
