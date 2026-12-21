"""Own the lifetime of test workers, including their final Windows log handles."""
from contextlib import contextmanager
import os
import tempfile
from unittest.mock import patch


@contextmanager
def library(prefix):
    with tempfile.TemporaryDirectory(prefix=prefix) as tmp, patch.dict(os.environ, SCANFOLIO_HOME=tmp):
        import api
        spawn = api.Popen
        processes = []

        def track(*args, **kwargs):
            process = spawn(*args, **kwargs)
            processes.append(process)
            return process

        with patch.object(api, "Popen", track):
            try:
                yield tmp
            finally:
                for process in processes:
                    process.wait(timeout=90)
