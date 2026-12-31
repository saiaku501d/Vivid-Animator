"""Модель даних проєкту.

Усі класи незмінні: правка не змінює об'єкт, а створює новий (див. `edits.py`).
Тому попередній стан проєкту завжди можна зберегти простим посиланням, і його
безпечно читати з фонових потоків.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from enum import Enum
from typing import Any

DEFAULT_PROFILE = "Дефолтний"
DEFAULT_COLOR = "#FFFFFF"
DEFAULT_EXPORT_FORMAT = "webp"
DEFAULT_NAME_SEPARATOR = "."
MAX_FRAMES = 1000  # більше кадрів в анімації – ознака, що номером стало щось інше

# Місце в правилах сортування для шарів, до яких не підійшов жоден суфікс.
BASE_RULE = "[БАЗА]"

OBJECT_COLORS = (
    "#FFB3B3", "#A8E6CF", "#AEC6CF", "#FFF0A5", "#FFD1BA",
    "#D4A5A5", "#B2EBF2", "#E6B3CC", "#CFCFCF", "#FDFD96",
)  # fmt: skip


@dataclass(frozen=True)
class LayerSettings:
    """Як саме малювати шар. Задається для об'єкта й успадковується шарами."""

    mirrored: bool = False
    freeze_last: bool = False
    start_frame: int = 0
    end_frame: int = 0  # 0 – не зникає; інакше перший кадр, на якому шару вже немає
    frame_range: str = ""  # "3-5" або "3"; порожньо – усі кадри
    offset_x: int = 0
    offset_y: int = 0
    opacity: int = 100


SETTING_NAMES = tuple(f.name for f in fields(LayerSettings))


@dataclass(frozen=True)
class Style:
    """Затверджені значення для категорії шарів чи об'єктів, напр. прозорість усіх тіней.

    Це взірець, з яким їх порівнюють: зміна стилю сама нічого не змінює.
    """

    id: str
    name: str
    settings: Mapping[str, Any]  # лише ті налаштування, які стиль визначає
    suffixes: tuple[str, ...] = ()  # знайдені шари з таким суфіксом одразу отримують стиль


@dataclass(frozen=True)
class Layer:
    key: str  # назва файлу без номера кадру, напр. "hero_B" (див. `FileNaming`)
    name: str
    color: str = DEFAULT_COLOR
    enabled: bool = True
    # Власні значення шару. Чого тут немає, те успадковується від об'єкта.
    overrides: Mapping[str, Any] = field(default_factory=dict)
    style_id: str | None = None  # взірець, з яким звіряються налаштування (див. `Style`)

    def effective_settings(self, inherited: LayerSettings) -> LayerSettings:
        return replace(inherited, **self.overrides) if self.overrides else inherited


@dataclass(frozen=True)
class SpriteObject:
    name: str
    pattern: str
    exclusions: str = ""
    color: str = DEFAULT_COLOR
    enabled: bool = True
    allow_duplicates: bool = False
    settings: LayerSettings = LayerSettings()
    layers: tuple[Layer, ...] = ()
    style_id: str | None = None  # взірець для `settings`; у шарів може бути свій


