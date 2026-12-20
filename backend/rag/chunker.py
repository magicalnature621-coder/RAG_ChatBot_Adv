"""Keep paragraphs, table rows and short headings with their content."""

import re
import hashlib


class DocumentChunker:
    def __init__(self, chunk_size_words=145, chunk_overlap_words=16):
        self.size = chunk_size_words
        self.overlap = chunk_overlap_words
        if not 0 <= self.overlap < self.size:
            raise ValueError("Invalid overlap")

    def chunk_document(self, doc_id, title, text, source_url):
        groups = []
        current = ""
        section = ""

        def flush():
            nonlocal current
            if current:
                groups.append((section, current))
            current = ""

        for line in text.splitlines():
            line = " ".join(line.split())
            if not line:
                continue
            if len(line.split()) <= 6 and not re.search(r"[\d.|:!?]", line):
                flush()
                section = line
                current = line
                continue
            if "|" in line:
                flush()
            for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
                words = sentence.split()
                if len(current.split()) + len(words) > self.size:
                    flush()
                while len(words) > self.size:
                    groups.append((section, " ".join(words[: self.size])))
                    words = words[self.size - self.overlap :]
                current = (current + " " + " ".join(words)).strip()
            if "|" in line:
                flush()
        flush()
        out = []
        seen = set()
        for heading, body in groups:
            if len(body) < 20 or body in seen:
                continue
            seen.add(body)
            fingerprint = hashlib.sha256((source_url + body).encode()).hexdigest()[:20]
            out.append(
                dict(
                    doc_id=doc_id,
                    source_url=source_url,
                    title=title,
                    section=heading,
                    chunk_id=fingerprint,
                    chunk_index=len(out),
                    text=body,
                )
            )
        return out
