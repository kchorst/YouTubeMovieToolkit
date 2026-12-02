# ------------------------------------------------------------
# cot_analytics.py
# Version: 1.0.0
#
# Purpose:
#   Pull YouTube Analytics for all videos on the YouTube Video Toolkit
#   channel. Discovers videos automatically — works on videos
#   uploaded manually as well as via youtube_upload.py.
#
# Features:
#   - Auto-discovers all videos on the channel via YouTube Data API
#   - Matches videos to folder_name via upload_log.json where possible
#   - Pulls per-video analytics: views, watch time, CTR, countries,
#     traffic sources, subscribers, impressions
#   - Writes analytics.csv sorted by views descending
#   - Prints top 10 leaderboard after pulling
#   - Overwrites existing rows on re-run (always fresh data)
#   - date_pulled recorded per row
#
# Usage:
#   python cot_analytics.py
#   Or via cot_pipeline.py UC5
#
# Notes:
#   - YouTube Analytics data has a 2-3 day delay
#   - Requires YouTube Analytics API enabled in Google Cloud Console
#   - token.json must include analytics scope (delete old token.json
#     and re-authenticate if upgrading from youtube_upload.py only)
#
# Dependencies:
#   pip install google-auth google-auth-oauthlib google-auth-httplib2
#   pip install google-api-python-client
# ------------------------------------------------------------

import os
import sys
import csv
import json
import tempfile
from datetime import datetime, timedelta
import argparse
import socket

# Force UTF-8 stdout/stderr on Windows so box-drawing characters don't crash on cp1252 consoles
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from googleapiclient.errors import HttpError
from cot_core.last_run_utils import write_json_atomic
from cot_core.youtube_requests import RequestBudget

try:
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    import google_auth_httplib2
    import httplib2
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
except ImportError:
    print("ERROR: Google API libraries not installed.")
    print("Run:")
    print("  pip install google-auth google-auth-oauthlib google-auth-httplib2")
    print("  pip install google-api-python-client")
    sys.exit(1)

_ORIG_GETADDRINFO = None

def _maybe_force_ipv4():
    global _ORIG_GETADDRINFO
    val = os.environ.get("COT_FORCE_IPV4", "").strip().lower()
    if val not in {"1", "true", "yes", "on"}:
        return
    if _ORIG_GETADDRINFO is not None:
        return
    _ORIG_GETADDRINFO = socket.getaddrinfo

    def _getaddrinfo_ipv4_only(host, port, family=0, type=0, proto=0, flags=0):
        infos = _ORIG_GETADDRINFO(host, port, family, type, proto, flags)
        ipv4 = [i for i in infos if i and i[0] == socket.AF_INET]
        return ipv4 or infos

    socket.getaddrinfo = _getaddrinfo_ipv4_only


# ------------------------------------------------------------
# CONFIGURATION — loaded from cot_config.json
# ------------------------------------------------------------

_SCRIPTS_DIR_DEFAULT = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR_DEFAULT not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR_DEFAULT)

try:
    import cot_config as _cfg
    _cfg.load(gui_mode=True)
except Exception:
    _cfg = None

def _c(key, default=""):
    try:
        return _cfg.get(key, default) if _cfg else default
    except Exception:
        return default

SCRIPTS_DIR     = _c("SCRIPTS_DIR", _SCRIPTS_DIR_DEFAULT) or _SCRIPTS_DIR_DEFAULT
OUTPUT_DIR      = _c("OUTPUT_DIR", os.path.join(os.path.expanduser("~"), "Pictures", "YouTubeVideos"))
ANALYTICS_LOG_FILE = os.path.join(OUTPUT_DIR, "analytics_log.txt")

CLIENT_SECRETS  = _c("CLIENT_SECRETS", os.path.join(SCRIPTS_DIR, "client_secrets.json"))
TOKEN_FILE      = _c("TOKEN_FILE", os.path.join(SCRIPTS_DIR, "token.json"))
UPLOAD_LOG      = _c("UPLOAD_LOG", os.path.join(OUTPUT_DIR,  "upload_log.json"))
ANALYTICS_CSV   = os.path.join(OUTPUT_DIR,  "analytics.csv")

# OAuth scopes — covers upload + analytics + reporting
SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/yt-analytics-monetary.readonly",
]

# Analytics date range — how far back to pull data
# YouTube Analytics has a 2-3 day delay so end date is 3 days ago
DAYS_BACK       = 365 * 3      # Pull up to 3 years of history
DATE_END_OFFSET = 3            # End 3 days ago to avoid empty data

