import os
import shutil
import stat
import tempfile
from typing import Callable, List


class TransactionError(Exception):
    """Raised when a transaction fails verification or commit."""
    pass


class Transaction:
    def __init__(self, *, tmp_suffix=".dl.tmp", prev_suffix=".prev"):
        self.tmp_suffix = tmp_suffix
        self.prev_suffix = prev_suffix
        # stage() pins each file to one absolute path. Every record below holds pinned paths, so a later
        # chdir or a second spelling changes nothing; what callers get to read is their own spelling.
        self._spelling = {}  # path -> how the caller spelled it when it was last staged
        self._staged = {}  # path -> tmp_path
        self._committed = []  # list of paths that have been committed
        self._existed = {}  # path -> whether it existed just before its latest commit
        self._scratch = []  # copies made by _copy_beside that are not in place yet
        self._incomplete_commit = (None, "")  # commit()'s error if its rollback was incomplete, cause
        self._rolled_back = False

    def stage(self, path: str, content: str) -> None:
        """Stage a file for commit. Writes content to path + tmp_suffix."""
        # Ensure parent directory exists
        parent_dir = os.path.dirname(path)
        if parent_dir and not os.path.exists(parent_dir):
            raise TransactionError(f"Parent directory does not exist: {parent_dir}")
        
        # Each file needs its path, tmp name and .prev name for itself: with "a" and "a.dl.tmp" in one
        # transaction, staging or cleaning up the first would overwrite or remove the second.
        pinned = self._pin(path)
        own = self._names(pinned)
        for other in [*self._staged, *self._committed]:
            if other != pinned and own & self._names(other):
                raise TransactionError(f"Cannot stage {path}: {self._spelling[other]} is in this transaction, "
                                       "and the two share a path, a tmp name or a .prev name")
        
        tmp_path = pinned + self.tmp_suffix
        with open(tmp_path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        self._staged[pinned] = tmp_path
        self._spelling[pinned] = path

    @staticmethod
    def _pin(path: str) -> str:
        """The real directory of path, as seen now, and its last name as given."""
        return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))

    def _names(self, pinned: str) -> set:
        return {pinned, pinned + self.tmp_suffix, pinned + self.prev_suffix}

    def verify(self, path: str, validator: Callable[[str], bool | str]) -> None:
        """Verify the staged content of a file using the provided validator."""
        # The file that path names now, else the one staged file that was spelled this way before a chdir.
        pinned = self._pin(path)
        found = [pinned] if pinned in self._staged else [p for p in self._staged if self._spelling[p] == path]
        if len(found) != 1:
            raise TransactionError(f"Cannot verify unstaged path: {path}")
        
        tmp_path = self._staged[found[0]]
        with open(tmp_path, "r", encoding="utf-8", newline="") as f:
            content = f.read()
        
        try:
            result = validator(content)
        except Exception as e:
            raise TransactionError(f"Validator for {path} raised exception: {e}")
        
        if result is False or (isinstance(result, str) and result):
            reason = result if isinstance(result, str) else "validation failed"
            raise TransactionError(f"Verification failed for {path}: {reason}")

    def commit(self) -> List[str]:
        """Commit all staged files. Returns list of committed paths in sorted order.

        A .prev holds the state just before the latest commit of its path. What it held before that is
        replaced by the commit, and a later rollback does not bring it back.
        """
        if self._rolled_back:
            raise TransactionError("Cannot commit after rollback")
        
        # Sort paths for deterministic ordering
        sorted_paths = sorted(self._staged, key=lambda path: (self._spelling[path], path))
        
        try:
            # Snapshot live files to .prev and replace with staged content
            for path in sorted_paths:
                tmp_path = self._staged[path]
                
                # Snapshot the live file if it exists
                existed = os.path.exists(path)
                snapshot = None
                if existed:
                    prev_path = path + self.prev_suffix
                    if path in self._committed:
                        # Rollback still needs the .prev and record of the commit that landed.
                        snapshot = self._copy_beside(path, path)
                    else:
                        shutil.copy2(path, prev_path)
                    # os.replace hands the live path the TMP's mode; keep the target's bits.
                    os.chmod(tmp_path, stat.S_IMODE(os.stat(path).st_mode))
                
                # Atomic replace: move tmp to live
                os.replace(tmp_path, path)
                
                # The new .prev first, then the record: a .prev may be left over from an older
                # transaction, and only the record says whether rollback may use it.
                if snapshot:
                    self._put(snapshot, prev_path)
                self._existed[path] = existed
                self._committed.append(path)
            
            # Clear staged files after successful commit
            self._staged.clear()
            return [self._spelling[path] for path in sorted_paths]
            
        except Exception as e:
            # Roll back any already committed files on failure
            try:
                self.rollback()
            except TransactionError as incomplete:
                error = TransactionError(f"Commit failed: {e}. {incomplete}")
                self._incomplete_commit = (error, f"Commit failed: {e}")
                raise error from e
            raise TransactionError(f"Commit failed: {e}")

    def rollback(self) -> List[str]:
        """Return committed files to their state before the commit; remove staged tmp files.

        Every path is tried. If any fails, TransactionError names those left, and another call
        retries only them.
        """
        self._rolled_back = True
        restored_paths = []
        problems = []
        first_error = None
        
        # A path committed twice is listed twice; it is returned once.
        for path in list(dict.fromkeys(self._committed)):
            try:
                self._restore(path)
            except Exception as e:
                problems.append(f"{self._spelling[path]} was not returned to its earlier state: {e}")
                first_error = first_error or e
            else:
                restored_paths.append(self._spelling[path])
                self._committed = [p for p in self._committed if p != path]
        
        tmp_error = self._remove_tmps(problems)
        if problems:
            raise TransactionError("Rollback incomplete: " + "; ".join(problems)) from first_error or tmp_error
        return restored_paths

    def _remove_tmps(self, problems: List[str]) -> Exception | None:
        """Remove all tmp files, and any copy that did not get into place. Returns the first error."""
        first_error = None
        shown = {tmp: f"{self._spelling[path]}{self.tmp_suffix}" for path, tmp in self._staged.items()}
        for tmp_path in [*self._staged.values(), *self._scratch]:
            try:
                self._remove(tmp_path)
            except Exception as e:
                problems.append(f"{shown.get(tmp_path, tmp_path)} was not removed: {e}")
                first_error = first_error or e
            else:
                self._staged = {p: t for p, t in self._staged.items() if t != tmp_path}
                self._scratch = [t for t in self._scratch if t != tmp_path]
        return first_error

    def _restore(self, path: str) -> None:
        """Return one committed path to its state before its latest commit."""
        if not self._existed[path]:
            self._remove(path)
            return
        
        # Copy .prev beside the live path, then replace: live is never written in place.
        # A missing .prev raises here; it does not mean the file never existed.
        self._put(self._copy_beside(path + self.prev_suffix, path), path)

    def _copy_beside(self, source: str, target: str) -> str:
        """Copy source to a new file in target's directory. Rollback removes it unless _put is done."""
        fd, scratch = tempfile.mkstemp(
            prefix="artifact_txn.", suffix=self.tmp_suffix, dir=os.path.dirname(target))
        self._scratch.append(scratch)
        os.close(fd)
        shutil.copy2(source, scratch)
        return scratch

    def _put(self, scratch: str, target: str) -> None:
        os.replace(scratch, target)
        self._scratch.remove(scratch)

    @staticmethod
    def _remove(path: str) -> None:
        """Only "not found" means absent; a path that cannot be looked up is an error."""
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

    def __enter__(self) -> "Transaction":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        # Rollback if an exception is propagating OR if commit was never called. Otherwise the commits
        # stay, and only a file staged after the last of them is left to remove.
        if exc_type is not None or not self._committed:
            commit_error, commit_failure = self._incomplete_commit
            try:
                self.rollback()
            except TransactionError as incomplete:
                if exc is None:
                    raise
                if not isinstance(exc, Exception):
                    # KeyboardInterrupt and SystemExit leave as they are.
                    exc.add_note(str(incomplete))
                elif exc is commit_error:
                    exc.args = (f"{commit_failure}. {incomplete}",)
                else:
                    # Name both: the paths left behind, and the error that was propagating.
                    raise TransactionError(f"{exc!r}. {incomplete}") from exc
            else:
                if exc is not None and exc is commit_error:
                    # commit()'s own rollback left paths behind; this one returned them.
                    exc.args = (commit_failure,)
        else:
            problems = []
            first_error = self._remove_tmps(problems)
            if problems:
                raise TransactionError("Cleanup incomplete: " + "; ".join(problems)) from first_error
        return False  # Never swallow exceptions
