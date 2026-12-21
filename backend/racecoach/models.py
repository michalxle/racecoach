from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class AgentModel(Model):
    """Dane od stanowiska. Nowszy agent może przysłać pola, których ta centrala nie zna: pomijamy je, zamiast
    odrzucać całą wiadomość (stanowisko wyglądałoby wtedy na offline). Różnicę wersji pokazuje panel."""
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)


class Login(Model):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class SeatLogin(Model):
    password: str = Field(max_length=200)


# Nick trafia do race.ini i nakładek: bez znaków sterujących i znaków składni plików INI.
Nickname = Annotated[str, Field(max_length=30, pattern=r"^[^\x00-\x1f\[\]=;]*$")]


class AccountUpdate(Model):
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=3, max_length=200)
    nickname: Nickname = ""

    @field_validator("email")
    @classmethod
    def email_valid(cls, value):
        value = value.strip().lower()
        if "@" not in value or any(c.isspace() for c in value):
            raise ValueError("Podaj poprawny adres e-mail")
        return value


class InstructorCreate(AccountUpdate):
    password: str = Field(min_length=10, max_length=200)


class TraineeCreate(InstructorCreate):
    notes: str = Field(default="", max_length=4000)


class TraineeUpdate(AccountUpdate):
    notes: str | None = Field(default=None, max_length=4000)


class OwnAccount(Model):
    nickname: Nickname = ""
    name: str | None = Field(default=None, min_length=2, max_length=100)


class PasswordReset(Model):
    password: str = Field(min_length=10, max_length=200)


class PasswordChange(PasswordReset):
    current: str = Field(max_length=200)


class PlanCreate(Model):
    trainee_id: str
    title: str = Field(min_length=2, max_length=150)


class PlanUpdate(Model):
    title: str = Field(min_length=2, max_length=150)


class LapSpread(Model):
    kind: Literal["consistent"]
    laps: int = Field(ge=2, le=50)
    ms: int = Field(ge=50, le=60000)


class CleanLaps(Model):
    kind: Literal["clean"]
    laps: int = Field(ge=1, le=100)


class LapTime(Model):
    kind: Literal["time"]
    ms: int = Field(ge=5000, le=3600000)


class ReferenceGap(Model):
    kind: Literal["gap"]
    ms: int = Field(ge=0, le=60000)


class IncidentLimit(Model):
    kind: Literal["offtracks", "contacts"]
    max: int = Field(ge=0, le=100)


Target = Annotated[LapSpread | CleanLaps | LapTime | ReferenceGap | IncidentLimit, Field(discriminator="kind")]


class PlanItemCreate(Model):
    exercise_id: str
    title: str = Field(min_length=2, max_length=150)
    goal: str = Field(min_length=3, max_length=2000)
    criteria: str = Field(default="Ocena instruktora", max_length=2000)
    # Kryteria z liczb; wszystkie muszą być spełnione w jednej jeździe. Zalicza i tak instruktor.
    targets: list[Target] = Field(default_factory=list, max_length=6)
    mode: Literal["individual", "multiplayer", "either"] = "either"
    scheduled: str | None = None

    @field_validator("scheduled")
    @classmethod
    def date_valid(cls, value):
        if value:
            from datetime import date
            date.fromisoformat(value)
        return value


class PlanItemUpdate(Model):
    # done: zrealizowany, czeka na ocenę; cut: przerwany przed czasem.
    status: Literal["planned", "ready", "repeat", "cut", "done", "passed", "skipped"]
    note: str = Field(default="", max_length=4000)


TEMP_MAX_C = 36   # gra po cichu obcina wyższe temperatury powietrza i asfaltu, a ujemne zamienia na 0


