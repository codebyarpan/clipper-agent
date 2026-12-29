"""YouTube: sign in to one channel, and upload with Google's resumable upload.

https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlencode

from .net import Reply, Unreachable, call, post_form
from .posting import NotPosted, Unsure
from .stats import Seen, number

SCOPES = ("https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly")
ENTERTAINMENT = "24"
OFFLINE = "Could not reach YouTube."
AT_ONCE = 50
REMOVED = {"copyright": "copyright", "claim": "a copyright claim", "trademark": "trademark", "legal": "a legal complaint",
           "inappropriate": "it broke the community rules", "termsOfUse": "it broke the terms of use", "duplicate": "it is a duplicate",
           "uploaderAccountSuspended": "the account is suspended", "uploaderAccountClosed": "the account is closed"}


def _countries(n: int) -> str:
    return f"{n} countr{'y' if n == 1 else 'ies'}"


def _seen(v: dict) -> Seen:
    """How one video is doing, and anything YouTube has done to it."""
    count, status, about = (v.get(k) or {} for k in ("statistics", "status", "contentDetails"))
    public, trouble, warning = status.get("privacyStatus") == "public", None, False
    state, why = status.get("uploadStatus"), status.get("rejectionReason")
    where = about.get("regionRestriction") or {}
    if state == "rejected":
        public, warning = False, why != "length"
        trouble = f"YouTube removed it: {REMOVED.get(why, why or 'no reason given')}." if warning else "YouTube removed it: too long."
    elif state == "failed":
        public, trouble = False, "YouTube could not process the video."
    elif where.get("allowed") == []:
        trouble = "It is blocked everywhere, usually because of a copyright claim."
    elif where.get("allowed"):
        trouble = f"It can only be watched in {_countries(len(where['allowed']))}, usually because of a copyright claim."
    elif where.get("blocked"):
        trouble = f"It is blocked in {_countries(len(where['blocked']))}, usually because of a copyright claim."
    elif (about.get("contentRating") or {}).get("ytRating") == "ytAgeRestricted":
        trouble = "YouTube shows it to adults only, so few people will see it."
    return Seen(number(count.get("viewCount")), number(count.get("likeCount")), number(count.get("commentCount")), public, trouble=trouble, warning=warning)


def text(title: str, caption: str) -> tuple[str, str]:
    """What YouTube will be given. It refuses < and >."""
    return tuple(t.replace("<", "").replace(">", "").strip() for t in (title, caption))


class YouTube:
    def __init__(self, keys, sign_in: str = "https://accounts.google.com/o/oauth2/v2/auth",
                 token: str = "https://oauth2.googleapis.com/token", api: str = "https://www.googleapis.com",
                 wait: float = 2):
        self.keys, self.sign_in, self.token, self.api, self.wait = keys, sign_in, token, api, wait

    # ------------------------------------------------------------ signing in
    def _app(self) -> dict:
        app = self.keys.get("google-app")
        if not app:
            raise NotPosted("Add your Google app details first.", sign_in=True)
        return app

    def sign_in_url(self, back_to: str, state: str, verifier: str) -> str:
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return f"{self.sign_in}?" + urlencode({
            "client_id": self._app()["id"], "redirect_uri": back_to, "response_type": "code", "state": state,
            "scope": " ".join(SCOPES), "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "offline", "prompt": "consent select_account"})

    def _get_token(self, **fields: str) -> dict:
        app = self._app()
        try:
            r = post_form(self.token, {"client_id": app["id"], "client_secret": app["secret"], **fields})
        except Unreachable:
            raise NotPosted(OFFLINE, retry=True) from None
        if r.status == 200:
            return r.json()
        if r.status >= 500:
            raise NotPosted("Google is having trouble.", retry=True)
        raise NotPosted("Sign in to YouTube again.", sign_in=True)

    def finish(self, code: str, back_to: str, verifier: str) -> tuple[str, str, dict]:
        """Returns the channel's id, its @name, and the key to keep."""
        t = self._get_token(code=code, redirect_uri=back_to, code_verifier=verifier, grant_type="authorization_code")
        try:
            r = call("GET", f"{self.api}/youtube/v3/channels?part=snippet&mine=true",
                     {"Authorization": f"Bearer {t['access_token']}"})
        except Unreachable:
            raise NotPosted(OFFLINE, retry=True) from None
        if r.status != 200:
            raise self._refused(r)
        items = r.json().get("items") or []
        if not items or not t.get("refresh_token"):
            raise NotPosted("That Google account has no YouTube channel, or access was not allowed.", sign_in=True)
        return items[0]["id"], items[0]["snippet"].get("customUrl", "").lstrip("@"), {"refresh": t["refresh_token"]}

    def _auth(self, account_id: str) -> dict[str, str]:
        key = self.keys.get(f"youtube:{account_id}")
        if not key:
            raise NotPosted("Sign in to YouTube again.", sign_in=True)
        return {"Authorization": f"Bearer {self._get_token(refresh_token=key['refresh'], grant_type='refresh_token')['access_token']}"}

    # ------------------------------------------------------------ posting
    def _refused(self, r: Reply) -> NotPosted:
        error = r.json().get("error")
        error = error if isinstance(error, dict) else {}
        reason = next((e.get("reason", "") for e in error.get("errors") or []), "")
        why = f"YouTube said: {error.get('message') or r.status}"
        if r.status == 401:
            return NotPosted("Sign in to YouTube again.", sign_in=True)
        if "Suspended" in reason or "Closed" in reason:
            return NotPosted(why, warning=True)
        return NotPosted(why, retry=r.status >= 500)

    def send(self, account_id: str, path: Path, title: str, caption: str, visibility: str) -> tuple[str, str]:
        title, caption = text(title, caption)
        if not title or len(title) > 100:
            raise NotPosted("YouTube titles must be 1 to 100 characters.")
        auth = self._auth(account_id)
        about = {"snippet": {"title": title, "description": caption, "categoryId": ENTERTAINMENT},
                 "status": {"privacyStatus": visibility, "selfDeclaredMadeForKids": False}}
        try:
            r = call("POST", f"{self.api}/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                     {**auth, "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4",
                      "X-Upload-Content-Length": str(path.stat().st_size)}, json.dumps(about).encode())
        except Unreachable:
            raise NotPosted(OFFLINE, retry=True) from None
        if r.status != 200 or "location" not in r.headers:
            raise self._refused(r)
        done = self._upload(r.headers["location"], auth, path).json()
        got = (done.get("status") or {}).get("privacyStatus")
        if not done.get("id"):
            raise Unsure("YouTube took the video but did not say where it is.")
        if got and got != visibility:
            raise Unsure(f"YouTube made this video {got}, not {visibility}. Check it now.")
        return done["id"], f"https://www.youtube.com/shorts/{done['id']}"

    def stats(self, account_id: str, ids: list[str]) -> dict[str, Seen]:
        auth, found = self._auth(account_id), {}
        for n in range(0, len(ids), AT_ONCE):
            some = ids[n:n + AT_ONCE]
            try:
                r = call("GET", f"{self.api}/youtube/v3/videos?" + urlencode(
                    {"part": "statistics,status,contentDetails", "id": ",".join(some), "maxResults": AT_ONCE}), auth)
            except Unreachable:
                raise NotPosted(OFFLINE, retry=True) from None
            if r.status != 200:
                raise self._refused(r)
            items = r.json().get("items")
            if not isinstance(items, list):
                raise NotPosted("YouTube's answer could not be read.", retry=True)
            found |= {i: Seen(public=False, gone=True) for i in some} | {v["id"]: _seen(v) for v in items}
        return found

    def _upload(self, place: str, auth: dict, path: Path) -> Reply:
        size, reply = path.stat().st_size, None
        try:
            reply = call("PUT", place, {**auth, "Content-Type": "video/mp4"}, path, timeout=600)
        except Unreachable:
            pass
        for turn in range(6):
            if reply is not None and reply.status in (200, 201):
                return reply
            if reply is not None and reply.status != 308 and reply.status < 500:
                if turn == 0:
                    raise self._refused(reply)
                break
            time.sleep(self.wait * 2 ** turn)
            try:  # ask how much arrived, which also says whether it had in fact finished
                reply = call("PUT", place, {**auth, "Content-Range": f"bytes */{size}", "Content-Length": "0"}, b"")
                if reply.status == 308:
                    start = int(reply.headers["range"].rsplit("-", 1)[1]) + 1 \
                        if "range" in reply.headers else 0
                    reply = call("PUT", place, {**auth, "Content-Type": "video/mp4",
                                                "Content-Range": f"bytes {start}-{size - 1}/{size}"},
                                 path, start, timeout=600)
            except Unreachable:
                reply = None
        raise Unsure("The connection to YouTube kept dropping. Check the channel for this video.")
