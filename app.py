from flask import Flask, render_template, jsonify, send_file, abort
from pymongo import MongoClient
from datetime import datetime, timezone
from urllib.parse import quote_plus
import pandas as pd
import io, os, sys, socket, webbrowser

# ─── Resource path (EXE support) ─────────────────────────────
def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.dirname(os.path.abspath(__file__))  # ← fixed: always uses app.py's own folder
    return os.path.join(base_path, relative_path)

template_dir = resource_path("templates")
static_dir   = resource_path("static")
app = Flask(__name__, template_folder=template_dir, static_folder=static_dir)

# ─── MongoDB ──────────────────────────────────────────────────
username = quote_plus("RealtimeEcolyser")
password = quote_plus("EcolyserServer@$7272")
uri = f"mongodb://{username}:{password}@172.104.172.168:34090/oms_backend?authSource=oms_backend"
client = MongoClient(uri)
db         = client["oms_backend"]
collection = db["Device"]

# ─── Helpers ─────────────────────────────────────────────────
def format_duration(minutes):
    minutes = int(minutes)
    d, h, m = minutes // 1440, (minutes % 1440) // 60, minutes % 60
    if d > 0:  return f"{d}d {h}h {m}m"
    if h > 0:  return f"{h}h {m}m"
    return f"{m}m"

def get_severity(diff_minutes):
    if diff_minutes >= 1440: return "critical"
    if diff_minutes >= 60:   return "warning"
    return "normal"

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

# ─── Core fetch ───────────────────────────────────────────────
def fetch_live_sites(now):
    """
    Separate query for LIVE devices — broader than the offline query.
    Counts every active device (status=True) that sent a heartbeat
    within the last 2 minutes, regardless of site_info.status.
    """
    live_query = {
        "status": True,
        "site_info.category": {"$ne": "AAQMS"},
        "last_heart_beat_received": {"$exists": True},
    }
    live_sites = []
    for device in collection.find(live_query):
        last_hb = device.get("last_heart_beat_received")
        if not last_hb:
            continue
        try:
            hb = datetime.fromtimestamp(last_hb, tz=timezone.utc)
        except Exception:
            continue
        if (now - hb).total_seconds() / 60 <= 2:
            site_info = device.get("site_info", {})
            live_sites.append({
                "site_name": site_info.get("site_name", "Unknown Site"),
                "state":     site_info.get("state", "Unknown State"),
                "category":  site_info.get("category", "Unknown"),
                "device_id": str(device.get("id", device.get("_id", ""))),
                "last_seen": hb.strftime("%Y-%m-%d %H:%M:%S UTC"),
            })
    return live_sites


def fetch_all_offline():
    now = datetime.now(timezone.utc)

    # Live devices — separate, broader query
    live_sites = fetch_live_sites(now)

    # Offline devices — strict query (active sites only)
    query = {
        "site_info.status": True,
        "status": True,
        "site_info.category": {"$ne": "AAQMS"},
        "last_heart_beat_received": {"$exists": True},
    }

    state_frames = {}
    state_counts = {}
    state_meta   = {}

    for device in collection.find(query):
        site_info = device.get("site_info", {})
        site_name = site_info.get("site_name", "Unknown Site")
        state     = site_info.get("state", "Unknown State")
        category  = site_info.get("category", "Unknown")
        device_id = str(device.get("id", device.get("_id", "")))
        last_hb   = device.get("last_heart_beat_received")

        if not last_hb:
            continue
        try:
            hb = datetime.fromtimestamp(last_hb, tz=timezone.utc)
        except Exception:
            continue

        diff_minutes = (now - hb).total_seconds() / 60

        # Skip live devices — already counted above
        if diff_minutes <= 2:
            continue

        # ── Offline ──
        severity = get_severity(diff_minutes)

        if state not in state_frames:
            state_frames[state] = []
            state_counts[state] = 0
            state_meta[state]   = {
                "critical": 0, "warning": 0, "normal": 0,
                "worst_minutes": 0, "categories": {}
            }

        state_frames[state].append({
            "site_name":        site_name,
            "device_id":        device_id,
            "category":         category,
            "offline_duration": format_duration(diff_minutes),
            "minutes":          round(diff_minutes, 2),
            "severity":         severity,
            "last_seen":        hb.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "state":            state,
        })

        state_counts[state] += 1
        state_meta[state][severity] += 1
        state_meta[state]["worst_minutes"] = max(
            state_meta[state]["worst_minutes"], diff_minutes)
        cat = state_meta[state]["categories"]
        cat[category] = cat.get(category, 0) + 1

    for state in state_frames:
        state_frames[state].sort(key=lambda x: x["minutes"], reverse=True)

    return state_frames, state_counts, state_meta, live_sites