class Conditions(Model):
    weather: str = Field(default="3_clear", min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    air_temp: float = Field(default=22, ge=0, le=TEMP_MAX_C)
    road_temp: float = Field(default=29, ge=0, le=TEMP_MAX_C)
    grip: float = Field(default=1, ge=0.5, le=1)
    rain: float = Field(default=0, ge=0, le=1)
    time: str = Field(default="13:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")

    @field_validator("time")
    @classmethod
    def daylight(cls, value):
        # Agent uruchamia AC tylko w zakresie 08:00–18:00 (launcher.prepare); scenariusz spoza zakresu
        # zapisany w panelu nigdy by nie ruszył na stanowisku.
        if not "08:00" <= value <= "18:00":
            raise ValueError("Pora dnia musi mieścić się w zakresie 08:00–18:00")
        return value


class HardwareProfile(Model):
    degrees: int = Field(ge=180, le=1440)
    strength: int = Field(ge=0, le=100)


class CarSettings(Model):
    """Parametry auta wpływające na jazdę, wymuszane na czas sesji.

    Jazda indywidualna: agent zapisuje ``cfg/assists.ini`` gry (z kopią i przywróceniem po sesji).
    Sesja grupowa: centrala zapisuje odpowiedniki w ``server_cfg.ini`` serwera, a agent ten sam
    ``assists.ini`` na stanowisku. Mieszankę opon wymusza tylko serwer (``LEGAL_TYRES``); w jeździe
    indywidualnej agent ją sprawdza po starcie (lista mieszanek auta jest w zaszyfrowanym ``data.acd``).
    """
    # Skrót mieszanki z tyres.ini auta (SHORT_NAME, np. "SM", "S", "M", "H"); pusty = bez wymuszenia.
    tyres: str = Field(default="", max_length=10, pattern=r"^[A-Za-z0-9_+-]*$")
    # Procent normalnego tempa (100 = jak w grze, 0 = brak zużycia / uszkodzeń).
    tyre_wear: int = Field(default=100, ge=0, le=500)
    fuel_rate: int = Field(default=100, ge=0, le=500)
    damage: int = Field(default=100, ge=0, le=100)
    # off = wyłączone, factory = jak w aucie (fabrycznie), on = wymuszone.
    abs: Literal["off", "factory", "on"] = "factory"
    tc: Literal["off", "factory", "on"] = "factory"
    stability: int = Field(default=0, ge=0, le=100)
    auto_clutch: bool = False
    tyre_blankets: bool = False


class ExerciseReference(Model):
    attempt_id: str
    lap: int = Field(ge=0)


class Drill(Model):
    """Ćwiczony odcinek toru (część okrążenia od 0 do 1): auto wraca przed niego po każdej próbie."""
    name: str = Field(min_length=1, max_length=100)
    start: float = Field(ge=0, lt=1)
    end: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def interval(self):
        if not .005 <= self.end - self.start <= .6:
            raise ValueError("Ćwiczony odcinek musi mieć od 0,5% do 60% długości toru")
        return self


class ExerciseCreate(Model):
    title: str = Field(min_length=2, max_length=150)
    track_id: str
    car: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    conditions: Conditions = Field(default_factory=Conditions)
    duration: int = Field(default=15, ge=1, le=180)
    mode: Literal["individual", "multiplayer", "either"] = "either"
    hardware_profile: HardwareProfile | None = None
    # Brak = auto zostaje z ustawieniami gry na stanowisku (jak przed wprowadzeniem tej opcji).
    car_settings: CarSettings | None = None
    drill: Drill | None = None

    @model_validator(mode="after")
    def drill_is_solo(self):
        if self.drill and self.mode != "individual":
            raise ValueError("Ćwiczenie odcinka działa tylko w jeździe indywidualnej")
        return self


class ExerciseUpdate(ExerciseCreate):
    # Rewizja widziana w otwartym formularzu; inna rewizja w bazie = ktoś zapisał wcześniej (409).
    expected_revision: int | None = Field(default=None, ge=1)


class PlanItemMigration(Model):
    to: str
    plan_item_ids: list[str] = Field(min_length=1, max_length=500)


class StationCreate(Model):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=300)


class StationUpdate(Model):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=300)
    # Limit mocy bazy DD (%); null = limit podany przy starcie stanowiska. Brak pola = bez zmian.
    max_strength: int | None = Field(default=None, ge=0, le=100)