# Top countries to report
TOP_COUNTRIES   = 5

# Leaderboard size
LEADERBOARD_N   = 10

# Analytics CSV columns
CSV_FIELDS = [
    "folder_name",
    "youtube_id",
    "youtube_url",
    "title",
    "published_at",
    "views",
    "watch_time_minutes",
    "avg_view_duration_seconds",
    "avg_view_duration_formatted",
    "subscribers_gained",
    "subscribers_lost",
    "top_country_1",
    "top_country_2",
    "top_country_3",
    "top_country_4",
    "top_country_5",
    "traffic_search",
    "traffic_suggested",
    "traffic_external",
    "traffic_direct",
    "traffic_other",
    "date_pulled",
]


# ------------------------------------------------------------
# LOGGING
# ------------------------------------------------------------

def log(msg, also_print=True):
    """Write timestamped message to console and log file."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_path = os.path.join(OUTPUT_DIR, "analytics_log.txt")
    line      = f"[{timestamp}] {msg}"
    if also_print:
        print(line)
    try:
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        if not also_print:
            print(line, file=sys.stderr)


# ------------------------------------------------------------
# OAUTH AUTHENTICATION
# ------------------------------------------------------------

def authenticate(*, budget=None):
    """Authenticate both API clients with a bounded OAuth callback."""
    budget = budget or RequestBudget.start(300)
    budget.check()
    _maybe_force_ipv4()
    if not os.path.isfile(CLIENT_SECRETS):
        raise FileNotFoundError(f"Client secrets file not found: {CLIENT_SECRETS}")

    creds = None
    if os.path.isfile(TOKEN_FILE):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        except (OSError, ValueError):
            pass

    if creds and creds.expired and creds.refresh_token:
        request = Request()

        def bounded_refresh(*args, **kwargs):
            budget.check()
            kwargs["timeout"] = min(30, budget.remaining())
            return request(*args, **kwargs)

        try:
            creds.refresh(bounded_refresh)
        except InterruptedError:
            raise
        except Exception:
            creds = None
        if creds and creds.valid:
            write_json_atomic(TOKEN_FILE, json.loads(creds.to_json()))

    if not creds or not creds.valid:
        budget.check()
        print("\n  Opening browser for Google authentication...")
        flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS, SCOPES)
        creds = flow.run_local_server(port=0, timeout_seconds=min(120, budget.remaining()),
                                      timeout=min(30, budget.remaining()))
        budget.check()
        write_json_atomic(TOKEN_FILE, json.loads(creds.to_json()))

    http = google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(timeout=30))
    return build("youtube", "v3", http=http), build("youtubeAnalytics", "v2", http=http)


# ------------------------------------------------------------
# UPLOAD LOG
# ------------------------------------------------------------

def load_upload_log():
    """
    Load upload_log.json.
    Returns dict: { folder_name: { youtube_id, title, ... } }
    Also builds reverse map: { youtube_id: folder_name }
    """
    if not os.path.isfile(UPLOAD_LOG):
        return {}, {}

    try:
        with open(UPLOAD_LOG, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}, {}

    if not isinstance(data, dict):
        return {}, {}
    # Preserve old folder-name entries, but prefer exact new movie identities.
    reverse = {str(v["youtube_id"]): k for k, v in data.items()
               if not str(k).startswith('_') and isinstance(v, dict) and v.get("youtube_id")}
    modern = data.get('_movies', {})
    if isinstance(modern, dict):
        for movie in modern.values():
            if isinstance(movie, dict) and movie.get('youtube_id'):
                reverse[str(movie['youtube_id'])] = str(movie.get('folder_name') or '')
    return data, reverse


# ------------------------------------------------------------
# CHANNEL VIDEO DISCOVERY
# ------------------------------------------------------------

def get_channel_id(youtube, *, budget=None):
    """Use the configured channel when present; require confirmation if ambiguous."""
    budget = budget or RequestBudget.start(120)
    result = budget.read(youtube.channels().list(part="id,snippet", mine=True), attempts=3)
    channels = {row["id"]: (row.get("snippet") or {}).get("title", row["id"])
                for row in result.get("items", []) if row.get("id")}
    preferred = _c("YT_CHANNEL_ID", "")
    if preferred and preferred not in channels:
        raise PermissionError("The connected OAuth account does not own the selected YouTube channel.")
    if not preferred and len(channels) != 1:
        raise RuntimeError("Select one connected YouTube channel ID in Settings before pulling analytics.")
    channel_id = preferred or next(iter(channels))
    log(f"  Channel: {channels[channel_id]} ({channel_id})")
    return channel_id


def discover_all_videos(youtube, channel_id, cancel_event=None, *, budget=None):
    """Read each page of the selected channel's authoritative uploads playlist."""
    budget = budget or RequestBudget.start(300, cancel_event)
    result = budget.read(youtube.channels().list(part="contentDetails", id=channel_id), attempts=3)
    channels = result.get("items", [])
    details = next((row.get("contentDetails") or {} for row in channels
                    if row.get("id") == channel_id), {})
    uploads = (details.get("relatedPlaylists") or {}).get("uploads")
    if not uploads:
        raise RuntimeError("The connected channel's uploads playlist is unavailable.")

    videos = {}
    token = None
    tokens = set()
    print("  Discovering channel videos...", end="", flush=True)
    while True:
        try:
            response = budget.read(youtube.playlistItems().list(
                part="snippet,contentDetails", playlistId=uploads, pageToken=token,
                maxResults=50), attempts=3)
        except HttpError as exc:
            raise RuntimeError("Analytics discovery is incomplete. The previous report was kept.") from exc

        for item in response.get("items", []):
            snippet = item.get("snippet") or {}
            content = item.get("contentDetails") or {}
            video_id = content.get("videoId") or (snippet.get("resourceId") or {}).get("videoId")
            if video_id and video_id not in videos:
                videos[video_id] = {
                    "youtube_id": video_id,
                    "title": snippet.get("title") or video_id,
                    "published_at": (content.get("videoPublishedAt") or snippet.get("publishedAt") or "")[:10],
                }
        token = response.get("nextPageToken")
        if not token:
            break
        if token in tokens:
            raise RuntimeError("Analytics discovery is incomplete. YouTube returned a repeated page token.")
        tokens.add(token)
        print(".", end="", flush=True)

    print(f" {len(videos)} videos found.\n")
    return list(videos.values())


