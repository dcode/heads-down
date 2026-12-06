# The vault is the source of truth; the Bridge publishes one State

The Obsidian vault (TaskNotes and meeting notes) is the only source of truth. The Bridge reads it and publishes a single
State snapshot on `focus/desk/state`; the display renders State and sends Commands on `focus/desk/command`. The State
carries an `ends_at` timestamp so the display counts down locally instead of receiving per-second ticks.

Music is deliberately outside this boundary: the display is a Sendspin player and talks to Home Assistant and Music
Assistant directly. The Bridge owns focus, break and agenda; Music Assistant owns audio. This is why now-playing and the
clock keep working in the `disconnected` Mode.

## Consequences

- The TaskNotes HTTP API exposes neither daily notes nor Time blocks, so the Bridge reads Meeting notes and daily-note
  frontmatter from the vault on disk. It therefore runs on the vault's host and talks to TaskNotes over localhost.
- TaskNotes webhooks cover `pomodoro.started`, `completed` and `interrupted` but not pause or resume. The Bridge sends
  pause and resume itself and polls `/api/pomodoro/status` every few seconds, so a pause made in Obsidian still reaches
  the display. It verifies each webhook's HMAC signature.
- Closing a paused Session after a Meeting uses `POST /api/pomodoro/stop`, which TaskNotes records as `interrupted`.
- A Pomodoro or Break keeps counting down on the display when the Link to the Bridge is lost. When it ends, the display
  publishes a "finished" message (task, start and end times) with QoS 1 on a persistent session, so the broker holds it
  for the Bridge. TaskNotes has no completion endpoint, so on resume the Bridge checks whether TaskNotes already has a
  Session for that interval and, if not, records the time itself. A Pomodoro lost to a host outage is therefore still
  recorded.
- Pause, Resume and starting a Pomodoro are disabled on the display until the Link is `live`, so the display and
  TaskNotes timers can't diverge during an outage.