class Participant(Model):
    trainee_id: str
    station_id: str
    plan_item_id: str | None = None
    # Własne ustawienia auta tego kierowcy (zastępują ustawienia scenariusza); brak = jak w scenariuszu.
    car_settings: CarSettings | None = None


class SessionOptions(Model):
    mode: Literal["individual", "multiplayer"]
    participants: list[Participant] = Field(min_length=1, max_length=24)
    race_laps: int | None = Field(default=None, ge=1, le=200)
    # Sesja grupowa na serwerze: kolizje między autami i pozycje innych kierowców na minimapie w grze.
    collisions: bool = True
    show_rivals: bool = True
    # Znacznik okrążenia wzorcowego na torze (aplikacja CSP), komunikaty głosowe trenera w grze,
    # wyścig startujący na sygnał instruktora (odliczanie; okrążenia liczone od sygnału).
    ghost: bool = True
    voice: bool = False
    grid_start: bool = False
    # Start gry od razu po potwierdzeniu gotowości wszystkich stanowisk (bez drugiego kliknięcia).
    auto_start: bool = False
    # Wyścig: stały czas każdej obsługi w boksie doliczany do wyniku. Samo przeładowanie gry zależy od komputera.
    pit_time_s: int = Field(default=15, ge=0, le=120)
    # Kwalifikacje przed wyścigiem na wspólnym serwerze (minuty); brak = od razu po rozgrzewce rusza wyścig.
    qualify_min: int | None = Field(default=None, ge=2, le=60)
    # Wyścig: postój w boksie jest obowiązkowy, a jego brak system zgłasza jako propozycję kary.
    required_stop: bool = False

    @model_validator(mode="after")
    def unique_participants(self):
        if self.mode == "individual" and len(self.participants) != 1:
            raise ValueError("Sesja indywidualna wymaga jednego uczestnika")
        for key in ("trainee_id", "station_id"):
            values = [getattr(p, key) for p in self.participants]
            if len(set(values)) != len(values):
                raise ValueError("Kursant i stanowisko mogą wystąpić tylko raz")
        if self.qualify_min and not (self.race_laps and self.mode == "multiplayer"):
            raise ValueError("Kwalifikacje są częścią grupowego wyścigu. Wybierz wyścig w sesji grupowej albo wyłącz kwalifikacje")
        return self


class RunCreate(SessionOptions):
    exercise_id: str


class QuickRunCreate(SessionOptions):
    """Szybki przejazd: tor, auto i warunki bez zapisanego scenariusza."""
    track_id: str
    car: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    conditions: Conditions = Field(default_factory=Conditions)
    duration: int = Field(default=15, ge=1, le=180)
    title: str | None = Field(default=None, max_length=150)
    car_settings: CarSettings | None = None


class Heartbeat(AgentModel):
    version: str = Field(max_length=40)
    build: str = Field(default="", max_length=64)   # skrót plików agenta – do wykrywania innej wersji
    game: Literal["idle", "starting", "live", "paused", "error"] = "idle"
    hardware: dict = Field(default_factory=dict)
    capabilities: list[str] = Field(default_factory=list, max_length=30)
    catalog: list[str] = Field(default_factory=list, max_length=10000)
    active_attempt: str | None = None
    telemetry: dict | None = None
    coach: dict | None = None
    weather: dict | None = None
    # ABS/TC i wezwanie do boksu w trakcie jazdy (agent z funkcją car.live).
    car_live: dict | None = None
    # Odtwarzany w grze przejazd (agent z CSP); poza odtwarzaniem pola nie ma.
    replay: dict | None = None
    voice: dict | None = None
    # Stan pakietów stanowiska (sprawdzany przy starcie) i postęp trwającej instalacji.
    packages: dict | None = None
    install: dict | None = None
    error: str | None = Field(default=None, max_length=2000)


class CommandResult(AgentModel):
    status: Literal["accepted", "running", "succeeded", "failed", "rejected", "unknown"]
    result: dict = Field(default_factory=dict)


