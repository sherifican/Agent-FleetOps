import os
import shutil
import stat
from typing import Callable, List


class TransactionError(Exception):
    """Raised when a transaction fails verification or commit."""
    pass


class Transaction:
    def __init__(self, *, tmp_suffix=".dl.tmp", prev_suffix=".prev"):
        self.tmp_suffix = tmp_suffix
        self.prev_suffix = prev_suffix
        self._staged = {}  # path -> tmp_path
        self._committed = []  # list of paths that have been committed
        self._existed = {}  # path -> whether it existed just before its latest commit
        self._rolled_back = False

    def stage(self, path: str, content: str) -> None:
        """Stage a file for commit. Writes content to path + tmp_suffix."""
        # Ensure parent directory exists
        parent_dir = os.path.dirname(path)
        if parent_dir and not os.path.exists(parent_dir):
            raise TransactionError(f"Parent directory does not exist: {parent_dir}")
        
        tmp_path = path + self.tmp_suffix
        with open(tmp_path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        self._staged[path] = tmp_path

    def verify(self, path: str, validator: Callable[[str], bool | str]) -> None:
        """Verify the staged content of a file using the provided validator."""
        if path not in self._staged:
            raise TransactionError(f"Cannot verify unstaged path: {path}")
        
        tmp_path = self._staged[path]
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
        """Commit all staged files. Returns list of committed paths in sorted order."""
        if self._rolled_back:
            raise TransactionError("Cannot commit after rollback")
        
        # Sort paths for deterministic ordering
        sorted_paths = sorted(self._staged.keys())
        
        try:
            # Snapshot live files to .prev and replace with staged content
            for path in sorted_paths:
                tmp_path = self._staged[path]
                
                # Snapshot the live file if it exists
                existed = os.path.exists(path)
                if existed:
                    prev_path = path + self.prev_suffix
                    shutil.copy2(path, prev_path)
                    # os.replace hands the live path the TMP's mode; keep the target's bits.
                    os.chmod(tmp_path, stat.S_IMODE(os.stat(path).st_mode))
                
                # Recorded here, because a .prev may be left over from an older transaction.
                self._existed[path] = existed
                
                # Atomic replace: move tmp to live
                os.replace(tmp_path, path)
                self._committed.append(path)
            
            # Clear staged files after successful commit
            self._staged.clear()
            return sorted_paths
            
        except Exception as e:
            # Roll back any already committed files on failure
            try:
                self.rollback()
            except TransactionError as incomplete:
                raise TransactionError(f"Commit failed: {e}. {incomplete}") from e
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
                problems.append(f"{path} was not returned to its earlier state: {e}")
                first_error = first_error or e
            else:
                restored_paths.append(path)
                self._committed = [p for p in self._committed if p != path]
        
        # Remove all tmp files
        for path, tmp_path in list(self._staged.items()):
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception as e:
                problems.append(f"{tmp_path} was not removed: {e}")
                first_error = first_error or e
            else:
                del self._staged[path]
        
        if problems:
            raise TransactionError("Rollback incomplete: " + "; ".join(problems)) from first_error
        return restored_paths

    def _restore(self, path: str) -> None:
        """Return one committed path to its state before its latest commit."""
        if not self._existed[path]:
            if os.path.exists(path):
                os.remove(path)
            return
        
        # Copy .prev beside the live path, then replace: live is never written in place.
        # A missing .prev raises here; it does not mean the file never existed.
        restore_tmp = path + self.tmp_suffix
        try:
            shutil.copy2(path + self.prev_suffix, restore_tmp)
            os.replace(restore_tmp, path)
        finally:
            if os.path.exists(restore_tmp):
                os.remove(restore_tmp)

    def __enter__(self) -> "Transaction":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        # Rollback if an exception is propagating OR if commit was never called
        if exc_type is not None or not self._committed:
            try:
                self.rollback()
            except TransactionError as incomplete:
                if exc is None:
                    raise
                # Name both: the paths left behind, and the error that was propagating.
                raise TransactionError(f"{exc!r}. {incomplete}") from exc
        return False  # Never swallow exceptions
