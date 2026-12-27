# Connect your accounts

You do this once. Clipper never sees a password: you sign in on Google's and Facebook's own pages, and the access keys they give back are kept in this Mac's Keychain.

Use [the page](http://localhost:8420) for every step marked **Clipper**. Never paste an app secret into a chat, a file or GitHub.

## Before you start

1. **Clipper:** record the campaign or permission for the streamer, and add the account names exactly as they appear on each platform. YouTube needs the channel's @name.
2. **Clipper:** press **Switch on** for that set, and approve at least one clip.

## YouTube

1. Sign in to [Google Cloud](https://console.cloud.google.com/) with the Google account that owns the channels, and create one project.
2. Turn on **YouTube Data API v3** for it.
3. Set up the sign-in screen and choose the user type **Personal**. Only your own Google account can then sign in, and access doesn't run out after seven days. The choice can't be changed later. If your channels belong to different Google accounts, choose **External** and publish the app instead. Left on "Testing", you would have to sign in again every week.
4. Create an OAuth client of type **Desktop app**.
5. **Clipper:** open **Google app details** and paste the client ID and secret.
6. **Clipper:** press **Sign in** next to the YouTube account and choose the right channel. Clipper refuses a channel whose @name doesn't match.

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