# ------------------------------------------------------------
# ANALYTICS PULLING
# ------------------------------------------------------------

def get_date_range():
    """
    Calculate start and end dates for analytics query.
    End date is 3 days ago (YouTube data delay).
    Start date is DAYS_BACK days before end date.
    Returns (start_date, end_date) as YYYY-MM-DD strings.
    """
    end_date   = datetime.now() - timedelta(days=DATE_END_OFFSET)
    start_date = end_date - timedelta(days=DAYS_BACK)
    return start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d")


def _report_rows(analytics, *, dimensions, youtube_id, start_date, end_date,
                 metrics, budget, channel_id, **kwargs):
    request = analytics.reports().query(
        ids=f"channel=={channel_id}", startDate=start_date, endDate=end_date,
        metrics=metrics, filters=f"video=={youtube_id}", dimensions=dimensions, **kwargs)
    try:
        result = budget.read(request, attempts=3)
    except HttpError as exc:
        raise RuntimeError(
            f"Analytics metrics are incomplete for video {youtube_id} ({dimensions}). "
            "The previous report was kept.") from exc
    return result.get("rows", [])


def pull_video_metrics(analytics, youtube_id, start_date, end_date, *, budget=None, channel_id="MINE"):
    rows = _report_rows(
        analytics, dimensions="video", youtube_id=youtube_id, start_date=start_date, end_date=end_date,
        metrics="views,estimatedMinutesWatched,averageViewDuration,subscribersGained,subscribersLost",
        budget=budget or RequestBudget.start(120), channel_id=channel_id,
    )
    if not rows:
        return {}
    row = rows[0]
    return {
        "views": int(row[1]), "watch_time_minutes": round(float(row[2]), 1),
        "avg_view_duration_seconds": int(row[3]),
        "subscribers_gained": int(row[4]), "subscribers_lost": int(row[5]),
    }


def pull_top_countries(analytics, youtube_id, start_date, end_date, *, budget=None, channel_id="MINE"):
    rows = _report_rows(
        analytics, dimensions="country", youtube_id=youtube_id, start_date=start_date,
        end_date=end_date, metrics="views", budget=budget or RequestBudget.start(120),
        channel_id=channel_id, sort="-views", maxResults=TOP_COUNTRIES,
    )
    return [row[0] for row in rows]


