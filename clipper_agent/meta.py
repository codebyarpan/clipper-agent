"""Instagram and Facebook. One sign-in covers every Page you manage and the Instagram accounts linked to them.

https://developers.facebook.com/documentation/instagram-platform/content-publishing/resumable-uploads
https://developers.facebook.com/documentation/video-api/guides/reels-publishing
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

from .net import Reply, Unreachable, call, post_form
from .posting import NotPosted, Unsure

VERSION = "v27.0"
SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts", "instagram_basic",
          "instagram_content_publish")
BUSY = {1, 2, 4, 17, 32, 613}
OFFLINE = "Could not reach Meta."


@dataclass
class Found:
    platform: str
    id: str
    names: tuple[str, ...]
    key: dict


def refused(r: Reply) -> NotPosted:
    data = r.json()
    error = data.get("error") or data.get("debug_info") or {}
    error = error if isinstance(error, dict) else {}
    code, why = error.get("code"), f"Meta said: {error.get('error_user_msg') or error.get('message') or r.status}"
    if code == 190:
        return NotPosted("Sign in to Facebook again.", sign_in=True)
    if code == 368:
        return NotPosted(why, warning=True)
    return NotPosted(why, retry=r.status >= 500 or code in BUSY or bool(error.get("is_transient") or error.get("retriable")))


class Meta:
    def __init__(self, keys, graph: str = "https://graph.facebook.com",
                 dialog: str = "https://www.facebook.com/v27.0/dialog/oauth", wait: float = 5):
        self.keys, self.graph, self.dialog, self.wait = keys, f"{graph}/{VERSION}", dialog, wait
        self.instagram, self.facebook = Instagram(self), Facebook(self)

    # ------------------------------------------------------------ signing in
    def _app(self) -> dict:
        app = self.keys.get("meta-app")
        if not app:
            raise NotPosted("Add your Meta app details first.", sign_in=True)
        return app

    def sign_in_url(self, back_to: str, state: str) -> str:
        app = self._app()
        ask = {"config_id": app["config"]} if app.get("config") else {"scope": ",".join(SCOPES)}
        return f"{self.dialog}?" + urlencode({"client_id": app["id"], "redirect_uri": back_to, "state": state,
                                              "response_type": "code", **ask})

    def _exchange(self, **fields: str) -> str:
        app = self._app()
        r = self.ask("GET", "/oauth/access_token?" + urlencode(
            {"client_id": app["id"], "client_secret": app["secret"], **fields}))
        return r.json()["access_token"]

    def finish(self, code: str, back_to: str) -> list[Found]:
        short = self._exchange(redirect_uri=back_to, code=code)
        long = self._exchange(grant_type="fb_exchange_token", fb_exchange_token=short)
        r = self.ask("GET", "/me/accounts?" + urlencode(
            {"fields": "id,name,username,access_token,tasks,instagram_business_account{id,username}", "limit": 100}), long)
        found = []
        for page in r.json().get("data") or []:
            if not page.get("access_token") or "CREATE_CONTENT" not in page.get("tasks", ()):
                continue
            key = {"token": page["access_token"]}
            found.append(Found("facebook", page["id"], tuple(n for n in (page.get("username"), page.get("name")) if n), key))
            linked = page.get("instagram_business_account")
            if linked:
                found.append(Found("instagram", linked["id"], (linked.get("username", ""),), key))
        return found

    # ------------------------------------------------------------ shared by both
    def token(self, platform: str, account_id: str) -> str:
        key = self.keys.get(f"{platform}:{account_id}")
        if not key:
            raise NotPosted("Sign in to Facebook again.", sign_in=True)
        return key["token"]

    def ask(self, method: str, path: str, token: str | None = None, **fields: str) -> Reply:
        """A step that can't make anything public, so failing here always means it was not posted."""
        auth = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            r = post_form(self.graph + path, fields, auth) if method == "POST" else call("GET", self.graph + path, auth)
        except Unreachable:
            raise NotPosted(OFFLINE, retry=True) from None
        if r.status != 200:
            raise refused(r)
        return r

    def upload(self, place: str, token: str, path: Path) -> None:
        try:
            r = call("POST", place, {"Authorization": f"OAuth {token}", "offset": "0", "Content-Type": "application/octet-stream",
                                     "file_size": str(path.stat().st_size)}, path, timeout=600)
        except Unreachable:
            raise NotPosted("The upload to Meta was cut off.", retry=True) from None
        if r.status != 200 or not r.json().get("success"):
            raise refused(r)

    def publish(self, path: str, token: str, **fields: str) -> Reply | None:
        """The step that makes it public. None means no clear answer came back."""
        try:
            r = post_form(self.graph + path, fields, {"Authorization": f"Bearer {token}"})
        except Unreachable:
            return None
        if r.status >= 500:
            return None
        if r.status != 200:
            raise refused(r)
        return r

    def look(self, path: str, token: str) -> dict:
        try:
            return self.ask("GET", path, token).json()
        except NotPosted:
            return {}