@dataclass(frozen=True)
class Background:
    """Фон анімації: заливка, а над нею – зображення з папки фонів версії гри.

    Кадр має розмір анімації, а не фону. Масштаб і зміщення стосуються всіх зображень
    разом; кожне має ще й власні налаштування, як звичайний шар.
    """

    enabled: bool = True
    color: str = ""  # порожньо – без заливки
    scale: int = 100
    offset_x: int = 0
    offset_y: int = 0
    objects: tuple[SpriteObject, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not self.color and not self.objects

    @property
    def is_opaque(self) -> bool:
        """Чи закриває фон увесь кадр напевно, тобто заливкою."""
        return self.enabled and bool(self.color)


NO_BACKGROUND = Background()


@dataclass(frozen=True)
class Location:
    """Папка в профілі. Порожній `path` – корінь профілю."""

    profile: str = DEFAULT_PROFILE
    path: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return self.path[-1] if self.path else self.profile

    @property
    def parent(self) -> Location:
        return replace(self, path=self.path[:-1])

    def child(self, name: str) -> Location:
        return replace(self, path=(*self.path, name))

    def contains(self, other: Location) -> bool:
        """Чи є `other` цією самою папкою або вкладеною в неї."""
        return self.profile == other.profile and other.path[: len(self.path)] == self.path

    def moved(self, source: Location, target: Location) -> Location:
        """Де опиниться ця папка, якщо `source` стане `target`."""
        if not source.contains(self):
            return self
        return replace(target, path=(*target.path, *self.path[len(source.path) :]))

    def with_parents(self) -> list[Location]:
        """Папка й усі, у які вона вкладена, без кореня профілю."""
        return [replace(self, path=self.path[: i + 1]) for i in range(len(self.path))]


@dataclass(frozen=True)
class Animation:
    name: str
    location: Location = Location()
    version_id: str | None = None
    duration_ms: int = 100
    frames_count: int = 1
    single_frame: bool = False
    target_frame: int = 0
    export_format: str = DEFAULT_EXPORT_FORMAT
    objects: tuple[SpriteObject, ...] = ()
    background: Background = NO_BACKGROUND
    tags: frozenset[str] = frozenset()  # лише призначені вручну; усі – `Project.tags_of`

    @property
    def is_main(self) -> bool:
        """Головна анімація папки: має ту саму назву, що й папка, де лежить.

        У повній назві ця частина не повторюється: "Дія" в папці "Дія" – це "Дія",
        а її сусідка "1" – "Дія.1".
        """
        return bool(self.location.path) and self.location.path[-1] == self.name

    def objects_of(self, background: bool) -> tuple[SpriteObject, ...]:
        """Об'єкти самої анімації або її фону."""
        return self.background.objects if background else self.objects

    def with_objects(self, objects: tuple[SpriteObject, ...], background: bool) -> Animation:
        if background:
            return replace(self, background=replace(self.background, objects=objects))
        return replace(self, objects=objects)


class FramePosition(str, Enum):
    """Де в назві файлу шукати номер кадру."""

    END = "end"  # hero_01, hero01
    START = "start"  # 01_hero
    ANYWHERE = "anywhere"  # hero_01_B: останнє число, відділене розділювачами
    NONE = "none"  # числа – частина назви; так читаються фони


class Alignment(str, Enum):
    """До чого вирівнюються шари різного розміру; звідси ж відраховується зміщення."""

    TOP_LEFT = "top-left"
    TOP = "top"
    TOP_RIGHT = "top-right"
    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"
    BOTTOM_LEFT = "bottom-left"
    BOTTOM = "bottom"
    BOTTOM_RIGHT = "bottom-right"


@dataclass(frozen=True)
class FileNaming:
    """Як гра називає файли кадрів. Розбирає назви за цими правилами `core/naming.py`."""

    separators: str = "_"  # кожен символ – окремий розділювач
    split_camel_case: bool = False  # велика літера починає нову частину назви
    frame_position: FramePosition = FramePosition.END
    first_frame: int = 0  # номер, який гра дає першому кадру
    allow_unnumbered: bool = False  # файл без номера – шар з одного кадру
    use_folders: bool = False  # назва шару охоплює й папки: "Hero/Run/01.png" → "Hero/Run"
    extensions: tuple[str, ...] = ("png",)


DEFAULT_NAMING = FileNaming()


@dataclass(frozen=True)
class GameVersion:
    """Папки певної версії гри та правила, за якими їх читати."""

    id: str
    name: str
    path: str
    naming: FileNaming = DEFAULT_NAMING
    alignment: Alignment = Alignment.BOTTOM
    backgrounds_path: str = ""  # порожньо – не вказано


@dataclass(frozen=True)
class SortingRule:
    text: str
    visible: bool = True


class NameMatch(str, Enum):
    """Як порівнювати назву шару з текстом умови."""

    START = "start"  # назва починається з тексту
    SUFFIX = "suffix"  # текст – частина назви після розділювача: "J" є в "hero_J2"
    CONTAINS = "contains"  # текст будь-де в назві
    WILDCARD = "wildcard"  # шаблон з "*"


@dataclass(frozen=True)
class NameRule:
    match: NameMatch
    text: str


@dataclass(frozen=True)
class LayerSwitch:
    """Шари, видимість яких перемикають однією дією, напр. увесь верхній одяг."""

    name: str
    rules: tuple[NameRule, ...]  # досить, щоб назва шару відповідала одній з умов


@dataclass(frozen=True)
class TagGroup:
    """Папка теґів. Без назви – теґи поза папками: така група завжди одна й остання."""

    name: str = ""
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Project:
    """Усе, що створює користувач. Саме цей стан має відкочувати Ctrl+Z."""

    versions: tuple[GameVersion, ...] = ()
    profiles: tuple[str, ...] = (DEFAULT_PROFILE,)
    folders: frozenset[Location] = frozenset()  # усі папки, зокрема порожні
    animations: Mapping[str, Animation] = field(default_factory=dict)  # за сталим id
    name_separator: str = DEFAULT_NAME_SEPARATOR  # з'єднує папки й назву в повну назву
    tag_groups: tuple[TagGroup, ...] = (TagGroup(),)  # порядок папок і теґів задає користувач
    naming_rules: Mapping[str, str] = field(default_factory=dict)  # підписи до частин назв шарів
    sorting_rules: tuple[SortingRule, ...] = (SortingRule(BASE_RULE),)
    styles: tuple[Style, ...] = ()
    switches: tuple[LayerSwitch, ...] = ()

    @property
    def tags(self) -> tuple[str, ...]:
        """Усі теґи, зокрема ніде не вжиті, у порядку користувача."""
        return tuple(tag for group in self.tag_groups for tag in group.tags)

    @property
    def locations(self) -> frozenset[Location]:
        """Усі папки разом з коренями профілів."""
        return self.folders | {Location(profile) for profile in self.profiles}

    def version(self, version_id: str | None) -> GameVersion | None:
        return next((v for v in self.versions if v.id == version_id), None)

    def style(self, style_id: str | None) -> Style | None:
        return next((style for style in self.styles if style.id == style_id), None)

    def full_name(self, animation: Animation) -> str:
        """Назва разом з папками. Унікальна в проєкті; з неї складається ім'я файлу."""
        path = animation.location.path
        return self.name_separator.join(path if animation.is_main else (*path, animation.name))

    def name_parts(self, animation: Animation) -> list[str]:
        """Непорожні частини повної назви: "А.Б.В" → А, Б, В."""
        parts = self.full_name(animation).split(self.name_separator)
        return [part.strip() for part in parts if part.strip()]

    def tags_of(self, animation: Animation) -> tuple[str, ...]:
        """Теґи, призначені вручну, і ті, що збігаються з частиною повної назви.

        Тому новий теґ одразу охоплює всі анімації, у назві яких він уже є.
        """
        parts = {part.casefold() for part in self.name_parts(animation)}
        return tuple(tag for tag in self.tags if tag in animation.tags or tag.casefold() in parts)

    def animations_in(self, location: Location) -> list[str]:
        """Id анімацій у папці та всіх вкладених, за абеткою повних назв."""
        found = [id for id, anim in self.animations.items() if location.contains(anim.location)]
        return sorted(found, key=lambda id: self.full_name(self.animations[id]).lower())


@dataclass(frozen=True)
class Trimming:
    """Експорт мінімального розміру: без порожніх країв і, якщо виходить, квадратний."""

    enabled: bool = False
    # У скільки разів довша сторона може бути більшою, щоб доповнити картинку до квадрата.
    # 1 – не доповнювати.
    square_ratio: float = 1.5


FULL_SIZE = Trimming()


@dataclass(frozen=True)
class Session:
    """Що зараз відкрито. Зберігається на диск, але не є частиною історії правок."""

    profile: str = DEFAULT_PROFILE
    version_id: str | None = None
    expanded: frozenset[Location] = frozenset()  # розгорнуті папки
    trimming: Trimming = FULL_SIZE
    export_scale: int = 1  # у стільки разів збільшуються сторони картинки під час збереження


@dataclass(frozen=True)
class Document:
    """Повний вміст файлу бази."""

    project: Project = Project()
    session: Session = Session()
