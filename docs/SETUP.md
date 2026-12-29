# Connect your accounts

You do this once. Clipper never sees a password: you sign in on Google's and Facebook's own pages, and the access keys they give back are kept in this Mac's Keychain.

Use [the page](http://localhost:8420) for every step marked **Clipper**. Never paste an app secret into a chat, a file or GitHub.

## Before you start

1. **Clipper:** record the campaign or permission for the streamer, and add the account names exactly as they appear on each platform. YouTube needs the channel's @name.
2. **Clipper:** press **Switch on** for that set, and approve at least one clip.

## YouTube

1. Open [Google's quick setup for personal apps](https://console.cloud.google.com/auth/overview/personal), signed in as the Google account that owns the channels. Choose the type **Desktop app**, agree to the terms if you accept them, and continue. Google shows a client ID and a secret.
2. Turn on the [YouTube Data API](https://console.cloud.google.com/apis/library/youtube.googleapis.com) for the same project.
3. **Clipper:** open **Google app details**, paste the client ID and secret, and press **Save**.
4. **Clipper:** press **Sign in** next to the YouTube account and choose the right channel. Clipper refuses a channel whose @name doesn't match.

A personal app works only for the Google account that made it, and its access doesn't run out after seven days. The type can't be changed later. If your channels belong to different Google accounts, make an **External** app instead and publish it. Left on "Testing", you would have to sign in again every week.

Use the same project for all your channels. Google allows one project per app.

## Instagram and Facebook

1. Create a [Facebook Page](https://www.facebook.com/pages/create) if you have none. Clipper posts to Instagram through a linked Page.
2. In Instagram's settings, switch to a creator or business account and connect it to that Page. You need full control of the Page.
3. At [Meta for Developers](https://developers.facebook.com/apps), press **Create App**. Choose the use case **Other**, then the type **Business**.
4. Add **Facebook Login for Business** to the app. In its settings, add `http://localhost:8420/signed-in/meta` under Valid OAuth redirect URIs.
5. Still there, create a configuration with a **User access token** and these permissions: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights`, `read_insights`. The last two only read view counts. Copy its configuration ID.
6. **Clipper:** open **Meta app details**, paste the app ID, the secret and the configuration ID, and press **Save**.
7. **Clipper:** add the Instagram @name and the Facebook Page's name to the set, press **Sign in** next to either, and allow that Page. One sign-in connects both.

Meta's docs say an app used only by its owner, on accounts the owner manages, needs neither App Review nor Business Verification.

**Expect every post to be public, tests included.** Meta's docs say Business apps have no Development mode.

Not tried with a real app yet: whether Meta accepts a localhost return address.

## Test, then start

1. **Clipper:** press **Post a test clip…** next to an account. You see the video, the text and the account before anything is sent, and nothing goes out until you press **Yes**.
2. Open the post and check it.
3. Only then press **Start scheduled posting** for that account. It stays off until you do.

YouTube tests can be private. Instagram and Facebook have no private option.

Clips go out only while Clipper is running and the Mac is awake. A missed time moves to the next free one.