class Sample(AgentModel):
    seq: int = Field(ge=0)
    t: float = Field(ge=0)
    lap: int = Field(ge=0)
    progress: float = Field(ge=0, le=1)
    x: float
    y: float = 0
    z: float
    speed: float = Field(ge=0, le=1500)
    throttle: float = Field(ge=0, le=1)
    brake: float = Field(ge=0, le=1)
    steer: float = Field(ge=-20, le=20)
    gear: int = Field(ge=-1, le=20)
    rpm: float = Field(ge=0, le=50000)
    valid: bool = True
    # Kierunek, pochylenie i przechył auta (rad); starsze nagrania ich nie mają.
    h: float | None = Field(default=None, ge=-100, le=100)
    p: float | None = Field(default=None, ge=-100, le=100)
    r: float | None = Field(default=None, ge=-100, le=100)


class TelemetryBatch(AgentModel):
    chunk_id: str = Field(min_length=1, max_length=100)
    samples: list[Sample] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def ordered(self):
        for a, b in zip(self.samples, self.samples[1:]):
            if b.seq <= a.seq or b.t < a.t:
                raise ValueError("Próbki muszą mieć rosnący numer i niemalejący czas")
        return self


class AttemptFinish(AgentModel):
    status: Literal["completed", "interrupted", "failed"]
    config: dict = Field(default_factory=dict)
    note: str = Field(default="", max_length=4000)
    summary: dict | None = None


class AttemptReview(Model):
    note: str = Field(max_length=4000)
    decision: Literal["none", "passed", "repeat"] = "none"
    # Cel na następną jazdę; pusty = z podsumowania jazdy, brak pola = bez zmian.
    goal: str | None = Field(default=None, max_length=500)


class Section(Model):
    id: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=100)
    start: float = Field(ge=0, lt=1)
    end: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def interval(self):
        if self.end <= self.start:
            raise ValueError("Koniec sekcji musi być za początkiem")
        return self


class LapEvent(AgentModel):
    lap_no: int = Field(ge=1, le=100000)
    lap: int = Field(ge=0, le=100000)
    time_ms: int = Field(gt=0, le=24 * 3600 * 1000)
    valid: bool
    offtracks: int = Field(default=0, ge=0, le=10000)
    reason: str = Field(default="", max_length=100)
    outlap: bool = False
    # Okrążenie wyścigu: rozpoczęte po sygnale startu (None = wyścig bez sygnału).
    race_lap: bool | None = None
    # Etap sesji: rozgrzewka, kwalifikacje albo wyścig.
    stage: Literal["practice", "qualify", "race"] | None = None
    tips: dict = Field(default_factory=dict)
    trace: dict | None = None
    # Co się wydarzyło na okrążeniu (koła poza torem, tarki, kontakty, boks) – do oceny według zasad instruktora.
    facts: dict | None = None
    # Odcinek jazdy (nowy po pit stopie albo zmianie opon/ABS/TC); mixed = zmiana w trakcie tego okrążenia.
    stint: int = Field(default=1, ge=1, le=1000)
    mixed: bool = False
    car: dict | None = None


class LapRules(Model):
    """Kiedy okrążenie się liczy (ranking, rekordy, najlepszy czas). Okrążenia z boksem nie liczą się nigdy."""
    offtrack: bool = True                              # wyjazd poza tor…
    tyres_out: int = Field(default=2, ge=0, le=3)      # …czyli więcej niż tyle kół poza linią naraz
    wall: bool = False                                 # uderzenie w barierę
    car: bool = False                                  # kontakt z innym autem
    kerb: bool = False                                 # jazda po tarkach…
    kerb_limit: int = Field(default=0, ge=0, le=200)   # …więcej niż tyle najazdów na okrążenie


class ReplayCamera(Model):
    view: Literal["cockpit", "bonnet", "bumper", "chase", "track", "air", "film"]