def only_public(visibility: str) -> None:
    if visibility != "public":
        raise NotPosted("Reels sent this way are always public.")


class Instagram:
    def __init__(self, meta: Meta):
        self.meta = meta

    def send(self, account_id: str, path: Path, title: str, caption: str, visibility: str) -> tuple[str, str]:
        only_public(visibility)
        m, token = self.meta, self.meta.token("instagram", account_id)
        box = m.ask("POST", f"/{account_id}/media", token, media_type="REELS", upload_type="resumable",
                    caption=caption or title).json()
        m.upload(box["uri"], token, path)
        for _ in range(120):
            state = m.look(f"/{box['id']}?fields=status_code,status", token)
            if state.get("status_code") == "FINISHED":
                break
            if state.get("status_code") in ("ERROR", "EXPIRED"):
                raise NotPosted(f"Instagram could not use this video. {state.get('status', '')}".strip())
            time.sleep(m.wait)
        else:
            raise NotPosted("Instagram took too long to prepare the video.", retry=True)
        r = m.publish(f"/{account_id}/media_publish", token, creation_id=box["id"])
        if r is None:
            for _ in range(6):
                time.sleep(m.wait)
                if m.look(f"/{box['id']}?fields=status_code", token).get("status_code") == "PUBLISHED":
                    return box["id"], ""
            raise Unsure("Instagram did not confirm this post. Check the account.")
        media = r.json().get("id", "")
        return media, m.look(f"/{media}?fields=permalink", token).get("permalink", "") if media else ""


class Facebook:
    def __init__(self, meta: Meta):
        self.meta = meta

    def send(self, account_id: str, path: Path, title: str, caption: str, visibility: str) -> tuple[str, str]:
        only_public(visibility)
        m, token = self.meta, self.meta.token("facebook", account_id)
        started = m.ask("POST", f"/{account_id}/video_reels", token, upload_phase="start").json()
        video = started["video_id"]
        m.upload(started["upload_url"], token, path)
        sure = m.publish(f"/{account_id}/video_reels", token, upload_phase="finish", video_id=video,
                         video_state="PUBLISHED", description=caption or title) is not None
        for _ in range(60 if sure else 6):
            info = m.look(f"/{video}?fields=status,permalink_url", token)
            status = info.get("status") or {}
            for phase in ("processing_phase", "publishing_phase"):
                part = status.get(phase) or {}
                if part.get("status") == "error":
                    raise NotPosted(f"Facebook could not use this video. {(part.get('error') or {}).get('message', '')}".strip())
            if (status.get("publishing_phase") or {}).get("status") in ("complete", "completed"):
                link = info.get("permalink_url") or f"/reel/{video}"
                return video, link if link.startswith("https://") else f"https://www.facebook.com{link}"
            time.sleep(m.wait)
        if sure:
            return video, f"https://www.facebook.com/reel/{video}"
        raise Unsure("Facebook did not confirm this post. Check the Page.")
