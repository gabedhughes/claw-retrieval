"""Bounded local text sources, parsers, and deterministic passage boundaries."""

import os
import re
import stat
from bisect import bisect_left, bisect_right
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

MAX_SOURCE_BYTES = 1024 * 1024
MAX_CHUNKS = 1024
CHUNKING_VERSION = "paragraph-v1"
_SUFFIXES = {".md", ".markdown", ".txt"}
_SENSITIVE = re.compile(
    r"(?:^|[._ -])(?:env|secrets?|credentials?|passwords?|passwd|shadow|tokens?"
    r"|api[ _-]?keys?|private[ _-]?keys?|ssh|aws|id_rsa|id_ed25519|kubeconfig)(?:[._ -]|$)|"
    r"\.(?:pem|key|p12|pfx|kdbx)(?:\.|$)",
    re.IGNORECASE,
)
_HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*)|$)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_LINE_BREAK = r"(?:\r\n|\r(?!\n)|(?<!\r)\n)"
_PARAGRAPH = re.compile(rf"{_LINE_BREAK}(?:[ \t]*{_LINE_BREAK})+")
_NEWLINE = re.compile(r"\r\n|\r|\n")


class DocumentInputError(ValueError):
    """Source or chunk policy rejected before storage operations."""


def source_path(value: str) -> PurePosixPath:
    """Validate the exact spelling before path normalization can hide traversal."""
    if not isinstance(value, str) or not 1 <= len(value) <= 512:
        raise DocumentInputError("Supply a bounded corpus-relative source path.")
    components = value.split("/")
    if "\\" in value or ":" in value or any(not char.isprintable() for char in value):
        raise DocumentInputError("Invalid source path.")
    if any(not part or part.startswith(".") or _SENSITIVE.search(part) for part in components):
        raise DocumentInputError("Hidden, sensitive, and traversal paths are not allowed.")
    path = PurePosixPath(value)
    if path.suffix.lower() not in _SUFFIXES:
        raise DocumentInputError("Only Text and Markdown source files are supported.")
    return path


def read_source(root: Path, path: PurePosixPath) -> bytes:
    """Open only regular, single-link files below the trusted corpus root."""
    path = source_path(path.as_posix())
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        with ExitStack() as stack:
            directory = os.open(root, directory_flags)
            stack.callback(os.close, directory)
            for part in path.parts[:-1]:
                directory = os.open(part, directory_flags, dir_fd=directory)
                stack.callback(os.close, directory)
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise DocumentInputError("Source must be a regular file without hard links.")
            if info.st_size > MAX_SOURCE_BYTES:
                raise DocumentInputError("Source exceeds the 1 MiB byte limit.")
            with open(fd, "rb", closefd=False) as stream:
                data = stream.read(MAX_SOURCE_BYTES + 1)
    except OSError:
        raise DocumentInputError("Source could not be opened under the approved corpus root.") from None
    if len(data) > MAX_SOURCE_BYTES:
        raise DocumentInputError("Source exceeds the 1 MiB byte limit.")
    return data


@dataclass(frozen=True)
class Section:
    start: int
    end: int
    headings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedDocument:
    title: str
    text: str
    sections: tuple[Section, ...]


class DocumentParser(Protocol):
    version: str

    def parse(self, source: PurePosixPath, data: bytes) -> ParsedDocument: ...


class TextMarkdownParser:
    version = "text-markdown-v1"

    def parse(self, source: PurePosixPath, data: bytes) -> ParsedDocument:
        source = source_path(source.as_posix())
        if len(data) > MAX_SOURCE_BYTES:
            raise DocumentInputError("Source exceeds the 1 MiB byte limit.")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DocumentInputError("Source must be valid UTF-8.") from None
        if "\x00" in text:
            raise DocumentInputError("Binary content is not supported.")
        if source.suffix.lower() == ".txt":
            return ParsedDocument(source.stem[:160], text, (Section(0, len(text)),))

        sections: list[Section] = []
        headings: dict[int, str] = {}
        title = None
        fence = ""
        start = 0
        for match in re.finditer(r"[^\r\n]+", text):
            line = match[0]
            marker = _FENCE.match(line)
            if fence:
                if marker and marker[1].startswith(fence) and not marker[2].strip():
                    fence = ""
                continue
            if marker:
                fence = marker[1]
                continue
            heading = _HEADING.fullmatch(line)
            if not heading:
                continue
            offset = match.start()
            if offset > start:
                sections.append(Section(start, offset, tuple(headings.values())))
            level = len(heading[1])
            label = re.sub(r"(?:^|[ \t]+)#+[ \t]*$", "", heading[2] or "").strip()[:160]
            headings = {depth: name for depth, name in headings.items() if depth < level}
            if label:
                headings[level] = label
                if title is None and level == 1:
                    title = label
            start = offset
        sections.append(Section(start, len(text), tuple(headings.values())))
        return ParsedDocument(title or source.stem[:160], text, tuple(sections))


@dataclass(frozen=True)
class ChunkPolicy:
    size: int = 1000
    overlap: int = 100

    def __post_init__(self) -> None:
        if type(self.size) is not int or not 1 <= self.size <= 3000:
            raise DocumentInputError("Chunk size must be between 1 and 3000 characters.")
        if type(self.overlap) is not int or not 0 <= self.overlap < self.size:
            raise DocumentInputError("Chunk overlap must be nonnegative and smaller than its size.")


@dataclass(frozen=True)
class Passage:
    text: str
    headings: tuple[str, ...]
    start: int
    end: int
    start_line: int
    end_line: int


def chunk_document(document: ParsedDocument, policy: ChunkPolicy) -> tuple[Passage, ...]:
    text = document.text
    line_ends = [match.end() for match in _NEWLINE.finditer(text)]
    chunks: list[Passage] = []
    windows = 0
    for section in document.sections:
        if not text[section.start:section.end].strip():
            continue
        cursor = section.start
        covered = cursor
        while cursor < section.end:
            windows += 1
            if windows > MAX_CHUNKS:
                raise DocumentInputError("Source exceeds the 1024-chunk limit.")
            end = min(cursor + policy.size, section.end)
            if end < section.end:
                # Prefer paragraph boundaries, but require progress beyond the overlap.
                floor = max(covered + 1, cursor + policy.overlap + 1, cursor + policy.size // 2)
                window = text[cursor:end]
                offsets = [cursor + match.end() for match in _PARAGRAPH.finditer(window)]
                paragraph_end = max((offset for offset in offsets if offset >= floor), default=0)
                if paragraph_end:
                    end = paragraph_end
                else:
                    space = next(
                        (offset for offset in range(end, floor - 1, -1) if text[offset - 1].isspace()),
                        0,
                    )
                    end = space or end
            passage = text[cursor:end]
            if text[covered:end].strip():
                chunks.append(Passage(
                    passage, section.headings, cursor, end,
                    bisect_right(line_ends, cursor) + 1, bisect_left(line_ends, end) + 1,
                ))
            if end == section.end:
                break
            covered = end
            cursor = end - policy.overlap
    return tuple(chunks)
