"""Пошук анімацій за назвою та теґами незалежно від папок."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .model import Animation, Project


@dataclass(frozen=True)
class AnimationFilter:
    text: str = ""
    tags: frozenset[str] = frozenset()
    any_tag: bool = False  # досить одного з `tags`, а не всіх

    def __bool__(self) -> bool:
        return bool(self.tags or self.text.strip())

    def matches(self, project: Project, animation: Animation) -> bool:
        """Чи має анімація потрібні теґи і всі слова: в повній назві або теґах."""
        tags = project.tags_of(animation)
        found = self.tags.intersection(tags)
        if self.tags and not (found if self.any_tag else found == self.tags):
            return False
        searched = " ".join((project.full_name(animation), *tags)).lower()
        return all(word in searched for word in self.text.lower().split())


def tag_usage(project: Project) -> dict[str, int]:
    """Скільки анімацій має кожен теґ проєкту."""
    used = Counter(tag for anim in project.animations.values() for tag in project.tags_of(anim))
    return {tag: used[tag] for tag in project.tags}


@dataclass(frozen=True)
class NamePart:
    text: str
    animations: int
    profiles: int


def possible_tags(project: Project) -> list[NamePart]:
    """Частини назв, з яких є сенс зробити теґ, від найуживаніших.

    Числа й частини, що трапляються лише раз, нічого не об'єднують.
    """
    known = {tag.casefold() for tag in project.tags}
    texts: dict[str, str] = {}
    animations: Counter[str] = Counter()
    profiles: dict[str, set[str]] = {}
    for animation in project.animations.values():
        parts = {part.casefold(): part for part in project.name_parts(animation)}
        for key, part in parts.items():
            texts.setdefault(key, part)
            animations[key] += 1
            profiles.setdefault(key, set()).add(animation.location.profile)
    return [
        NamePart(texts[key], count, len(profiles[key]))
        for key, count in animations.most_common()
        if count > 1 and key not in known and not key.isdigit()
    ]