class PackagesInstall(Model):
    station_ids: list[str] = Field(min_length=1, max_length=100)
    # None = wszystko, czego brakuje („Przygotuj stanowisko”); lista = wskazane pakiety, także do naprawy lub zamiany wersji.
    items: list[Literal["agent", "libraries", "csp", "rain", "apps", "ddcontrol", "voice-pack"]] | None = Field(default=None, min_length=1)
    csp: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    ddcontrol: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    # Pogoda w grze na tych stanowiskach: publiczny dodatek (niebo i światło) albo wersja z modułem deszczu. Wybór jest pamiętany.
    weather: Literal["weatherfx", "rainfx"] | None = None
    # Tory i auta z magazynu centrali (sumy plików); bez ``items`` instalują się tylko one.
    mods: list[str] | None = Field(default=None, max_length=200)


class GroupServerUpdate(Model):
    enabled: bool
    # Adres centrali dla stanowisk; pusty = wykryty automatycznie.
    host: str = Field(default="", max_length=100, pattern=r"^[A-Za-z0-9.-]*$")


class AssistChange(Model):
    assist: Literal["abs", "tc"]
    action: Literal["off", "down", "up"]


class PitCallIn(Model):
    tyres: str = Field(default="", max_length=10, pattern=r"^[A-Za-z0-9_+-]*$")
    refuel: bool = False
    repair: bool = False
    note: str = Field(default="", max_length=120)
    # Litry w zbiorniku po postoju (zamiast pełnego zbiornika) i ustawienia z menu setupu auta (nazwa sekcji → wartość).
    fuel: int | None = Field(default=None, ge=1, le=500)
    setup: dict[Annotated[str, Field(pattern=r"^[A-Z0-9_]{1,40}$")], int] = Field(default_factory=dict, max_length=80)


class ReplayStart(Model):
    station_id: str
    lap: int | None = Field(default=None, ge=0)
    # Początek odtwarzania w sekundach nagrania, np. chwilę przed incydentem.
    start_s: float | None = Field(default=None, ge=0, le=7 * 24 * 3600)


class CarEvent(AgentModel):
    kind: Literal["assist", "assist_manual", "assist_manual_cleared", "pit"]
    t: float = Field(default=0, ge=0, le=7 * 24 * 3600)
    lap_no: int = Field(default=0, ge=0, le=100000)
    stint: int = Field(default=1, ge=1, le=1000)
    assist: Literal["abs", "tc"] | None = None
    stage: str = Field(default="", max_length=20)
    detail: dict = Field(default_factory=dict)


class CarEvents(AgentModel):
    events: list[dict] = Field(min_length=1, max_length=200)


class MessageIn(Model):
    text: str = Field(min_length=1, max_length=300)


class OverlayLayout(Model):
    pos: dict[str, dict[str, float]] = Field(default_factory=dict)
    off: dict[str, bool] = Field(default_factory=dict)


class StationContent(AgentModel):
    cars: list[dict] = Field(default_factory=list, max_length=5000)
    tracks: list[dict] = Field(default_factory=list, max_length=5000)
    weather: list[dict] = Field(default_factory=list, max_length=500)
    hash: str = Field(max_length=64)


class TrackFromGame(Model):
    track: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    layout: str = Field(default="", max_length=100, pattern=r"^[A-Za-z0-9_.-]*$")
    sections: int = Field(default=6, ge=1, le=60)


class TrackCreate(Model):
    id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    game_id: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=2, max_length=150)
    layout: str = Field(default="", max_length=100, pattern=r"^[A-Za-z0-9_.-]*$")
    length: float = Field(gt=10, lt=1000000)
    geometry: list[Annotated[list[float], Field(min_length=2, max_length=2)]] = Field(min_length=3, max_length=20000)
    sections: list[Section] = Field(min_length=1, max_length=60)
    version: str = Field(min_length=1, max_length=100)
    source: Literal["recorded", "ai", "imported", "demo"] = "imported"

    @model_validator(mode="after")
    def sections_valid(self):
        ids = [s.id for s in self.sections]
        if len(set(ids)) != len(ids):
            raise ValueError("Identyfikatory sekcji muszą być unikalne")
        ordered = sorted(self.sections, key=lambda s: s.start)
        for a, b in zip(ordered, ordered[1:]):
            if b.start < a.end:
                raise ValueError("Sekcje nie mogą się nakładać")
        return self


