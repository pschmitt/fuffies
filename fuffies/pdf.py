"""One PDF file of somebody else, read in a process of its own.

`python -m fuffies.pdf text` prints its text as JSON, `python -m fuffies.pdf 2` the second page as a picture.
A file that makes the library crash or work for ever takes nothing else with it.
"""

import io
import json
import resource
import subprocess
import sys

PAGES = 12  # are read for their text
WIDTH, TALLEST = 1500, 6000  # of a picture
SECONDS = 20
MEMORY = 1536 * 1024 * 1024


class Unreadable(Exception):
    """It is no PDF, damaged or protected by a password."""


def _run(content, what):
    try:
        done = subprocess.run([sys.executable, "-m", "fuffies.pdf", what], input=content, check=False,  # noqa: S603
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2 * SECONDS)
    except subprocess.TimeoutExpired:
        raise Unreadable from None
    if done.returncode or not done.stdout:
        raise Unreadable
    return done.stdout


def text_of(content):
    """(text of the first pages, number of pages)"""
    found = json.loads(_run(content, "text"))
    return found["text"], found["pages"]


def picture_of(content, number):
    """A page as WebP, None if there is no such page."""
    picture = _run(content, str(int(number)))
    return None if picture == b"none" else picture


def main(what):
    resource.setrlimit(resource.RLIMIT_CPU, (SECONDS, SECONDS))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    import pypdfium2
    document = pypdfium2.PdfDocument(sys.stdin.buffer.read())
    if what == "text":
        text = "\n".join(document[n].get_textpage().get_text_range() for n in range(min(len(document), PAGES)))
        sys.stdout.write(json.dumps({"pages": len(document), "text": text}))
        return
    if not 1 <= int(what) <= len(document):
        sys.stdout.write("none")
        return
    page, out = document[int(what) - 1], io.BytesIO()
    width, height = page.get_size()
    picture = page.render(scale=min(WIDTH / max(width, 1), TALLEST / max(height, 1))).to_pil().convert("RGB")
    picture.save(out, "WEBP", quality=85)
    sys.stdout.buffer.write(out.getvalue())


if __name__ == "__main__":
    main(sys.argv[1])
