import streamlit as st
import requests
import json
import uuid
import base64
import pandas as pd
from datetime import date, datetime
from zoneinfo import ZoneInfo

st.set_page_config(page_title="Family Tablet Tracker", page_icon="💊", layout="wide")
TZ = ZoneInfo("Asia/Kolkata")
API_ROOT = "https://api.github.com"
DEFAULT_DATA = {"schema_version": 3, "members": [], "tablets": {}, "records": {}, "history": []}


def now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def parse_time(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        return dt.astimezone(TZ)
    except Exception:
        return None


def clean_text(value):
    return str(value or "").strip()


def normalize_data(raw):
    """Normalize without discarding existing records. Migrate legacy current states once."""
    data = raw if isinstance(raw, dict) else {}
    data.setdefault("schema_version", 3)
    data.setdefault("members", [])
    data.setdefault("tablets", {})
    data.setdefault("records", {})
    data.setdefault("history", [])
    if not isinstance(data["members"], list):
        data["members"] = []
    if not isinstance(data["tablets"], dict):
        data["tablets"] = {}
    if not isinstance(data["records"], dict):
        data["records"] = {}
    if not isinstance(data["history"], list):
        data["history"] = []

    for member in data["members"]:
        if not isinstance(member, dict):
            continue
        member.setdefault("id", str(uuid.uuid4()))
        member["name"] = clean_text(member.get("name")) or "Unnamed member"
        member.setdefault("active", True)

    for mid, tablets in list(data["tablets"].items()):
        if not isinstance(tablets, list):
            data["tablets"][mid] = []
            continue
        for tablet in tablets:
            if not isinstance(tablet, dict):
                continue
            tablet.setdefault("id", str(uuid.uuid4()))
            tablet["name"] = clean_text(tablet.get("name")) or "Unnamed tablet"
            tablet["description"] = clean_text(tablet.get("description"))
            tablet.setdefault("active", True)
            schedule = tablet.get("schedule", ["Morning", "Afternoon", "Night"])
            if isinstance(schedule, str):
                schedule = [schedule]
            tablet["schedule"] = [s for s in schedule if s in ["Morning", "Afternoon", "Night"]] or ["Morning"]

    # Migrate old nested records into the event log only if that exact slot has no event.
    known = set()
    for event in data["history"]:
        if isinstance(event, dict):
            known.add((str(event.get("member_id")), str(event.get("tablet_id")), str(event.get("scheduled_date")), str(event.get("slot"))))
    for scheduled_day, members in data["records"].items():
        if not isinstance(members, dict):
            continue
        for mid, tablets in members.items():
            if not isinstance(tablets, dict):
                continue
            for tid, slots in tablets.items():
                if not isinstance(slots, dict):
                    continue
                for slot, state in slots.items():
                    key = (str(mid), str(tid), str(scheduled_day), str(slot))
                    if key in known:
                        continue
                    if isinstance(state, dict):
                        taken = bool(state.get("taken", False))
                        updated_at = state.get("updated_at")
                    else:
                        taken = bool(state)
                        updated_at = None
                    tablet_snapshot = None
                    for t in data["tablets"].get(str(mid), []):
                        if str(t.get("id")) == str(tid):
                            tablet_snapshot = t
                            break
                    data["history"].append({
                        "id": str(uuid.uuid4()), "member_id": str(mid), "tablet_id": str(tid),
                        "member_name": next((m.get("name") for m in data["members"] if str(m.get("id")) == str(mid)), "Unknown member"),
                        "tablet_name": tablet_snapshot.get("name", "Deleted tablet") if tablet_snapshot else "Deleted tablet",
                        "description": tablet_snapshot.get("description", "") if tablet_snapshot else "",
                        "scheduled_date": str(scheduled_day), "slot": str(slot), "taken": taken,
                        "updated_at": updated_at, "legacy": True
                    })
                    known.add(key)
    data["schema_version"] = 3
    return data


def github_config():
    cfg = st.secrets.get("github", {})
    owner = clean_text(cfg.get("owner"))
    repo = clean_text(cfg.get("repo"))
    branch = clean_text(cfg.get("branch", "main")) or "main"
    token = clean_text(cfg.get("token"))
    path = clean_text(cfg.get("file_path", "data/tablet_tracker.json")) or "data/tablet_tracker.json"
    if not all([owner, repo, token]):
        st.error("GitHub settings are missing. Add owner, repo and token under Streamlit Secrets.")
        st.stop()
    return owner, repo, branch, token, path


def github_get():
    owner, repo, branch, token, path = github_config()
    url = f"{API_ROOT}/repos/{owner}/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    response = requests.get(url, headers=headers, params={"ref": branch}, timeout=30)
    if response.status_code == 404:
        return normalize_data(DEFAULT_DATA.copy()), None
    if response.status_code != 200:
        raise RuntimeError(f"GitHub read failed ({response.status_code}): {response.text[:500]}")
    payload = response.json()
    try:
        decoded = base64.b64decode(payload["content"]).decode("utf-8")
        raw = json.loads(decoded)
    except Exception as exc:
        raise RuntimeError(f"Could not decode the GitHub JSON file: {exc}")
    return normalize_data(raw), payload.get("sha")


def github_put(data, expected_sha):
    owner, repo, branch, token, path = github_config()
    url = f"{API_ROOT}/repos/{owner}/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    # Fetch latest SHA immediately before update. If it changed, stop instead of overwriting.
    latest = requests.get(url, headers=headers, params={"ref": branch}, timeout=30)
    latest_sha = latest.json().get("sha") if latest.status_code == 200 else None
    if latest.status_code not in (200, 404):
        raise RuntimeError(f"Could not check latest GitHub version ({latest.status_code}): {latest.text[:400]}")
    if latest_sha != expected_sha:
        return False, latest_sha
    content = base64.b64encode(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")).decode("ascii")
    body = {"message": f"Update tablet tracker data ({datetime.now(TZ).strftime('%Y-%m-%d %H:%M:%S')})", "content": content, "branch": branch}
    if latest_sha:
        body["sha"] = latest_sha
    response = requests.put(url, headers=headers, json=body, timeout=30)
    if response.status_code in (200, 201):
        return True, response.json().get("content", {}).get("sha")
    if response.status_code == 409:
        return False, None
    raise RuntimeError(f"GitHub save failed ({response.status_code}): {response.text[:500]}")


def load_data(force=False):
    if force or "tracker_data" not in st.session_state:
        data, sha = github_get()
        st.session_state.tracker_data = data
        st.session_state.github_sha = sha
    return st.session_state.tracker_data


def save_data(data):
    ok, new_sha = github_put(data, st.session_state.get("github_sha"))
    if not ok:
        st.error("GitHub data changed in another session. Your unsaved change was not written. Reload the app, then repeat the change.")
        st.session_state.conflict = True
        return False
    st.session_state.tracker_data = data
    st.session_state.github_sha = new_sha
    st.session_state.conflict = False
    return True


def get_member_tablets(data, member_id, active_only=False):
    result = data.get("tablets", {}).get(str(member_id), [])
    return [t for t in result if isinstance(t, dict) and (t.get("active", True) or not active_only)]


def record_status(data, member, tablet, scheduled_day, slot, taken):
    """Append every real checkbox change to history and update the current-state index."""
    mid, tid = str(member["id"]), str(tablet["id"])
    day = str(scheduled_day)
    data.setdefault("records", {}).setdefault(day, {}).setdefault(mid, {}).setdefault(tid, {})[slot] = {
        "taken": bool(taken), "updated_at": now_iso()
    }
    data.setdefault("history", []).append({
        "id": str(uuid.uuid4()), "member_id": mid, "tablet_id": tid,
        "member_name": member["name"], "tablet_name": tablet["name"],
        "description": tablet.get("description", ""), "scheduled_date": day,
        "slot": slot, "taken": bool(taken), "updated_at": now_iso(), "legacy": False
    })


def status_for(data, mid, tid, day, slot):
    try:
        value = data["records"][str(day)][str(mid)][str(tid)][slot]
        return bool(value.get("taken", False)) if isinstance(value, dict) else bool(value)
    except Exception:
        return False


def render_daily(data, member):
    st.subheader("Daily checklist")
    chosen_day = st.date_input("Scheduled date", value=datetime.now(ZoneInfo("Asia/Kolkata")).date(), key="daily_date")
    tablets = get_member_tablets(data, member["id"], active_only=True)
    if not tablets:
        st.info("No active tablets yet. Add a tablet under Manage Tablets.")
        return
    total = sum(len(t.get("schedule", [])) for t in tablets)
    done = sum(status_for(data, member["id"], t["id"], chosen_day.isoformat(), slot) for t in tablets for slot in t.get("schedule", []))
    c1, c2, c3 = st.columns(3)
    c1.metric("Scheduled", total)
    c2.metric("Taken", done)
    c3.metric("Pending", total - done)
    st.progress(done / total if total else 0)
    for tablet in tablets:
        with st.container(border=True):
            st.markdown(f"**{tablet['name']}**")
            if tablet.get("description"):
                st.caption(tablet["description"])
            cols = st.columns(max(1, len(tablet.get("schedule", []))))
            for idx, slot in enumerate(tablet.get("schedule", [])):
                key = f"check_{member['id']}_{tablet['id']}_{chosen_day.isoformat()}_{slot}"
                current = status_for(data, member["id"], tablet["id"], chosen_day.isoformat(), slot)
                # Use session state as the checkbox value; callback persists immediately.
                if key not in st.session_state:
                    st.session_state[key] = current
                def make_callback(m=member.copy(), t=tablet.copy(), d=chosen_day.isoformat(), s=slot, k=key):
                    new_value = bool(st.session_state.get(k, False))
                    fresh = st.session_state.tracker_data
                    record_status(fresh, m, t, d, s, new_value)
                    save_data(fresh)
                with cols[idx]:
                    st.checkbox(slot, key=key, on_change=make_callback)


def render_manage(data, member):
    st.subheader("Manage tablets")
    with st.expander("➕ Add a tablet", expanded=False):
        with st.form("add_tablet_form", clear_on_submit=True):
            name = st.text_input("Tablet name", placeholder="e.g. Vitamin tablet")
            description = st.text_area("Description", placeholder="Purpose, dosage notes or instructions")
            schedule = st.multiselect("Schedule", ["Morning", "Afternoon", "Night"], default=["Morning", "Night"])
            submitted = st.form_submit_button("Add tablet", type="primary")
            if submitted:
                if not name.strip():
                    st.warning("Enter a tablet name.")
                elif not schedule:
                    st.warning("Select at least one time slot.")
                else:
                    fresh = st.session_state.tracker_data
                    fresh.setdefault("tablets", {}).setdefault(str(member["id"]), []).append({
                        "id": str(uuid.uuid4()), "name": name.strip(), "description": description.strip(),
                        "active": True, "schedule": schedule
                    })
                    if save_data(fresh):
                        st.success("Tablet added.")
                        st.rerun()
    tablets = get_member_tablets(data, member["id"], active_only=False)
    if not tablets:
        st.info("No tablets added yet.")
    for tablet in tablets:
        with st.expander(f"{tablet['name']} {'(Archived)' if not tablet.get('active', True) else ''}"):
            with st.form(f"edit_{tablet['id']}"):
                new_name = st.text_input("Tablet name", value=tablet.get("name", ""))
                new_desc = st.text_area("Description", value=tablet.get("description", ""))
                new_schedule = st.multiselect("Schedule", ["Morning", "Afternoon", "Night"], default=tablet.get("schedule", ["Morning"]))
                active = st.checkbox("Active", value=tablet.get("active", True))
                save = st.form_submit_button("Save changes")
                if save:
                    if not new_name.strip() or not new_schedule:
                        st.warning("Name and at least one schedule slot are required.")
                    else:
                        fresh = st.session_state.tracker_data
                        target = next((x for x in get_member_tablets(fresh, member["id"]) if str(x["id"]) == str(tablet["id"])), None)
                        if target:
                            target.update({"name": new_name.strip(), "description": new_desc.strip(), "schedule": new_schedule, "active": active})
                            if save_data(fresh):
                                st.success("Tablet updated.")
                                st.rerun()


def build_history_rows(data, member_id):
    rows = []
    members_by_id = {str(m.get("id")): m.get("name", "Unknown member") for m in data.get("members", [])}
    # Event log is authoritative and contains each status change.
    for event in data.get("history", []):
        if not isinstance(event, dict) or str(event.get("member_id")) != str(member_id):
            continue
        updated = parse_time(event.get("updated_at"))
        rows.append({
            "Updated date": updated.strftime("%Y-%m-%d") if updated else "Unavailable",
            "Updated time": updated.strftime("%I:%M:%S %p") if updated else "Unavailable",
            "Scheduled date": event.get("scheduled_date", ""),
            "Tablet": event.get("tablet_name", "Deleted tablet"),
            "Description": event.get("description", ""),
            "Time slot": event.get("slot", ""),
            "Status": "Taken" if bool(event.get("taken", False)) else "Pending",
            "Record type": "Older saved record" if event.get("legacy") else "Status change",
            "_sort": updated.timestamp() if updated else 0,
        })
    rows.sort(key=lambda x: x["_sort"], reverse=True)
    for row in rows:
        row.pop("_sort", None)
    return rows


def render_history(data, member):
    st.subheader("History")
    st.caption("Each checkbox change is recorded separately. Updated date/time is when the status was changed; scheduled date is the date the tablet was due.")
    rows = build_history_rows(data, member["id"])
    if not rows:
        st.info("No history records are available for this member yet. Mark a tablet Taken or Pending in Daily Checklist to create the first entry.")
        return
    df = pd.DataFrame(rows)
    tablet_options = ["All"] + sorted(df["Tablet"].dropna().astype(str).unique().tolist())
    status_options = ["All", "Taken", "Pending"]
    f1, f2 = st.columns(2)
    tablet_filter = f1.selectbox("Filter by tablet", tablet_options)
    status_filter = f2.selectbox("Filter by status", status_options)
    filtered = df.copy()
    if tablet_filter != "All":
        filtered = filtered[filtered["Tablet"] == tablet_filter]
    if status_filter != "All":
        filtered = filtered[filtered["Status"] == status_filter]
    st.write(f"Showing **{len(filtered)}** of **{len(df)}** history entries")
    st.dataframe(filtered, use_container_width=True, hide_index=True)
    csv = filtered.to_csv(index=False).encode("utf-8-sig")
    st.download_button("Download history as CSV", csv, file_name=f"tablet_history_{member['name'].replace(' ', '_')}.csv", mime="text/csv")


def render_members(data):
    st.sidebar.header("Family members")
    active_members = [m for m in data.get("members", []) if m.get("active", True)]
    if active_members:
        # Show only names; IDs remain internal and are not exposed in labels.
        labels = [m["name"] for m in active_members]
        ids = [str(m["id"]) for m in active_members]
        if len(set(labels)) != len(labels):
            labels = [f"{m['name']} ({i+1})" for i, m in enumerate(active_members)]
        selected_index = st.sidebar.selectbox("Select member", range(len(active_members)), format_func=lambda i: labels[i], key="member_index")
        selected = active_members[selected_index]
    else:
        selected = None
        st.sidebar.info("Add your first family member below.")
    with st.sidebar.expander("➕ Add family member"):
        with st.form("add_member_form", clear_on_submit=True):
            member_name = st.text_input("Name")
            add = st.form_submit_button("Add member")
            if add:
                if not member_name.strip():
                    st.warning("Enter a name.")
                elif any(m.get("name", "").casefold() == member_name.strip().casefold() and m.get("active", True) for m in data.get("members", [])):
                    st.warning("A family member with that name already exists.")
                else:
                    fresh = st.session_state.tracker_data
                    fresh.setdefault("members", []).append({"id": str(uuid.uuid4()), "name": member_name.strip(), "active": True})
                    if save_data(fresh):
                        st.rerun()
    return selected


def render_backup(data):
    with st.sidebar.expander("Backup / Restore"):
        backup = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        st.download_button("Download JSON backup", backup, file_name="tablet_tracker_backup.json", mime="application/json")
        uploaded = st.file_uploader("Restore JSON backup", type=["json"], key="restore_json")
        if uploaded is not None and st.button("Restore uploaded backup", type="secondary"):
            try:
                restored = normalize_data(json.loads(uploaded.getvalue().decode("utf-8")))
                if save_data(restored):
                    st.success("Backup restored.")
                    st.rerun()
            except Exception as exc:
                st.error(f"Invalid backup: {exc}")


def main():
    st.title("💊 Family Tablet Tracker")
    st.caption("Track scheduled tablets and keep a timestamped history of every status change.")
    try:
        data = load_data()
    except Exception as exc:
        st.error(str(exc))
        st.stop()
    if "tracker_data" not in st.session_state:
        st.session_state.tracker_data = data
    selected_member = render_members(data)
    render_backup(data)
    st.sidebar.divider()
    if st.sidebar.button("🔄 Reload latest GitHub data"):
        for key in list(st.session_state.keys()):
            if key.startswith("check_"):
                del st.session_state[key]
        load_data(force=True)
        st.rerun()
    if selected_member is None:
        st.info("Add a family member from the sidebar to get started.")
        return
    st.markdown(f"### {selected_member['name']}")
    tab_daily, tab_manage, tab_history = st.tabs(["Daily Checklist", "Manage Tablets", "History"])
    with tab_daily:
        render_daily(data, selected_member)
    with tab_manage:
        render_manage(data, selected_member)
    with tab_history:
        render_history(data, selected_member)
    st.divider()
    st.caption("Data is stored in your GitHub JSON file. Keep the repository private and do not share your Streamlit app with people who should not access this family data.")


if __name__ == "__main__":
    main()