class WeatherChange(Model):
    rain: float = Field(ge=0, le=1)
    wetness: float = Field(ge=0, le=1)
    water: float = Field(ge=0, le=1)
    transition: float = Field(default=30, ge=0, le=600)


class TemplateParticipant(Model):
    trainee_id: str
    station_id: str
    car_settings: CarSettings | None = None


class SessionTemplate(Model):
    name: str = Field(min_length=2, max_length=100)
    mode: Literal["individual", "multiplayer"]
    participants: list[TemplateParticipant] = Field(min_length=1, max_length=24)
    options: dict = Field(default_factory=dict)


class QueueEntry(Model):
    trainee_id: str
    exercise_id: str


class ReviewUpdate(Model):
    """Wspólna analiza: zmiana wyboru (pola pominięte zostają bez zmian)."""
    active: bool | None = None
    attempt_id: str | None = Field(default=None, max_length=64)
    reference_id: str | None = Field(default=None, max_length=64)
    lap: int | None = Field(default=None, ge=0, le=100000)
    reference_lap: int | None = Field(default=None, ge=0, le=100000)
    section: str | None = Field(default=None, max_length=20)
    progress: float | None = Field(default=None, ge=0, le=1)


class RunRepeat(Model):
    auto_start: bool = True


class KeepQuick(Model):
    title: str = Field(min_length=2, max_length=150)


class Incident(AgentModel):
    kind: Literal["offtrack", "contact_car", "contact_wall"]
    lap_no: int = Field(default=0, ge=0, le=100000)
    progress: float = Field(default=0, ge=0, le=1)
    x: float
    z: float
    speed: float = Field(default=0, ge=0, le=1500)
    other: str = Field(default="", max_length=100)
    t: float = Field(default=0, ge=0)
    # Numer okrążenia wyścigu (brak = poza wyścigiem) i chwila zdarzenia według zegara centrali.
    race_lap: int | None = Field(default=None, ge=1, le=100000)
    at: float | None = None


class RaceEvent(AgentModel):
    """Zdarzenie wyścigu wykryte na stanowisku: start przed sygnałem albo ścięcie toru z zyskiem czasu."""
    kind: Literal["jump_start", "cut"]
    lap: int = Field(default=1, ge=1, le=100000)
    at: float
    progress: float = Field(default=0, ge=0, le=1)
    gain_ms: int | None = Field(default=None, ge=0, le=600000)


class RaceEvents(AgentModel):
    events: list[RaceEvent] = Field(min_length=1, max_length=100)


class PenaltyCreate(Model):
    attempt_id: str
    seconds: int = Field(ge=1, le=600)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
    lap: int | None = Field(default=None, ge=1, le=200)


class PenaltyDecision(Model):
    status: Literal["approved", "rejected"]
    seconds: int | None = Field(default=None, ge=1, le=600)
    # Kontakt: kto dostaje karę – jeden z dwóch uczestników zdarzenia.
    attempt_id: str | None = None


class IncidentBatch(AgentModel):
    incidents: list[Incident] = Field(min_length=1, max_length=200)


class RideStart(Model):
    plan_item_id: str
    station_id: str


class RideNow(Model):
    """Jazda instruktora na stanowisku: wybrany scenariusz."""
    exercise_id: str
    station_id: str


class RideRequestIn(Model):
    """Szybki przejazd zgłaszany przez kursanta (uruchamia go zgoda instruktora)."""
    station_id: str
    track_id: str
    car: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    conditions: Conditions = Field(default_factory=Conditions)
    duration: int = Field(default=20, ge=1, le=180)
    car_settings: CarSettings | None = None


class RideDecision(Model):
    reason: str = Field(default="", max_length=500)
