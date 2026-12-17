"""The idle State's agenda, read from a temporary vault through the Bridge boundary."""

import asyncio
import logging
from datetime import UTC, date, datetime

import pytest
from harness import FakeClock, FakeMqttClient, InMemoryBroker, Message, TempVault

from heads_down.bridge import Bridge, Will
from heads_down.config import Config, MqttConfig, TaskNotesConfig, VaultConfig
from heads_down.contract import STATE_TOPIC, AgendaItem, AgendaKind, parse_state
from heads_down.vault import VaultReader

TODAY = "2026-01-05"
NOON = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)


def make_config(vault: TempVault, **vault_options: object) -> Config:
    return Config(
        mqtt=MqttConfig(
            host="broker.example.invalid",
            port=8883,
            username="bridge",
            password="fake",  # noqa: S106 - fake test value
            ca_file=vault.root / "ca.pem",
            client_id="bridge-under-test",
            keepalive_s=15,
        ),
        tasknotes=TaskNotesConfig(url="http://127.0.0.1:8080", token="fake"),  # noqa: S106
        vault=VaultConfig(path=vault.root, **vault_options),  # ty: ignore[invalid-argument-type]
        heartbeat_s=10,
    )


async def agenda_of(
    vault: TempVault, broker: InMemoryBroker, **vault_options: object
) -> list[AgendaItem]:
    """Run a Bridge over `vault` and return the agenda in its first State."""
    config = make_config(vault, **vault_options)

    def factory(will: Will) -> FakeMqttClient:
        message = Message(will.topic, will.payload.encode(), will.qos, retain=will.retain)
        return broker.client(config.mqtt.client_id, persistent=True, will=message)

    display = broker.client("display", persistent=True)
    await display.connect()
    await display.subscribe(STATE_TOPIC.name, qos=1)
    task = asyncio.create_task(Bridge(config, factory, FakeClock(NOON)).run())
    for _ in range(5):
        await asyncio.sleep(0)
    task.cancel()
    states = [m for m in display.received() if m.topic == STATE_TOPIC.name]
    return list(parse_state(states[0].payload).agenda)


@pytest.fixture
def broker() -> InMemoryBroker:
    return InMemoryBroker()


