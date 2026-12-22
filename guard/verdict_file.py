"""The guard's half of the verdict file; `run_guard_step --verdict` in run_guards.sh is the other.

For an enrolled step the runner puts the path of a file that does not exist yet in
GUARD_VERDICT_FILE and reads the file after the step ends. An enrolled guard claims the variable
before it does anything else, so that no child it starts can answer in its place, and states its
result last:

    if __name__ == "__main__":
        verdict = claim()
        raise SystemExit(state(verdict, main()))

The variable is gone from the moment the guard's own code claims it, not before. A Python startup
hook (sitecustomize, or a .pth file) runs earlier, and a child that it starts inherits the path.
If that child writes the file first, the guard's own statement fails, and the step ends UNMEASURED,
or as a false violation if the child wrote 1.

Run by hand there is no variable: claim() returns None and state() only returns the status.
"""
import os

VARIABLE = "GUARD_VERDICT_FILE"


def claim():
    """Take the path out of the environment. Returns None when the runner set none."""
    return os.environ.pop(VARIABLE, None)


def state(path, status):
    """Write `status` to the file once and return it. With no path, only return it."""
    if path is None:
        return status
    if type(status) is not int or status not in (0, 1, 2):
        raise ValueError("a verdict is 0, 1 or 2, not %r" % (status,))
    with open(path, "x", encoding="ascii", newline="") as fh:
        fh.write("%d\n" % status)
    return status
