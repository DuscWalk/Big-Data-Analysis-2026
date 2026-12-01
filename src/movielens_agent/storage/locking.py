"""Nonblocking process locks on Windows and POSIX."""
import os


def exclusive_lock(stream):
    if os.name == "nt":
        import msvcrt
        stream.seek(0)
        if os.fstat(stream.fileno()).st_size == 0:
            stream.write("0")
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise BlockingIOError("Process lock is held.") from error
    else:
        import fcntl
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
