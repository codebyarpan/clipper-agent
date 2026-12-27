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

1. Make each Instagram account a professional one (creator or business) and link it to its Facebook Page. You need full control of the Page.
2. Create one app at [Meta for Developers](https://developers.facebook.com/apps). Add the use case for managing a Page and the one for Instagram content.
3. Add these permissions: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`.
4. If your app uses **Facebook Login for Business**, create a configuration there with the token type **User access token** and the same permissions, and note its configuration ID.
5. **Clipper:** open **Meta app details** and paste the app ID, the secret and the configuration ID if you have one.
6. **Clipper:** press **Sign in** next to an Instagram or Facebook account, and allow every Page you want to use. One sign-in connects them all. Do this while the app is still in **Development** mode.

If Meta refuses the return address, add `http://localhost:8420/signed-in/meta` to the app's valid OAuth redirect addresses. Whether Meta accepts a localhost address has not been tried with a real app yet.

Meta says posts made in Development mode can only be seen by people with a role on the app, and become visible to others once it is switched to **Live**. So the first test can be done in Development mode, but the app has to be Live before real posting.

## Test, then start

1. **Clipper:** press **Post a test clip…** next to an account. You see the video, the text and the account before anything is sent, and nothing goes out until you press **Yes**.
2. Open the post and check it.
3. Only then press **Start scheduled posting** for that account. It stays off until you do.

YouTube tests can be private. Instagram and Facebook have no private option.

Clips go out only while Clipper is running and the Mac is awake. A missed time moves to the next free one.
