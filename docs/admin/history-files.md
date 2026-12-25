# Admin: History files

Download chosen days of recorded history as a file to keep somewhere else, see how much disk space
is left, and load such a file back in. Nothing on this card deletes history.

> **Tested on hardware: pending.** This has been tried only in automated tests with the simulated
> sensors. It has not been checked on a real show PC or a Raspberry Pi, and a real day (hundreds of
> megabytes) has not been timed. Try it on a spare machine before you rely on it.

## Open it

Admin, **Show day** tab, **History files**.

## Free disk space

The top of the card shows the free space on the disk that holds the history, how big the history is,
and a bar for how full the disk is. It also says how many more days fit **at the pace so far**. That
figure is a guess from the average size of the days recorded, not a promise. When free space is under
500 MB, the card says so, the same level at which Stagewatch raises its "disk nearly full" notice.

## Download days

1. Tick the days you want. **Tick all**, **Tick the last 7** and **Tick none** help with a long list.
2. Press **Download chosen days**.

You get one `.sqlite3` file named for the days, for example `stagewatch-history-2026-12-01-to-2026-12-03.sqlite3`.
It holds those days' readings, markers, alarm log, running order and imported device log lines.
It does **not** hold settings, the PIN, keys, contacts or documents. For those, see
[Updating and backups](../updating-and-backups.md#make-your-own-backup-recommended-before-a-tour).

**Good to know:**

- At most 62 days at a time. The sizes shown are estimates.
- The file is made on the Stagewatch computer first, so it needs free space about the size shown, plus
  200 MB. If there is not enough, you are told and nothing is made. The working file is removed once the
  download has been sent.
- The day being recorded can be downloaded; it holds what was saved up to that moment.
- The file is not encrypted. It holds your show and device names, so keep it private.
- Only one download or load runs at a time.

## Load days from a file

Open **Load days from a file**, choose a file made by this card, and wait for it to be sent. Stagewatch
checks it and tells you how many shows and readings it holds and how many are new here. Press **Load**
to add them, or **Cancel**.

- Days already here (same show name and start time) are skipped. Loading the same file twice changes
  nothing. Nothing is overwritten or deleted.
- Loaded days are added as past days. They never become the day being recorded.
- A big file can take several minutes. Stagewatch keeps recording meanwhile: a load writes a few thousand
  readings at a time with a pause between, so new readings are saved as usual. If a load stops part way, the half-loaded day is removed.
  Not yet timed on a real full-day file or on a Raspberry Pi.
- The file is untrusted. It must have been made by this card, from the same or an older version of
  Stagewatch. Files with anything unexpected inside (triggers, views, impossible readings) are refused.
  Only readings, markers, alarms, the running order and device log lines are taken. Settings, PINs,
  OSC actions and add-ons are never read from a file, and running-order actions are dropped.
- Sound level limits are not carried, so a loaded day's report has no limit line unless the same limits
  are already set here.
- If the disk has less free space than the file plus 200 MB, loading is refused.

Files waiting in the `transfer` folder of the data folder (an interrupted download or upload) are removed
after an hour.

## Not done yet

Stagewatch still never deletes old history by itself. How long to keep it has not been decided.
