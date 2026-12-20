"""Offline parser, chunking, and source-boundary tests."""

import os
import unittest
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from claw_retrieval.documents import (
    MAX_SOURCE_BYTES,
    ChunkPolicy,
    DocumentInputError,
    TextMarkdownParser,
    chunk_document,
    read_source,
    source_path,
)


class DocumentTests(unittest.TestCase):
    def test_markdown_heading_path_and_exact_locator(self) -> None:
        data = b"\xef\xbb\xbf# Field guide\r\n\r\n## Routes\r\n\r\nUse the red trail.\r\n```\r\n# example\r\n```\r\n"
        parsed = TextMarkdownParser().parse(PurePosixPath("guide.md"), data)
        passages = chunk_document(parsed, ChunkPolicy(120, 0))
        self.assertEqual(parsed.title, "Field guide")
        self.assertEqual(len(passages), 2)
        self.assertEqual(passages[1].headings, ("Field guide", "Routes"))
        self.assertEqual((passages[1].start_line, passages[1].end_line), (3, 8))
        for passage in passages:
            self.assertEqual(passage.text, data.decode("utf-8-sig")[passage.start:passage.end])

    def test_paragraph_preference_configurable_overlap_and_long_word(self) -> None:
        text = "First block.\n\nSecond block.\n\n" + "é" * 49
        parsed = TextMarkdownParser().parse(PurePosixPath("notes.txt"), text.encode())
        self.assertEqual(parsed.title, "notes")
        for overlap in (0, 5):
            with self.subTest(overlap=overlap):
                passages = chunk_document(parsed, ChunkPolicy(22, overlap))
                self.assertEqual(passages[0].text, "First block.\n\n")
                self.assertEqual(passages[-1].end, len(text))
                for passage in passages:
                    self.assertLessEqual(len(passage.text), 22)
                    self.assertEqual(passage.text, text[passage.start:passage.end])
                for left, right in zip(passages, passages[1:]):
                    self.assertEqual(left.end - right.start, overlap)

    def test_oversized_invalid_empty_and_unsupported(self) -> None:
        parser = TextMarkdownParser()
        path = PurePosixPath("fixture.txt")
        self.assertEqual(chunk_document(parser.parse(path, b"\n \t"), ChunkPolicy()), ())
        with self.assertRaisesRegex(DocumentInputError, "1 MiB"):
            parser.parse(path, b"x" * (MAX_SOURCE_BYTES + 1))
        with self.assertRaisesRegex(DocumentInputError, "UTF-8"):
            parser.parse(path, b"\xff")
        with self.assertRaisesRegex(DocumentInputError, "Binary"):
            parser.parse(path, b"\x00abc")
        with self.assertRaisesRegex(DocumentInputError, "1024-chunk"):
            chunk_document(parser.parse(path, b"x" * 1025), ChunkPolicy(1, 0))
        with self.assertRaises(DocumentInputError):
            parser.parse(PurePosixPath("example.pdf"), b"synthetic")
        for size, overlap in [(0, 0), (12, 12), (True, 0), (20, -1), (3001, 0)]:
            with self.subTest(size=size, overlap=overlap), self.assertRaises(DocumentInputError):
                ChunkPolicy(size, overlap)

    def test_approved_root_rejects_unsafe_names_and_file_types(self) -> None:
        for name in (
            "/document.txt", "../outside.txt", "sub/../a.txt", "./a.txt", "x//a.txt",
            "sub\\a.txt", "C:/file.txt", "sub/.env.txt", "sub/.hidden/a.txt",
            "secrets/a.txt", "api_key.txt", "credentials.md", "key.pem.txt", "report.pdf",
        ):
            with self.subTest(name=name), self.assertRaises(DocumentInputError):
                source_path(name)
        with TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "corpus"
            root.mkdir()
            (root / "allowed.txt").write_bytes(b"public fixture")
            outside = base / "outside.txt"
            outside.touch()
            self.assertEqual(read_source(root, source_path("allowed.txt")), b"public fixture")
            (root / "file.txt").symlink_to(outside)
            (root / "link").symlink_to(base, target_is_directory=True)
            os.link(outside, root / "hard.txt")
            os.mkfifo(root / "pipe.txt")
            for name in ("file.txt", "link/outside.txt", "hard.txt", "pipe.txt", "missing.txt"):
                with self.subTest(name=name), self.assertRaises(DocumentInputError):
                    read_source(root, source_path(name))
