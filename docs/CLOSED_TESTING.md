# Join the Android closed tests

Join each app separately with the Google account you use in the Play Store.
Your email must already be on the approved tester list. These are the closed-test
links to share:

- [Meshchat neXt](https://play.google.com/apps/testing/com.haadkoe.meshchatnext)
- [neXt Family](https://play.google.com/apps/testing/org.meshchat.family)

## Join and install

1. Open the appropriate link in a browser and check the Google account shown at
   the top. It must match the account on the tester list and in your Play Store.
2. Choose **Become a tester** if offered. If the page says **You are a tester**,
   you have already joined that program.
3. Follow **download it on Google Play** and choose **Install** or **Update**.
   Repeat for the other app if you are testing both.
4. Keep the closed-test enrollment active and use the app normally. Report what
   happened, the app version, phone model and Android version when you find a
   problem. Send private logs or account details directly to
   **hk1200.dev@gmail.com**, rather than posting them in a public issue.

Do not uninstall an existing app or clear its data just to enroll. The signed
Play builds support updating compatible existing installations in place. If you
already have the latest build, Play may not offer an Update button. Keep your
settings; do not force an update by deleting the app.

## If you previously joined an internal test

Internal testing and closed testing are different programs. Google says an
internal tester must leave the internal test before joining the closed test.
An earlier invitation containing `/apps/internaltest/` is an internal-test link;
the two links above use `/apps/testing/` for the closed tests.

Open the earlier internal invitation. If it confirms you are enrolled in that
internal test, leave that program, then return to the appropriate closed-test
link above and join it. If it offers **Accept invite**, do not accept that
internal invitation when your goal is to join the closed test.

Do not leave and rejoin an existing closed test to troubleshoot an update.
Each app needs at least 12 testers enrolled continuously for 14 days before a
new personal developer account can apply for production access. Adding an email
to the developer's list does not enroll its owner; each tester must opt in.

If the link says the app is unavailable, check the signed-in Google account and
whether you are still enrolled in the earlier internal test. Ask
**hk1200.dev@gmail.com** to check your approved email if the problem remains.

Google documents the [testing programs](https://support.google.com/googleplay/android-developer/answer/9845334?hl=en)
and [production testing requirements](https://support.google.com/googleplay/android-developer/answer/14151465).


## Current production-access review

On December 8, 2026, Google asked both apps to continue closed testing for
**14 more days from the review date**. Both dashboards still mark the minimum
12 opted-in testers task complete. The existing closed tests remain available;
production access is not yet granted. Keep your current enrollment rather than
leaving and rejoining. The Apply button in Play Console determines when another
application is available; a calendar estimate alone does not grant access.

## What to try and report

Use the app normally and choose the checks relevant to your setup. You do not
need a radio to test Reticulum messaging over the configured TCP peers.

| Check | What to try | What to report |
| --- | --- | --- |
| Setup and contacts | Review permissions; add a consenting test partner by QR. In Family, have the guardian approve the contact. | Any unclear instructions, missing controls or failed QR scan |
| Private messages | Exchange messages both ways, then repeat with the receiving screen locked. Tap the notification. | Whether the alert appeared and opened the correct readable conversation |
| Calls | With a consenting partner, try each calling service you use, answer from a locked screen, then end from either device. | Ring/answer behavior, speech in each direction, speaker volume and whether both ends disconnected |
| Files and photos | Send a small non-private sample, open/save it, and try the app's displayed size limits. | Whether the transfer completed, errors were understandable and the picker worked |
| Location, if desired | Share only with a trusted approved recipient for 15 minutes; check the map, expiry and Stop sharing. | Whether updates appeared and sharing stopped as requested |
| Network recovery | Switch between Wi-Fi and mobile data, or briefly go offline and return. | Whether connections and queued messages recovered without resetting setup |
| Radios, if available | Reconnect your own configured companion after a short power cycle. Keep its existing pairing and radio profile. | Reconnect time and whether private messages still arrived |
| Updates | Install the next offered Play update over the existing app. | Whether contacts, identity, messages, settings and radio profiles remained intact |

Send feedback through **Google Play's private testing feedback** or email
**hk1200.dev@gmail.com**. Include the app and version, device model, Android
version, approximate time, connection/service, expected result and actual
result. Successful checks are useful too. For a failure, give the shortest
steps that reproduce it. Do not include passwords, private identity files,
children's real names, precise location or unredacted private conversations in
a public issue.

For the production-access application, maintain a dated record of genuine
tester feedback, reproducible issues, fixes and retests. Automated checks and
an email being on the tester list do not establish that a person used the app.
Google's [testing guidance](https://support.google.com/googleplay/android-developer/answer/14151465)
explains tester engagement, feedback and continued testing. The dashboard does
not state a more specific rejection reason; do not infer that a particular
person or feature caused it.
