import json
import os
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from config import target_publish_iso_cairo

class NotUploaded(RuntimeError):
    """YouTube refused the request, so no video was created and trying later is safe."""


def _youtube():
    creds = Credentials.from_authorized_user_info(
        json.loads(os.environ["YT_TOKEN_JSON"]),
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    return build("youtube", "v3", credentials=creds)


def set_thumbnail(video_id: str, image_path: str) -> None:
    _youtube().thumbnails().set(videoId=video_id, media_body=MediaFileUpload(image_path)).execute()


def upload_scheduled_video(video_path: str, title: str, description: str, tags: list[str], hour: int = 18, publish_at: str | None = None) -> str:
    youtube = _youtube()
    publish_at = publish_at or target_publish_iso_cairo(hour)

    body = {
        "snippet": {
            "title": title.replace("<", "").replace(">", "")[:100],
            # the limit is 5000 bytes, and Arabic letters take two
            "description": description.replace("<", "").replace(">", "").encode()[:4900].decode("utf-8", "ignore"),
            "tags": tags[:20],
            "categoryId": "24",
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(video_path, chunksize=5 * 1024 * 1024, resumable=True)
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    try:
        while resp is None:
            # retries resume the same upload session, so they can't create a second video
            _, resp = req.next_chunk(num_retries=5)
    except RefreshError as exc:
        raise NotUploaded(f"YouTube login failed: {exc}") from exc
    except HttpError as exc:
        if exc.resp.status in (400, 401, 403):
            raise NotUploaded(f"YouTube refused the upload: {exc}") from exc
        raise
    return resp["id"]
