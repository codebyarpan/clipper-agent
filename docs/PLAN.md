# Clipper agent: plan

Status: direction agreed on 27 December 2026. Stages 1 and 2 are built. Stage 3, posting, is built and a private test video has been posted to YouTube. It still needs a test on Instagram and on Facebook. Stage 4, find and pick, is built for Twitch and has run on one real stream from start to finish. Stage 5, edit, is built and has made 2 clips from full-quality Twitch video, after 11 trial clips from video already on the Mac. Stage 6, stats and learning, is built and has read one real YouTube video. It has not yet seen a public post.

## What it is for

One person supervises a set of clip accounts in a few minutes a day. The agent finds the moments, edits them, posts them and reports back. The person joins campaigns, approves clips and watches one page.

**It has failed if** it needs daily manual work, if it gets accounts terminated, or if it posts a lot of clips that nobody watches.

## A normal day

1. Overnight, the agent notices that a followed streamer has finished a stream.
2. It finds the moments where chat exploded, picks the best ones, frames them, adds captions and a short narration.
3. In the morning about 10 clips are waiting on the page. You watch each one and press Approve or Reject.
4. Approved clips go out at each audience's evening time.
5. The page shows views, problems, and which links to submit to which campaign.

## Decisions

Rows marked **agreed** were chosen by the owner. The rest are proposals and can still change.

| # | Question | Answer | What changes otherwise |
|---|---|---|---|
| 1 | What makes the 10 accounts different? | **Agreed for now, may change.** One streamer per account set: the same streamer on Instagram, YouTube and Facebook | Themed accounts (rage, funny, one game) need fewer streams, but fit single-streamer campaigns less neatly. The code gives each account set a list of sources, so switching needs no rebuild |
| 2 | Which platforms? | Instagram, YouTube, Facebook. No TikTok, because it is blocked in India | X could be added later as a fourth |
| 3 | How fast to 10? | **Agreed.** Built for 10 from the start, switched on as 3, then 6, then 10 | All at once means about 30 new accounts posting together, which looks more like spam |
| 4 | Who approves? | **Agreed.** You approve everything for two weeks. After that an account with few rejections can post by itself | Approving always is safer. Never approving is not recommended |
| 5 | Narration? | A computer voice running on the Mac, one or two short lines that add context or a take | Your own voice is stronger, but takes your time every day |
| 6 | How often? | One clip a day per account to start | More posts need more streams and more approvals |
| 7 | Where does it run? | On your Mac | A rented server runs around the clock but costs money each month |
| 8 | Is this repo public? | Yes for now. It should become private before the existing clipper code is added | See "Licence" below |

## Questioning the idea