def pull_traffic_sources(analytics, youtube_id, start_date, end_date, *, budget=None, channel_id="MINE"):
    rows = _report_rows(
        analytics, dimensions="insightTrafficSourceType", youtube_id=youtube_id,
        start_date=start_date, end_date=end_date, metrics="views",
        budget=budget or RequestBudget.start(120), channel_id=channel_id,
    )
    if not rows:
        return {}

    source_map = {
        "YT_SEARCH": "traffic_search", "RELATED_VIDEO": "traffic_suggested",
        "EXT_URL": "traffic_external", "DIRECT_OR_UNKNOWN": "traffic_direct",
    }
    total = sum(int(row[1]) for row in rows)
    result = dict.fromkeys((*source_map.values(), "traffic_other"), 0.0)
    for source, views in rows:
        if total > 0:
            key = source_map.get(source, "traffic_other")
            result[key] += int(views) / total * 100
    return {key: round(value, 1) for key, value in result.items()}


def format_duration(seconds):
    """Convert seconds to MM:SS string for readability."""
    if not seconds:
        return "0:00"
    mins = seconds // 60
    secs = seconds % 60
    return f"{mins}:{secs:02d}"


# ------------------------------------------------------------
# ANALYTICS CSV
# ------------------------------------------------------------

def save_analytics_csv(rows, *, budget=None):
    """Publish a complete report by replacing the old CSV in one operation."""
    target = os.path.abspath(ANALYTICS_CSV)
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    sorted_rows = sorted(rows, key=lambda row: (
        row.get("views") is not None, row.get("views") or 0), reverse=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8", dir=parent,
                                         prefix=".analytics-", suffix=".tmp", delete=False) as stream:
            temporary = stream.name
            writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(sorted_rows)
            stream.flush()
            os.fsync(stream.fileno())
        if budget is not None:
            budget.check()
        os.replace(temporary, target)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
    log(f"  Analytics saved: {target}")
    return sorted_rows


