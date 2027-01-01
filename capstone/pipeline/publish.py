"""Swap checked files into the live folders: all of them, or none."""
import fcntl
import os
import shutil
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def publish_lock(home):
    """One publish at a time: wait for the other one to finish. Take it before the last checks, not only for the swap."""
    # The lock is on the folder itself, so there is no lock file to clean up. The system drops it if the process dies.
    folder = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        yield
    finally:
        os.close(folder)   # also releases the lock


def publish_files(staged, live, names):
    """Copy `names` (paths inside both folders) from staged to live. If a file fails, try to put every live file back.

    Putting back can fail too. Then some live files are new, and the .old copies are still there to restore by hand.
    An error while deleting the .old copies at the end comes after the swap: all the new files are already live.
    """
    staged, live = Path(staged), Path(live)
    # Next to each live file: a .new copy to swap in, and an .old copy to go back to.
    # Same folder means same disk, which is what makes the swap below instant.
    new = {n: (live / n).with_name(Path(n).name + '.new') for n in names}
    old = {n: (live / n).with_name(Path(n).name + '.old') for n in names}
    # Files we have started to replace, so we know what to undo.
    touched = []
    try:
        for n in names:   # the slow part, while the live files are still untouched
            shutil.copyfile(staged / n, new[n])
            if (live / n).exists():
                shutil.copy2(live / n, old[n])
        # The quick part. os.replace swaps one file in a single step, so no reader ever sees half a file.
        for n in names:
            touched.append(n)
            os.replace(new[n], live / n)
    except BaseException:
        # Something failed: put back every file we touched, then report the original error.
        for n in touched:
            if old[n].exists():
                os.replace(old[n], live / n)
            else:   # there was no live file before, so undoing means removing the new one
                (live / n).unlink(missing_ok=True)
        remove([*new.values(), *old.values()])   # not reached if restoring fails, so the .old copies survive
        raise
    # Everything is live, so the .old copies are no longer needed.
    remove(old.values())


# Delete files, ignoring any that are already gone.
def remove(paths):
    for path in paths:
        path.unlink(missing_ok=True)