async def test_lists_todays_meetings_with_local_times(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_meeting("standup", "Standup", f"{TODAY}T10:00", f"{TODAY}T10:15")
    vault.write_meeting("review", "Review", f"{TODAY}T09:30", f"{TODAY}T10:00")
    vault.write_meeting("tomorrow", "Later", "2026-01-06T10:00", "2026-01-06T11:00")

    assert await agenda_of(vault, broker) == [
        AgendaItem(AgendaKind.MEETING, "Review", "09:30", "10:00"),
        AgendaItem(AgendaKind.MEETING, "Standup", "10:00", "10:15"),
    ]


async def test_only_notes_with_the_meeting_tag_are_meetings(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_meeting("real", "Real", f"{TODAY}T10:00", f"{TODAY}T11:00")
    vault.write_meeting("other", "Other", f"{TODAY}T12:00", f"{TODAY}T13:00")
    other = vault.root / "Meetings/other.md"
    other.write_text(other.read_text().replace('"meeting"', '"note"'))

    assert [item.title for item in await agenda_of(vault, broker)] == ["Real"]


async def test_the_meeting_tag_is_configurable(vault: TempVault, broker: InMemoryBroker) -> None:
    vault.write_meeting("call", "Call", f"{TODAY}T10:00", f"{TODAY}T11:00")
    path = vault.root / "Meetings/call.md"
    path.write_text(path.read_text().replace('"meeting"', '"sync"'))

    assert [item.title for item in await agenda_of(vault, broker, meeting_tag="sync")] == ["Call"]


async def test_a_note_without_the_configured_tag_is_not_a_meeting(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_meeting("call", "Call", f"{TODAY}T10:00", f"{TODAY}T11:00")

    assert await agenda_of(vault, broker, meeting_tag="sync") == []


async def test_a_meeting_without_an_end_lasts_the_default(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_meeting("adhoc", "Ad hoc", f"{TODAY}T10:00")

    assert await agenda_of(vault, broker) == [
        AgendaItem(AgendaKind.MEETING, "Ad hoc", "10:00", "10:30")
    ]


async def test_the_default_meeting_length_is_configurable(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_meeting("adhoc", "Ad hoc", f"{TODAY}T10:00")

    agenda = await agenda_of(vault, broker, default_meeting_minutes=45)
    assert agenda == [AgendaItem(AgendaKind.MEETING, "Ad hoc", "10:00", "10:45")]


BLOCKS = [
    {"id": "b1", "title": "Deep work", "startTime": "13:00", "endTime": "15:00", "color": "blue"},
    {"id": "b2", "title": "Admin", "startTime": "08:00", "endTime": "08:30"},
    {"id": "b3", "title": "", "startTime": "16:00", "endTime": "17:00"},
    {"id": "b4", "title": "No end", "startTime": "16:00"},
    {"id": "b5", "title": "Bad time", "startTime": "4pm", "endTime": "5pm"},
]


async def test_time_blocks_join_the_agenda_in_time_order_and_are_not_meetings(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_daily(TODAY, BLOCKS)
    vault.write_meeting("standup", "Standup", f"{TODAY}T10:00", f"{TODAY}T10:15")

    agenda = await agenda_of(vault, broker, daily_note_folder="Daily")

    assert agenda == [
        AgendaItem(AgendaKind.TIME_BLOCK, "Admin", "08:00", "08:30"),
        AgendaItem(AgendaKind.MEETING, "Standup", "10:00", "10:15"),
        AgendaItem(AgendaKind.TIME_BLOCK, "Deep work", "13:00", "15:00"),
    ]
    assert VaultReader(make_config(vault).vault).meetings(date(2026, 1, 5))[0].title == "Standup"
    assert len(VaultReader(make_config(vault).vault).meetings(date(2026, 1, 5))) == 1


async def test_the_daily_note_path_follows_obsidians_daily_notes_setting(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_daily(TODAY, BLOCKS)
    (vault.root / ".obsidian").mkdir()
    (vault.root / ".obsidian/daily-notes.json").write_text(
        '{"folder": "Daily", "format": "YYYY-MM-DD"}', encoding="utf-8"
    )

    assert [item.title for item in await agenda_of(vault, broker)] == ["Admin", "Deep work"]


async def test_the_daily_note_defaults_to_the_vault_root_named_by_date(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_daily(TODAY, BLOCKS)
    (vault.root / "Daily" / f"{TODAY}.md").rename(vault.root / f"{TODAY}.md")

    assert [item.title for item in await agenda_of(vault, broker)] == ["Admin", "Deep work"]


async def test_a_missing_or_unreadable_daily_note_gives_no_time_blocks(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    (vault.root / ".obsidian").mkdir(parents=True)
    (vault.root / ".obsidian/daily-notes.json").write_text("{not json", encoding="utf-8")

    assert await agenda_of(vault, broker) == []


async def test_cancelled_and_declined_meetings_stay_off_the_agenda(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_meeting("a", "Kept", f"{TODAY}T09:00", f"{TODAY}T09:30", response="accepted")
    vault.write_meeting("b", "Cancelled", f"{TODAY}T10:00", f"{TODAY}T10:30", cancelled=True)
    vault.write_meeting("c", "Declined", f"{TODAY}T11:00", f"{TODAY}T11:30", response="Declined")

    assert [item.title for item in await agenda_of(vault, broker)] == ["Kept"]


def test_the_reader_marks_cancelled_and_declined_meetings_so_break_in_skips_them(
    vault: TempVault,
) -> None:
    vault.write_meeting("a", "Kept", f"{TODAY}T09:00", f"{TODAY}T09:30", response="accepted")
    vault.write_meeting("b", "Cancelled", f"{TODAY}T10:00", f"{TODAY}T10:30", cancelled=True)
    vault.write_meeting("c", "Declined", f"{TODAY}T11:00", f"{TODAY}T11:30", response="Declined")
    vault.write_meeting("d", "Plain", f"{TODAY}T12:00", f"{TODAY}T12:30")

    meetings = VaultReader(make_config(vault).vault).meetings(date(2026, 1, 5))

    assert {meeting.title: meeting.skipped for meeting in meetings} == {
        "Kept": False,
        "Cancelled": True,
        "Declined": True,
        "Plain": False,
    }


async def test_unusual_notes_are_tolerated(vault: TempVault, broker: InMemoryBroker) -> None:
    meetings = vault.root / "Meetings"
    meetings.mkdir(parents=True)
    (meetings / "plain.md").write_text("no frontmatter here", encoding="utf-8")
    (meetings / "scalar.md").write_text("---\njust text\n---\n", encoding="utf-8")
    (meetings / "broken.md").write_text("---\nkey: [unclosed\n---\n", encoding="utf-8")
    (meetings / "binary.md").write_bytes(b"---\n\xff\xfe\n---\n")
    (meetings / "notags.md").write_text(
        f"---\ntitle: No tags\nstart: {TODAY}T08:00\ntags: 3\n---\n", encoding="utf-8"
    )
    (meetings / "number.md").write_text(
        "---\ntitle: Number\nstart: 5\ntags: [meeting]\n---\n", encoding="utf-8"
    )
    # Unquoted timestamps and comma-separated, hash-prefixed tags are valid Obsidian frontmatter.
    (meetings / "unquoted.md").write_text(
        f"---\ntitle: Unquoted\nstart: {TODAY}T09:00:00\nend: {TODAY}T09:20\n"
        "tags: '#meeting, work'\n---\n",
        encoding="utf-8",
    )
    (meetings / "badend.md").write_text(
        f"---\ntitle: Bad end\nstart: {TODAY}T11:00\nend: soon\ntags: [meeting]\n---\n",
        encoding="utf-8",
    )
    vault.write_daily(TODAY, [*BLOCKS, "not a block"])  # ty: ignore[invalid-argument-type]

    agenda = await agenda_of(vault, broker, daily_note_folder="Daily")

    assert [(item.title, item.start, item.end) for item in agenda] == [
        ("Admin", "08:00", "08:30"),
        ("Unquoted", "09:00", "09:20"),
        ("Bad end", "11:00", "11:30"),
        ("Deep work", "13:00", "15:00"),
    ]


async def test_a_daily_notes_setting_that_is_not_an_object_is_ignored(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    (vault.root / ".obsidian").mkdir(parents=True)
    (vault.root / ".obsidian/daily-notes.json").write_text("[1]", encoding="utf-8")

    assert await agenda_of(vault, broker) == []


async def test_a_daily_note_without_time_blocks_has_none(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_daily(TODAY)

    assert await agenda_of(vault, broker, daily_note_folder="Daily") == []


PERIODIC_DAILY = (
    '{"daily": {"enabled": true, "folder": "Journal/", "format": "YYYY/MMM/YYYY-MM-DD"}}'
)


async def test_the_daily_note_follows_periodic_notes_when_it_handles_daily_notes(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_daily(TODAY, BLOCKS, relative="Journal/2026/Jan/2026-01-05.md")
    vault.write_json(".obsidian/daily-notes.json", '{"folder": "Elsewhere"}')
    vault.write_json(".obsidian/community-plugins.json", '["calendar", "periodic-notes"]')
    vault.write_json(".obsidian/plugins/periodic-notes/data.json", PERIODIC_DAILY)

    assert [item.title for item in await agenda_of(vault, broker)] == ["Admin", "Deep work"]


@pytest.mark.parametrize(
    ("plugins", "data"),
    [
        ('["calendar"]', PERIODIC_DAILY),  # installed but not enabled
        ("{}", PERIODIC_DAILY),  # an unexpected plugin list
        ('["periodic-notes"]', '{"daily": {"enabled": false, "folder": "Journal"}}'),
        ('["periodic-notes"]', '{"daily": "on"}'),
        ('["periodic-notes"]', "[1]"),
        ('["periodic-notes"]', None),  # no settings saved yet
    ],
)
async def test_otherwise_the_daily_note_follows_obsidians_daily_notes_setting(
    vault: TempVault, broker: InMemoryBroker, plugins: str, data: str | None
) -> None:
    vault.write_daily(TODAY, BLOCKS)
    vault.write_json(".obsidian/daily-notes.json", '{"folder": "Daily", "format": "YYYY-MM-DD"}')
    vault.write_json(".obsidian/community-plugins.json", plugins)
    if data is not None:
        vault.write_json(".obsidian/plugins/periodic-notes/data.json", data)

    assert [item.title for item in await agenda_of(vault, broker)] == ["Admin", "Deep work"]


async def test_the_configured_folder_and_format_override_obsidians_settings(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_daily(TODAY, BLOCKS, relative="Notes/2026/January/05.md")
    vault.write_json(".obsidian/community-plugins.json", '["periodic-notes"]')
    vault.write_json(".obsidian/plugins/periodic-notes/data.json", PERIODIC_DAILY)

    agenda = await agenda_of(
        vault, broker, daily_note_folder="Notes", daily_note_format="YYYY/MMMM/DD"
    )

    assert [item.title for item in agenda] == ["Admin", "Deep work"]


async def test_a_configured_format_alone_looks_in_the_vault_root(
    vault: TempVault, broker: InMemoryBroker
) -> None:
    vault.write_daily(TODAY, BLOCKS, relative="05 Jan 2026.md")

    agenda = await agenda_of(vault, broker, daily_note_format="DD MMM YYYY")

    assert [item.title for item in agenda] == ["Admin", "Deep work"]


def test_a_missing_daily_note_is_reported_once_a_day(
    vault: TempVault, caplog: pytest.LogCaptureFixture
) -> None:
    reader = VaultReader(make_config(vault, daily_note_folder="Daily").vault)
    with caplog.at_level(logging.WARNING):
        assert reader.time_blocks(date(2026, 1, 5)) == []
        assert reader.time_blocks(date(2026, 1, 5)) == []
    assert caplog.text.count("Daily/2026-01-05.md") == 1
    assert "no Time blocks" in caplog.text

    caplog.clear()
    vault.write_daily("2026-01-06")
    with caplog.at_level(logging.WARNING):
        reader.time_blocks(date(2026, 1, 6))
        reader.time_blocks(date(2026, 1, 7))
    assert "2026-01-06" not in caplog.text
    assert caplog.text.count("Daily/2026-01-07.md") == 1


@pytest.mark.parametrize(
    ("settings", "minutes"),
    [
        ('{"pomodoroWorkDuration": 45}', 45),
        ('{"pomodoroWorkDuration": 52.5}', 52),
        ('{"pomodoroWorkDuration": 0}', 25),
        ('{"pomodoroWorkDuration": true}', 25),
        ('{"pomodoroWorkDuration": "30"}', 25),
        ("[25]", 25),
        ("{not json", 25),
        (None, 25),
    ],
)
def test_the_pomodoro_length_comes_from_tasknotes_settings_in_the_vault(
    vault: TempVault, settings: str | None, minutes: int
) -> None:
    if settings is not None:
        vault.write_json(".obsidian/plugins/tasknotes/data.json", settings)
    assert VaultReader(make_config(vault).vault).pomodoro_minutes() == minutes
