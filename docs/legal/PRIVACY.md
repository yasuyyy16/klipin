# Klipin Privacy Policy

Last updated: 12 December 2026

Klipin (registered on TikTok for Developers as "Klipinboii") is a desktop tool that runs on its user's own Windows computer. It cuts videos into short clips and uploads them to the user's own social media accounts. The developer runs no server for Klipin and receives no data from it. Klipin has no analytics and no advertising.

## What Klipin stores on your computer

- The videos you import, their chat replays and transcripts, the clips you make, captions, and upload history.
- For each account you connect: the account ID, the display name, the permissions you granted, and the connection status.
- Access tokens, in Windows Credential Manager. They are not written to Klipin's database or logs.

## What Klipin sends, and to whom

- **The platform you upload to** (YouTube, TikTok, Instagram, or Facebook) receives the clip and its posting details (caption, hashtags, visibility), only when you start an upload. TikTok receives the clip only, because you add the caption and visibility in the TikTok app.
- **The speech-to-text service you configure** (Deepgram or AssemblyAI) receives audio from the videos you import.
- **The language model service you configure** receives transcript text and related video details, to suggest highlights and draft captions.

These services handle that data under their own privacy policies. YouTube uploads use YouTube API Services, covered by the [Google Privacy Policy](https://policies.google.com/privacy). Klipin does not sell data or share it with anyone else.

## TikTok data

Klipin asks for two TikTok permissions:

- `user.info.basic`, to show which account is connected.
- `video.upload`, to send the clips you choose to your TikTok inbox as drafts. You review each draft and post it yourself in the TikTok app.

TikTok account data is used only for these purposes and is not sent to the speech-to-text or language model services.

## Deleting your data

- **Disconnect an account** in Settings, under Akun Unggah. This deletes its tokens from your computer. If the account has upload history, its ID and name stay in that history on your computer.
- **Remove access on the platform** at any time in your account's security settings, such as "Manage app permissions" in TikTok.
- **Delete everything** by deleting the Klipin data folder.

## Contact

Open an issue at https://github.com/yasuyyy16/klipin/issues. Issues are public, so do not include private information.
