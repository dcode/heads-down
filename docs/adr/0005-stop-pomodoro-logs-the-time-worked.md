# Stopping a Pomodoro early logs the time worked

The display can end a Pomodoro before its countdown runs out with a new `stop_pomodoro` Command
(spec #29). It is additive to contract v1, like `skip_break`: it carries no `task_id`, the Bridge
honors it only in the `focus` Mode (running or paused) and ignores it otherwise, and the display
sends it only while the Link is `live`. The Bridge calls TaskNotes' `POST /api/pomodoro/stop`,
which records the Session as `interrupted`, then appends one `heads-down:` time entry to the Task
note for the time actually worked, and publishes `idle`. No Break follows.

The time worked is what TaskNotes' countdown has used: the planned length minus the time left, read
from `/api/pomodoro/status` just before stopping. TaskNotes stops the countdown during a pause, so
this leaves out the time spent paused without the Bridge tracking pauses itself. The entry ends
when the Pomodoro was stopped and is exactly that long. Less than a minute is not logged.

The user stops early because the work is done or interrupted, not because it did not happen.
TaskNotes counts only completed Sessions toward a Task's Pomodoros, and an interrupted Session adds
nothing to its tracked time, so discarding the time would make the Task's totals wrong.

## Considered Options

- **Discard the time** (stop only): simplest, and the Session still shows as interrupted, but the
  work done vanishes from the Task's tracked time.
- **Log from the Pomodoro's start to now**: easy to compute, but counts time spent paused, for
  example a Pomodoro paused through a long Meeting.
- **One entry per stretch of running time**: the most faithful timeline, but needs TaskNotes'
  per-Session active periods, which the Bridge does not read today, and several entries for one
  Pomodoro.
- **Ask for confirmation of the length**: more taps for a number the Bridge already knows.

## Consequences

- `reconcile.py` writes both kinds of `heads-down:` entry. Any entry of ours that overlaps an
  interval covers it, whichever kind it is.
- `stop_pomodoro` in `meeting-soon` is ignored even though a Pomodoro may be carried there: the
  display offers stopping only on the focus Page.
- If TaskNotes cannot be read or will not stop the Pomodoro, nothing is logged and the State is
  republished unchanged, so the user can try again.
