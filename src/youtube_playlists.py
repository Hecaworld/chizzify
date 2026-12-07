"""Best-effort YouTube playlist management for series uploads.

Requires OAuth youtube.force-ssl scope. A legacy upload-only token must be
reconnected with the expanded permission before playlist operations work.
"""
import re
import pipeline


def add_to_series_playlist(video_url: str, title: str) -> str:
    match = re.search(r"[?&]v=([\w-]{11})", video_url)
    if not match:
        raise ValueError("Cannot determine uploaded YouTube video ID")
    service = pipeline.get_youtube_service()
    response = service.playlists().list(part="snippet", mine=True, maxResults=50)
    playlist_id = None
    while response:
        data = response.execute()
        for item in data.get("items", []):
            if item.get("snippet", {}).get("title") == title:
                playlist_id = item["id"]
                break
        if playlist_id:
            break
        response = service.playlists().list_next(response, data)
    if not playlist_id:
        created = service.playlists().insert(part="snippet,status", body={
            "snippet": {"title": title, "description": f"Videos from the {title} series."},
            "status": {"privacyStatus": "private"},
        }).execute()
        playlist_id = created["id"]
    # Idempotence for upload retries and interrupted runs.
    response = service.playlistItems().list(part="snippet", playlistId=playlist_id, maxResults=50)
    while response:
        data = response.execute()
        if any(item.get("snippet", {}).get("resourceId", {}).get("videoId") == match.group(1)
               for item in data.get("items", [])):
            return f"https://www.youtube.com/playlist?list={playlist_id}"
        response = service.playlistItems().list_next(response, data)
    service.playlistItems().insert(part="snippet", body={"snippet": {
        "playlistId": playlist_id,
        "resourceId": {"kind": "youtube#video", "videoId": match.group(1)},
    }}).execute()
    return f"https://www.youtube.com/playlist?list={playlist_id}"