| Weak point | What we know | What the plan does |
|---|---|---|
| Finished clips never went up | An earlier attempt made 28 clips and mostly never posted them. The manual work stopped it, so reach is still untested | Queue, approval and posting are built first. Finding and editing new clips comes after |
| Clip accounts are losing reach | Instagram [stopped recommending accounts that mostly repost](https://techcrunch.com/2026/04/30/instagram-restricts-reach-of-content-aggregators-in-new-crackdown/). YouTube Shorts [reportedly did the same](https://www.dexerto.com/youtube/youtube-cracks-down-on-clipping-channels-in-shorts-update-prioritizing-original-content-3415700/) | Every clip gets narration that adds something. Nobody can promise this is enough, so it is measured before scaling |
| One ban can take everything | A YouTube termination [covers all of the owner's channels](https://support.google.com/youtube/answer/2802168), and the spam policy [names coordinated networks of channels](https://support.google.com/youtube/answer/2801973) | A clip is never posted twice on the same platform. Any warning on one account pauses all of that platform's accounts |
| Copyright strikes | Clipping a streamer without permission risks strikes on every linked channel | An account can only be switched on with a campaign or written clip permission recorded against it |
| 10 streamers is a lot of video | Past jobs took about 1 to 1.5 hours to download and transcribe a 4.5 to 7 hour stream. Ten a day could fill 10 to 15 hours | Read chat first, then transcribe only around the peaks. In stage 4 a 4.5 hour stream needed about 47 minutes of listening. A 6.7 hour stream took 22 minutes from start to finish: 7 to read chat, 14 to listen, 1 for the rest. Ten like that would take under 4 hours |
| Framing was manual | All 28 earlier clips had the face and gameplay areas set by hand | The agent looks at a few frames and sets the areas itself. Unsure ones are flagged for you |
| The Mac may be asleep | Posting slots include 1:30am and 6:30am India time | Upload ahead where the platform can hold a scheduled post. A missed slot moves to the next free one and never bunches up |
| Disk space | Earlier jobs used 240 to 660 MB each | Downloaded video is deleted a week after its clips are posted |
| Campaigns can't be automated end to end | Whop [bans bots and scrapers on its data](https://docs.whop.com/trust-and-safety/trust-safety-overview/community-guidelines.md) | You join campaigns and submit links. The agent prepares the exact list to paste |

## Ways to build it

1. **Extend the existing clipper on the Mac (picked).** Download, transcription, captions and rendering already work. No monthly cost, and files stay local. The Mac has to be awake.
2. **Rent a server.** Always on, but it costs money, is slower without a Mac's graphics chip, and streaming sites block servers more often.
3. **Pay for a clipping tool plus a scheduler.** Quickest start, but per-account pricing hurts at 30 accounts, and it can't use chat spikes or our own checks.

## How it works

| Step | What happens | Exists today? |
|---|---|---|
| Watch | Checks each followed channel for finished streams. Twitch only so far | Yes |
| Find | Scores chat for sudden laughing or rage, and marks the peaks | Yes |
| Transcribe | Turns speech into timed words on the Mac | Yes |
| Pick | Claude reads the peaks and chooses clips against the rubric. Each campaign's own rules are checked later, when the clip is edited | Yes |
| Frame | Claude looks at six frames and chooses the panels and faces for the vertical layout | Yes |
| Narrate | Claude writes one or two lines and a local voice speaks them | Yes |
| Render | Captions, title, sound, final video | Yes |
| Check | Automatic checks, listed below | Yes |
| Approve | You decide on the page | Yes |
| Post | Official platform connections only | YouTube tested. Instagram and Facebook not yet |
| Learn | Collects views daily. Good and bad clips, and your reasons for rejecting, guide later picks | Yes |

Everything is kept in one small database on the Mac. If a step fails it is retried three times, then shown on the page with the reason. One bad stream never stops the others.

### Checks before a clip reaches you

- Already used, or overlapping another clip by more than half.
- Slurs, or sexual or hateful content in the speech, captions or narration.
- A sponsor's name in the title or caption.
- The campaign's own rules: required tag, length, banned topics, whether added voice is allowed.
- Technical: 3 to 90 seconds long, vertical, sound present, no black or frozen picture.

## Accounts

**You do, once per account:** create it, switch Instagram to a professional account, and press Allow on the platform's own sign-in page.

**The agent does:** suggests names, bios and picture ideas, posts, spaces out the schedule, collects stats, and warns when a sign-in expires, reach collapses or a platform sends a warning.

**Platform limits**

| Platform | Limit | Source |
|---|---|---|
| Instagram | 100 posts per account in 24 hours. Your own accounts need no app review | [Publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/), [access](https://developers.facebook.com/docs/instagram-platform/overview/) |
| Facebook Page | 30 Reels per Page in 24 hours, 3 to 90 seconds | [Reels](https://developers.facebook.com/docs/video-api/guides/reels-publishing) |
| YouTube | 100 uploads a day across all channels. Uploads from unapproved apps can be public since 2 November 2026 | [Quota](https://developers.google.com/youtube/v3/determine_quota_cost), [change](https://developers.google.com/youtube/v3/revision_history) |

At one clip a day per account this uses 10 uploads per platform, far below every limit.

### Rules built into the code

- It never creates accounts, and never sees or stores a password.
- Access keys live in the Mac's Keychain, never in this repo or in logs.
- No proxies, hidden identities, fake views, or automatic likes, follows, comments or messages.
- It posts only through official connections, never by driving a browser.
- One button pauses everything.

### When an account may post by itself

All of these: 14 days old, at least 20 clips reviewed, 9 in 10 approved, and no warnings. Clips the checks are unsure about still come to you. Two rejections in a row, or any warning, return the account to manual approval.

## The page

```
 Clipper                       3 of 10 sets on     [ Pause everything ]
 ----------------------------------------------------------------------
 To approve (4)
   [video]  Streamer A   "He forgot the mic was on"   0:34
            Narration: "Watch his face when chat tells him."
            Campaign rules: all met
            [ Approve ]  [ Edit text ]  [ Reject: why? ]

 Needs you (2)
   Instagram, streamer B: sign in again          [ Open ]
   3 links ready to submit to campaign X         [ Copy links ]

 Accounts           Next post     7-day views    Status
   Streamer A  IG   6:30am        12,400         Healthy
               YT   6:30am        3,100          Healthy
               FB   1:30pm        240            Low reach
```

It opens on the Mac only. A phone version can follow once this works.

## Build order

Each stage ends with something you can see. Tests are written first for each part.

| Stage | What gets built | Done when |
|---|---|---|
| 1. Queue and schedule | Accounts, clip queue, posting times, the never-twice rule, the pause button | The 28 finished clips are scheduled with no duplicates or clashes, and so is a made-up week for 10 streamers |
| 2. Page | Approve, reject, account status | You can clear a day's clips in about 10 minutes |
| 3. Posting | One platform at a time: YouTube, then Instagram and Facebook | A test clip is posted to one of your accounts on each platform, with your OK each time |
| 4. Find and pick | Watching, chat peaks, picking | One real stream goes in, and ranked clips come out with no manual step. Time per stream is measured |
| 5. Edit | Framing, narration, checks | 10 finished clips that you would post as they are, or notes on why not |
| 6. Stats and learning | Daily views, warnings, link list for campaigns | The page matches what the apps show |
| 7. First 3 streamers | Two weeks of real use | The go or stop decision below |

You can create accounts while stages 1 and 2 are being built. Only the first three sets are needed.

Before an old clip is posted for real, check that its campaign is still open and that it passes the checks above.

### Notes from the stage 5 trial

11 clips from two streams, 1 to 2.5 minutes each with three being made at once. No clip failed in the final version.

- **Good:** calls and reactions with separate webcam boxes. Two panels fill the whole screen, and the narration is clear and never covers the moment.
- **Weaker:** one camera filming a room. The picture fills only a third of the screen, because the people are spread across it.
- **Fixed after the trial:** a layout that changes in the middle of a moment. Clipper now times each change, and Claude frames each part separately. One real clip has four layouts and stays correct.
- **Watch for:** Claude can misread who is being talked about. Read the title and narration before you approve.
- **Slurs:** covered in the captions, but still heard. These clips carry a warning.

### Notes from stage 6

- **YouTube:** one request covers 50 videos. It tells us about removals, country blocks and age limits. Strikes can only be read with a [special partner permission](https://developers.google.com/youtube/v3/docs/channels), so you report those yourself on the page.
- **Views:** YouTube [counts a view from the first frame](https://developers.google.com/youtube/v3/revision_history), so its views are easy to get and say little about who stayed. Compare clips with each other, not with older advice about views.
- **Instagram:** numbers can be [up to 48 hours late](https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/insights).
- **Fair comparison:** clips are compared by their views at 3 days old, against what is usual for that account.
- **Not built yet:** letting an account post by itself under the rules above. Nothing can qualify before 14 days and 20 reviewed clips.

## Go or stop

After two weeks with 3 streamers, using the middle clip rather than the best one:

- **1,000 views or more, no warnings:** go to 6 streamers. Check again two weeks later before going to 10.
- **300 to 1,000 views:** stay at 3, change the narration or the streamer, and test two more weeks.
- **Under 300 views, or any spam warning:** stop adding accounts and rethink.

## Licence

The existing clipper is based on [SupoClip](https://github.com/FujiwaraChoki/supoclip). Its licence lets one person use it to earn from their own channels and from authorised clipping campaigns. It does not allow using it for clients, for a company, or as a paid service. When that code is added here, its licence file and credit must come with it, and the page must show the credit.

## Still to confirm

- Whether Facebook gives Reel numbers with `read_insights` alone. Its docs also list `pages_manage_engagement`, which would allow comments, so Clipper doesn't ask for it.
- Which platforms can hold a scheduled post, so the Mac can sleep.
- How many accounts Instagram allows per person or phone. Its help page could not be read.
- Whether the campaign site pays to an Indian bank. Third-party guides say yes after an ID check, but no official page confirms it.
- Whether each campaign allows added narration.

## Not in the first version

Replying to comments, TikTok, original AI-video pages, client posts, a phone app, and anything that joins campaigns or submits links by itself.
