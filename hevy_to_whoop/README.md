# Hevy to WHOOP

Pulls your workouts from Hevy and writes each one as text (every exercise, set, rep and weight) for you to
paste into WHOOP's Strength Trainer.

**The last step is a paste, not an automatic import.** WHOOP's public API can only read data. It has no way to
create a workout or an exercise.

## Use it

Needs Python 3.11+ and Hevy Pro (Hevy only gives API keys to Pro accounts). Nothing to install.

1. Create a key at https://developers.hevy.com/api-key and set it: `export HEVY_API_KEY=...`
2. Run `python hevy_to_whoop.py` to see the workouts you haven't copied yet.
3. In WHOOP, tap **+** next to My Day, open **Strength Trainer**, choose **Log Automatically** or
   **Generate with WHOOP AI**, and paste one workout. Check what WHOOP understood before saving.
4. Run `python hevy_to_whoop.py done ID` so it isn't shown again.

On the first run, `done all` skips old workouts. It covers the last 10 unless you add `--last 50`.
Other options: `--unit kg`, `--no-warmups`.

## Exercises WHOOP doesn't have

The end of the output lists exercises you created in Hevy, with their muscle groups. Add those in WHOOP with
**Add Custom Exercise**. WHOOP doesn't publish its exercise list, so a standard Hevy exercise can be missing too.

If WHOOP uses a different name, put it in `state/names.json` and it will be used from then on:

    {"House Press": "Machine Chest Press"}

This repo is public. `state/` is ignored by git; don't commit your API key.
