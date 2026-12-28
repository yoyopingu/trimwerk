"""
Putting a finished file where the operator asked for it.

Writers stage their output beside the destination and rename it into place, so
a failure part way through leaves the previous file alone. The staging file
comes from mkstemp, which makes it readable by its owner only. That is right
while it is private and wrong once it is the document: a file saved with
Ctrl+S on the shop's shared folder became unreadable to every colleague.
"""
import os
import time

from tools.i18n import tr
from tools.render import document_cache
from tools.system import WINDOWS

# Read once at import. There is no call that only reads it, and setting it from
# a worker would change the mode of whatever another thread creates meanwhile.
_UMASK = os.umask(0o077)
os.umask(_UMASK)


def let_go(path):
    """Close `path` where Trimwerk has it open itself, so that it can be deleted.

    Only Windows minds. Call it without holding a lock of your own: closing
    waits for the page that is being drawn.
    """
    if WINDOWS:
        document_cache.release(path)


def publish_staged(staged, destination):
    """Rename `staged` over `destination` with the access a document has.

    A replaced file keeps its own permissions; a new one gets what an ordinary
    save would have given it.
    """
    try:
        mode = os.stat(destination).st_mode & 0o777
    except OSError:
        mode = 0o666 & ~_UMASK
    try:
        os.chmod(staged, mode)
    except OSError:
        pass   # FAT sticks and some network mounts have no modes to set
    replace_file(staged, destination)


def replace_file(staged, destination):
    """os.replace, also over a document that is open in Trimwerk.

    Windows refuses to replace a file anybody has open, and the viewer keeps
    the documents it shows open for speed. Ours are closed first; a page being
    drawn at this moment closes its document when it is done, and a virus
    scanner lets go of a new file after a moment, so a refusal is not final.
    """
    if not WINDOWS:
        os.replace(staged, destination)
        return
    for last in (False,) * 30 + (True,):
        let_go(destination)
        try:
            os.replace(staged, destination)
            return
        except PermissionError as exc:
            if last:
                raise PermissionError(tr(
                    "Die Datei ist in einem anderen Programm geöffnet oder "
                    "schreibgeschützt: {p0}").format(p0=destination)) from exc
            time.sleep(0.1)
