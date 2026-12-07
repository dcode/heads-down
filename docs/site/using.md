# Using the display

The display is always in exactly one **Mode**. The Bridge picks it; you only react.

## Focus

A Pomodoro is running on one task. **Pause** and **Resume** are the only controls.

![Focus: countdown and task, with a Pause button](assets/screenshots/focus.png)

## Break

When a Pomodoro completes, a short break counts down. The **Skip break** button appears only if
you allow it in the config (`allow_skip_break`).

![Break: countdown and a reminder to stand up](assets/screenshots/break.png)

## Meeting soon

Five minutes before a meeting (configurable), the screen breaks in. A running Pomodoro is **not**
paused for you: tap **Pause for meeting**, or **Not now** to dismiss the warning for that meeting.
Cancelled and declined meetings never break in.

![Meeting soon: meeting title, time left and two buttons](assets/screenshots/meeting-soon.png)

## After a meeting

When the meeting ends you are offered a new Pomodoro on the task you were working on.

![After a meeting: an offer to start a new Pomodoro](assets/screenshots/after-meeting.png)

## Idle

Three pages; swipe between them.

=== "Agenda"

    Today's meetings and time blocks.

    ![Agenda of meetings and time blocks](assets/screenshots/idle-agenda.png)

=== "Tasks"

    Tasks due or scheduled today. Tap one to start a Pomodoro.

    ![List of today's tasks](assets/screenshots/idle-tasks.png)

=== "Now playing"

    A Music Assistant player. The page is laid out, but still shows sample data.

    ![Music player with transport and volume controls](assets/screenshots/idle-now-playing.png)

## When the Bridge is away

A badge appears in the top-right corner whenever the display cannot rely on the Bridge.

![Disconnected: a clock with a Bridge offline banner](assets/screenshots/disconnected.png)

- A running countdown is never interrupted.
- Pause, Resume and starting a Pomodoro are disabled until the Bridge is back.
- You will **not** be warned about meetings while the badge shows.
- A Pomodoro that finishes while the Bridge is away is recorded when it returns.
