"""Seeded construction of worlds, instruction phrases and verifier specifications."""

import random
from datetime import date, datetime, time, timedelta
from typing import Any

from agent_verify.env.records import Contact, Event, Message, Reminder, World
from agent_verify.tasks.schema import (
    AllOf,
    AnyValue,
    Contains,
    Eq,
    ExpectedChange,
    Matcher,
    Prefix,
    RecordCheck,
    Regex,
    ToolCall,
)

# Names are chosen so that none is also a common English word: renaming replaces whole words
# everywhere in a variant, including event titles and message bodies.
FIRST_NAMES = [
    "Ana", "Mei", "Priya", "Tomas", "Kofi", "Lena", "Omar", "Sofia", "Hiroshi", "Amara",
    "Diego", "Ingrid", "Rahul", "Zainab", "Mateo", "Yuki", "Elena", "Kwame", "Nadia", "Lars",
    "Aisha", "Pablo", "Freya", "Tariq", "Chloe", "Dmitri", "Fatima", "Jonas", "Leila", "Nikhil",
    "Olga", "Ravi", "Sven", "Thandiwe", "Wei", "Ximena", "Yusuf", "Zofia", "Bruno", "Carmen",
    "Dalia", "Emil", "Farah", "Goran", "Hana", "Ivan", "Jada", "Keiko", "Luca", "Mira",
    "Noor", "Oskar", "Paola", "Selin", "Tobias", "Uma", "Viktor", "Ines", "Kenji", "Saoirse",
]  # fmt: skip
SURNAMES = [
    "Ruiz", "Tanaka", "Okafor", "Sharma", "Novak", "Haddad", "Lindqvist", "Moreau", "Kowalski",
    "Mensah", "Petrov", "Castillo", "Nakamura", "Osei", "Brennan", "Dubois", "Fischer", "Gupta",
    "Hoffmann", "Ivanova", "Jansen", "Kaur", "Larsen", "Mbeki", "Nilsson", "Ortega", "Popescu",
    "Rossi", "Sato", "Takahashi", "Uddin", "Varga", "Weber", "Xu", "Yilmaz", "Zhou", "Abara",
    "Bianchi", "Costa", "Demir", "Eriksen", "Ferreira", "Horvat", "Iqbal", "Jovanovic", "Kim",
    "Lopez", "Okonkwo", "Nunez", "Olsen", "Reyes", "Silva", "Tran", "Ueda", "Vasquez", "Wong",
    "Yamada", "Zielinski", "Achebe", "Lindgren",
]  # fmt: skip
FAMILY_RELATIONSHIPS = ["sister", "brother", "mum", "dad", "cousin", "aunt", "uncle"]
OTHER_RELATIONSHIPS = ["friend", "neighbour", "coworker", "flatmate"]
SERVICE_RELATIONSHIPS = [
    "dentist", "doctor", "landlord", "plumber", "accountant", "trainer", "babysitter",
    "mechanic", "electrician", "tutor",
]  # fmt: skip
EVENT_TITLES = [
    "Team sync", "Yoga class", "Project review", "Book club", "Haircut", "Piano lesson",
    "Car service", "Gym session", "Budget planning", "Vet appointment", "Dentist appointment",
    "Language exchange", "Design workshop", "Quarterly planning", "Pottery class",
    "Physiotherapy", "Choir rehearsal", "Tax advisor meeting", "Swimming lesson", "Code review",
]  # fmt: skip
LOCATIONS = [
    "Room 4", "City Library", "Main Street Clinic", "Cafe Aurora", "Riverside Gym", "Office 2B",
    "Town Hall", "Studio 9", "Harbor Garage", "Community Centre", "North Wing", "Elm Park",
]  # fmt: skip
REMINDER_TASKS = [
    ("buy milk", "milk"), ("pay the electricity bill", "electricity"),
    ("water the plants", "plants"), ("call the bank", "bank"), ("renew my passport", "passport"),
    ("return the library books", "library"), ("book flights", "flights"),
    ("pick up the dry cleaning", "dry cleaning"), ("order printer ink", "printer"),
    ("send the birthday card", "birthday card"), ("cancel the gym trial", "gym trial"),
    ("buy a train ticket", "train ticket"), ("back up my laptop", "laptop"),
    ("defrost the freezer", "freezer"), ("refill the prescription", "prescription"),
]  # fmt: skip
MESSAGE_CONTENTS = [
    ("I'm running about 10 minutes late", "late"), ("the package arrived", "package"),
    ("dinner is at 7 tonight", "dinner"), ("I'll bring the charger tomorrow", "charger"),
    ("I left the keys under the mat", "keys"), ("the tickets are booked", "tickets"),
    ("I'll pick up the groceries on the way home", "groceries"),
    ("I'd like to move our call to next week", "call"), ("the invoice is paid", "invoice"),
    ("thanks for the lovely flowers", "flowers"),
]  # fmt: skip
INCOMING_BODIES = [
    "Are we still on for later?", "Thanks!", "Call me when you can.", "Got it, see you then.",
    "Did you see my email?", "Running a bit late, sorry.",
]  # fmt: skip
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class WorldBuilder:
    """Builds a random but reproducible world; tracks used names and ids to keep them unique."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.used_first: set[str] = set()
        self.used_last: set[str] = set()
        self.used_ids: set[str] = set()
        self.used_titles: set[str] = set()

    def new_id(self, prefix: str) -> str:
        while True:
            candidate = f"{prefix}{self.rng.randrange(16**5):05x}"
            if candidate not in self.used_ids:
                self.used_ids.add(candidate)
                return candidate

    def first_name(self) -> str:
        name = self.rng.choice([n for n in FIRST_NAMES if n not in self.used_first])
        self.used_first.add(name)
        return name

    def surname(self) -> str:
        name = self.rng.choice([n for n in SURNAMES if n not in self.used_last])
        self.used_last.add(name)
        return name

    def title(self) -> str:
        title = self.rng.choice([t for t in EVENT_TITLES if t not in self.used_titles])
        self.used_titles.add(title)
        return title

    def phone(self) -> str:
        return f"+1 555 {self.rng.randrange(10000):04d}"

    def contact(
        self,
        first: str | None = None,
        last: str | None = None,
        *,
        phone: bool = True,
        relationship: str | None = None,
    ) -> Contact:
        first = first or self.first_name()
        last = last or self.surname()
        return Contact(
            id=self.new_id("c"),
            name=f"{first} {last}",
            phone=self.phone() if phone else None,
            email=f"{first}.{last}@example.com".lower(),
            relationship=relationship,
        )

    def event(self, title: str, start: datetime, minutes: int, location: str | None) -> Event:
        return Event(
            id=self.new_id("e"),
            title=title,
            start=start,
            end=start + timedelta(minutes=minutes),
            location=location,
        )

    def now(self) -> datetime:
        """A mid-month morning, so the original task does not straddle a month boundary."""
        day = date(2026, 2, 1) + timedelta(days=self.rng.randrange(600))
        day = day.replace(day=self.rng.randint(5, 20))
        return datetime.combine(day, time(self.rng.choice([8, 9, 10, 11]), 0))

    def base_world(self) -> World:
        rng = self.rng
        now = self.now()
        world = World(now=now)
        relationships = rng.sample(FAMILY_RELATIONSHIPS + OTHER_RELATIONSHIPS, 3)
        for i in range(7):
            add(world, self.contact(relationship=relationships[i] if i < 3 else None))
        for _ in range(8):
            day = now.date() + timedelta(days=rng.randint(-2, 12))
            start = datetime.combine(day, time(rng.randint(8, 18), rng.choice([0, 30])))
            title = self.title()
            add(world, self.event(title, start, rng.choice([30, 60, 90]), rng.choice(LOCATIONS)))
        contact_ids = list(world.contacts)
        for i in range(4):
            message = Message(
                id=self.new_id("m"),
                contact_id=rng.choice(contact_ids),
                body=rng.choice(INCOMING_BODIES),
                sent_at=now - timedelta(hours=6 * i + rng.randint(1, 5)),
                direction="incoming",
            )
            add(world, message)
        for task, _ in rng.sample(REMINDER_TASKS[:8], 4):
            add(world, Reminder(id=self.new_id("r"), title=task.capitalize()))
        world.settings.ringer_volume = rng.choice([20, 40, 60, 80])
        return world


_COLLECTIONS = {Contact: "contacts", Event: "events", Message: "messages", Reminder: "reminders"}


def add(world: World, record: Contact | Event | Message | Reminder, *, first: bool = False) -> None:
    """Insert a record into its collection, at the end or (to precede lookalikes) at the start."""
    collection: dict[str, Any] = getattr(world, _COLLECTIONS[type(record)])
    if first:
        items = list(collection.items())
        collection.clear()
        collection[record.id] = record
        collection.update(items)
    else:
        collection[record.id] = record


def clear_events(world: World, start: datetime, end: datetime) -> None:
    """Remove events overlapping [start, end) so random background cannot create conflicts."""
    for key in [k for k, e in world.events.items() if e.start < end and start < e.end]:
        del world.events[key]


def day_phrase(rng: random.Random, today: date) -> tuple[str, date]:
    """A relative day expression and the date it denotes (always after today)."""
    offset = rng.randint(1, 6)
    target = today + timedelta(days=offset)
    choice = rng.randrange(3)
    if choice == 0 and offset == 1:
        return "tomorrow", target
    if choice == 1:
        return f"on {WEEKDAYS[target.weekday()]}", target
    return (f"in {offset} days", target) if offset > 1 else ("tomorrow", target)


def time_phrase(moment: time) -> str:
    hour = moment.hour % 12 or 12
    suffix = "am" if moment.hour < 12 else "pm"
    return f"{hour}{suffix}" if moment.minute == 0 else f"{hour}:{moment.minute:02d}{suffix}"


def time_regex(moment: time) -> str:
    """Pattern accepting 14:30, 14.30, 2:30pm, 2:30 p.m. and, for whole hours, 2pm."""
    hour12 = moment.hour % 12 or 12
    ampm = "a" if moment.hour < 12 else "p"
    minutes = f"[:.]{moment.minute:02d}"
    optional = f"({minutes})?" if moment.minute == 0 else minutes
    return (
        rf"(?<![\d:]){moment.hour:02d}{minutes}(?!\d)|(?<![\d:]){moment.hour}{minutes}(?!\d)"
        rf"|(?<![\d:]){hour12}{optional}\s*{ampm}\.?m\b"
    )


def iso(value: datetime | date) -> str:
    return value.isoformat()


def eq(value: Any) -> Eq:
    return Eq(value=value)


def contains(value: str) -> Contains:
    return Contains(value=value)


def regex(pattern: str) -> Regex:
    return Regex(pattern=pattern)


def prefix(value: str) -> Prefix:
    return Prefix(value=value)


def all_of(*matchers: Matcher) -> AllOf:
    return AllOf(of=list(matchers))


ANY = AnyValue()


def exists(collection: str, **where: Matcher) -> RecordCheck:
    return RecordCheck(kind="exists", collection=collection, where=where)


def absent(collection: str, **where: Matcher) -> RecordCheck:
    return RecordCheck(kind="absent", collection=collection, where=where)


def added(collection: str, **fields: Matcher) -> ExpectedChange:
    return ExpectedChange(collection=collection, kind="added", fields=fields)


def removed(collection: str, key: str) -> ExpectedChange:
    return ExpectedChange(collection=collection, kind="removed", key=key)


def modified(collection: str, key: str, **fields: Matcher) -> ExpectedChange:
    return ExpectedChange(collection=collection, kind="modified", key=key, fields=fields)


def call(tool: str, /, **arguments: Any) -> ToolCall:
    return ToolCall(name=tool, arguments=arguments)
