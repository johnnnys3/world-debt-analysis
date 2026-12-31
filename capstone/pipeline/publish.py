"""Swap checked files into the live folders: all of them, or none."""
import os
import shutil
from pathlib import Path


def publish_files(staged, live, names):
    staged, live = Path(staged), Path(live)
    new = {n: (live / n).with_name(Path(n).name + '.new') for n in names}
    old = {n: (live / n).with_name(Path(n).name + '.old') for n in names}
    touched = []
    try:
        for n in names:   # the slow part, while the live files are still untouched
            shutil.copyfile(staged / n, new[n])
            if (live / n).exists():
                shutil.copy2(live / n, old[n])
        for n in names:
            touched.append(n)
            os.replace(new[n], live / n)
    except BaseException:
        for n in touched:
            if old[n].exists():
                os.replace(old[n], live / n)
            else:
                (live / n).unlink(missing_ok=True)
        remove([*new.values(), *old.values()])   # not reached if restoring fails, so the .old copies survive
        raise
    remove(old.values())


def remove(paths):
    for path in paths:
        path.unlink(missing_ok=True)