def load_analytics_csv():
    """
    Load analytics data from analytics.csv and convert numerical fields.
    Returns list of dicts.
    """
    if not os.path.isfile(ANALYTICS_CSV):
        return []

    rows = []
    with open(ANALYTICS_CSV, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            # Convert numeric fields back to numbers
            for key in ["views", "avg_view_duration_seconds", "subscribers_gained", "subscribers_lost"]:
                row[key] = int(row[key]) if row.get(key) else None
            for key in [
                "watch_time_minutes", "traffic_search", "traffic_suggested",
                "traffic_external", "traffic_direct", "traffic_other",
            ]:
                row[key] = float(row[key]) if row.get(key) else None
            rows.append(row)
    return rows


# ------------------------------------------------------------
# LEADERBOARD
# ------------------------------------------------------------

def print_leaderboard(sorted_rows, n=LEADERBOARD_N):
    """Print top N videos by views as a formatted leaderboard."""
    print(f"\n{'='*70}")
    print(f"  TOP {n} VIDEOS BY VIEWS — YouTube Video Toolkit")
    print(f"{'='*70}")
    print(f"  {'#':<4} {'TITLE':<40} {'VIEWS':>8} {'WATCH TIME':>12} {'AVG DUR':>8}")
    print(f"  {'─'*4} {'─'*40} {'─'*8} {'─'*12} {'─'*8}")

    for i, row in enumerate(sorted_rows[:n], 1):
        title    = row.get("title", "")[:39]
        views    = f"{row['views']:,}" if row.get("views") is not None else "—"
        wt_mins  = row.get("watch_time_minutes", 0)
        wt_str   = f"{wt_mins:,.0f} min" if wt_mins else "—"
        avg_dur  = row.get("avg_view_duration_formatted", "—")
        print(f"  {i:<4} {title:<40} {views:>8} {wt_str:>12} {avg_dur:>8}")

    print(f"{'='*70}\n")


# ------------------------------------------------------------
# MAIN ANALYTICS PULL
# ------------------------------------------------------------

def run_analytics(cancel_event=None):
    """
    Main analytics pull function.
    1. Authenticate
    2. Discover all channel videos
    3. Pull analytics per video
    4. Save CSV and print leaderboard
    """
    budget = RequestBudget.start(1800, cancel_event)
    print("\n  Authenticating...")
    youtube, analytics = authenticate(budget=budget)
    print("  Authenticated.\n")

    # Get channel
    channel_id = get_channel_id(youtube, budget=budget)

    # Discover all videos
    videos = discover_all_videos(youtube, channel_id, budget=budget)
    if not videos:
        print("  No videos found on channel.")
        return

    # Load upload log for folder_name matching
    upload_log, reverse_log = load_upload_log()

    # Date range
    start_date, end_date = get_date_range()
    log(f"  Analytics period: {start_date} to {end_date}")

    # Pull analytics per video
    print(f"  Pulling analytics for {len(videos)} videos...\n")
    date_pulled = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    results     = []
    done        = 0

    for i, video in enumerate(videos, 1):
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Analytics stopped; existing analytics.csv was not overwritten")
        youtube_id = video["youtube_id"]
        title      = video["title"]
        folder_name = reverse_log.get(youtube_id, "")

        print(f"  [{i}/{len(videos)}] {title[:55]}...", end="\r")

        # Pull all metrics
        kwargs = {"budget": budget, "channel_id": channel_id}
        metrics = pull_video_metrics(analytics, youtube_id, start_date, end_date, **kwargs)
        countries = pull_top_countries(analytics, youtube_id, start_date, end_date, **kwargs)
        traffic = pull_traffic_sources(analytics, youtube_id, start_date, end_date, **kwargs)

        # Pad countries list to TOP_COUNTRIES length
        while len(countries) < TOP_COUNTRIES:
            countries.append("")

        # Format average view duration
        avg_dur_sec = metrics.get("avg_view_duration_seconds")

        row = {
            "folder_name":                folder_name,
            "youtube_id":                 youtube_id,
            "youtube_url":                f"https://youtu.be/{youtube_id}",
            "title":                      title,
            "published_at":               video["published_at"],
            "views":                      metrics.get("views"),
            "watch_time_minutes":         metrics.get("watch_time_minutes"),
            "avg_view_duration_seconds":  avg_dur_sec,
            "avg_view_duration_formatted": format_duration(avg_dur_sec) if avg_dur_sec is not None else "—",
            "subscribers_gained":         metrics.get("subscribers_gained"),
            "subscribers_lost":           metrics.get("subscribers_lost"),
            "top_country_1":              countries[0],
            "top_country_2":              countries[1],
            "top_country_3":              countries[2],
            "top_country_4":              countries[3],
            "top_country_5":              countries[4],
            "traffic_search":             traffic.get("traffic_search"),
            "traffic_suggested":          traffic.get("traffic_suggested"),
            "traffic_external":           traffic.get("traffic_external"),
            "traffic_direct":             traffic.get("traffic_direct"),
            "traffic_other":              traffic.get("traffic_other"),
            "date_pulled":                date_pulled,
        }

        results.append(row)
        done += 1

    print(f"\n  Pulled analytics for {done} videos.        ")

    # Do not replace the previous analytics file after a cancellation.
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Analytics stopped; existing analytics.csv was not overwritten")
    # Save and display
    sorted_rows = save_analytics_csv(results, budget=budget)
    print_leaderboard(sorted_rows)


# ------------------------------------------------------------
# MAIN
# ------------------------------------------------------------

def main():
    print("╔══════════════════════════════════════════════════════╗")
    print("║      YouTube Video Toolkit — Analytics               ║")
    print("║                cot_analytics.py                      ║")
    print("║                Version 1.0.0                         ║")
    print("╚══════════════════════════════════════════════════════╝")
    print()
    print("  NOTE: YouTube Analytics data has a 2-3 day delay.")
    print(f"  Analytics CSV: {ANALYTICS_CSV}")
    print()

    parser = argparse.ArgumentParser(description="YouTube Video Toolkit — Analytics")
    parser.add_argument(
        "--action",
        choices=["A", "L", "Q"],
        help="A=pull analytics, L=leaderboard only, Q=quit. If omitted, prompts when interactive.",
    )
    args = parser.parse_args()

    choice = (args.action or "").strip().upper() if args.action else ""

    if not choice:
        print("  SELECT ACTION")
        print("  A. Pull analytics for all channel videos")
        print("  L. Show leaderboard from existing analytics.csv")
        print("  Q. Quit")
        print()

        if not sys.stdin or not sys.stdin.isatty():
            log("  ERROR: No interactive console available. Re-run with --action A or --action L.")
            return

        while True:
            choice = input("  Choice: ").strip().upper()
            if choice in ("A", "L", "Q"):
                break
            print("  Invalid choice.")

    if choice == "Q":
        print("  Goodbye.")
        return

    elif choice == "L":
        # Load and display existing analytics without re-pulling
        if not os.path.isfile(ANALYTICS_CSV):
            log(f"  ERROR: Analytics CSV not found at {ANALYTICS_CSV}")
            return
        log("  Loading analytics from CSV...")
        sorted_rows = load_analytics_csv()
        if not sorted_rows:
            log("  No data found in analytics.csv.")
            return
        print_leaderboard(sorted_rows)

    elif choice == "A":
        try:
            run_analytics()
        except (OSError, RuntimeError, HttpError, ValueError) as exc:
            log(f"  Analytics pull failed: {exc}")
            return 1

    print("  Done.")


if __name__ == "__main__":
    sys.exit(main())