# ─── Routes ───────────────────────────────────────────────────
@app.route("/")
def dashboard():
    return render_template("dashboard.html")

@app.route("/state/<state_name>")
def state_dashboard(state_name):
    return render_template("state_dashboard.html", state_name=state_name)

# ─── API ──────────────────────────────────────────────────────
@app.route("/data")
def data():
    state_frames, state_counts, state_meta, live_sites = fetch_all_offline()
    total_offline = sum(state_counts.values())

    global_sev = {"critical": 0, "warning": 0, "normal": 0}
    for m in state_meta.values():
        for sev in ("critical", "warning", "normal"):
            global_sev[sev] += m[sev]

    top_states = sorted(state_counts.items(), key=lambda x: x[1], reverse=True)[:5]

    # Flat list of all offline devices (for drawer)
    all_offline = []
    for devs in state_frames.values():
        all_offline.extend(devs)
    all_offline.sort(key=lambda x: x["minutes"], reverse=True)

    return jsonify({
        "state_frames":    state_frames,
        "state_counts":    state_counts,
        "state_meta":      state_meta,
        "total_offline":   total_offline,
        "severity_totals": global_sev,
        "top_states":      [{"state": s, "count": c} for s, c in top_states],
        "live_count":      len(live_sites),
        "live_sites":      live_sites,
        "all_offline":     all_offline,
        "network_url":     f"http://{get_local_ip()}:5000",
        "as_of":           datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    })

@app.route("/state_data/<state_name>")
def state_data(state_name):
    state_frames, state_counts, state_meta, _ = fetch_all_offline()
    if state_name not in state_frames:
        return jsonify({"state": state_name, "devices": [], "count": 0, "meta": {},
                        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")})
    return jsonify({
        "state":   state_name,
        "devices": state_frames[state_name],
        "count":   state_counts[state_name],
        "meta":    state_meta[state_name],
        "as_of":   datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    })

# ─── Excel ────────────────────────────────────────────────────
def build_excel(state_frames, state_counts):
    all_data = []
    for state, records in state_frames.items():
        for r in records:
            all_data.append({
                "State": state, "Site Name": r["site_name"],
                "Device ID": r["device_id"], "Category": r["category"],
                "Last Seen": r["last_seen"], "Offline Duration": r["offline_duration"],
                "Minutes Offline": r["minutes"], "Severity": r["severity"].upper(),
            })
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        if all_data:
            pd.DataFrame(all_data).to_excel(writer, index=False, sheet_name="Offline Devices")
        pd.DataFrame(list(state_counts.items()), columns=["State", "Offline Count"])\
          .sort_values("Offline Count", ascending=False)\
          .to_excel(writer, sheet_name="Summary", index=False)
    output.seek(0)
    return output

@app.route("/download_excel")
def download_excel():
    state_frames, state_counts, _, __ = fetch_all_offline()
    if not any(state_frames.values()):
        return jsonify({"message": "No offline data found"})
    return send_file(build_excel(state_frames, state_counts),
        download_name=f"offline_all_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
        as_attachment=True,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@app.route("/download_excel/<state_name>")
def download_excel_state(state_name):
    state_frames, state_counts, _, __ = fetch_all_offline()
    if state_name not in state_frames:
        abort(404)
    return send_file(
        build_excel({state_name: state_frames[state_name]}, {state_name: state_counts[state_name]}),
        download_name=f"offline_{state_name.replace(' ','_')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
        as_attachment=True,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ─── Main ─────────────────────────────────────────────────────
if __name__ == "__main__":
    webbrowser.open("http://127.0.0.1:5000")
    app.run(debug=False, host="0.0.0.0", port=5000)
