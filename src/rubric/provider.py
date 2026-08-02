"""Safe command/JSON provider boundary for rule authoring."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Protocol

from rubric.errors import ProviderError
from rubric.models import ProviderConfig

MAX_PROVIDER_INPUT_BYTES = 256 * 1024
MAX_PROVIDER_OUTPUT_BYTES = 1024 * 1024
MAX_PROVIDER_STDERR_BYTES = 64 * 1024


class Provider(Protocol):
    """Provider-neutral compile-time proposal boundary."""

    name: str

    def invoke(self, request: dict[str, Any]) -> dict[str, Any]:
        """Return one normalized proposal response for a bounded request."""


class CommandProvider:
    """Invoke an explicit argv without a shell, with bounded JSON I/O."""

    def __init__(self, config: ProviderConfig, *, cwd: Path) -> None:
        self.config = config
        self.cwd = cwd
        self.name = config.name

    @staticmethod
    def _kill(process: subprocess.Popen[bytes]) -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (AttributeError, OSError):
            process.kill()

    def invoke(self, request: dict[str, Any]) -> dict[str, Any]:
        encoded = (json.dumps(request, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        if len(encoded) > MAX_PROVIDER_INPUT_BYTES:
            raise ProviderError(
                f"provider input exceeds the {MAX_PROVIDER_INPUT_BYTES}-byte safety limit"
            )
        try:
            process = subprocess.Popen(
                list(self.config.argv),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=self.cwd,
                shell=False,
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            raise ProviderError(f"provider executable not found: {self.config.argv[0]}") from exc
        except OSError as exc:
            raise ProviderError(f"failed to start provider: {exc}") from exc

        oversized: list[str] = []
        oversized_lock = threading.Lock()

        def bounded_read(stream: Any, limit: int, label: str) -> bytes:
            data = stream.read(limit + 1)
            if len(data) > limit:
                with oversized_lock:
                    oversized.append(label)
                self._kill(process)
                return data[:limit]
            return data

        assert process.stdin is not None
        assert process.stdout is not None
        assert process.stderr is not None

        def write_input() -> None:
            try:
                process.stdin.write(encoded)
                process.stdin.close()
            except OSError:
                pass

        with ThreadPoolExecutor(max_workers=3) as executor:
            stdout_future = executor.submit(
                bounded_read, process.stdout, MAX_PROVIDER_OUTPUT_BYTES, "stdout"
            )
            stderr_future = executor.submit(
                bounded_read, process.stderr, MAX_PROVIDER_STDERR_BYTES, "stderr"
            )
            stdin_future = executor.submit(write_input)
            try:
                process.wait(timeout=self.config.timeout_seconds)
            except subprocess.TimeoutExpired as exc:
                self._kill(process)
                process.wait()
                stdin_future.result()
                stdout_future.result()
                stderr_future.result()
                raise ProviderError(
                    f"provider timed out after {self.config.timeout_seconds:g} seconds"
                ) from exc
            stdin_future.result()
            stdout = stdout_future.result()
            stderr_future.result()  # Deliberately never render provider stderr; it may contain secrets.

        if oversized:
            label = sorted(set(oversized))[0]
            limit = MAX_PROVIDER_OUTPUT_BYTES if label == "stdout" else MAX_PROVIDER_STDERR_BYTES
            raise ProviderError(f"provider {label} exceeds the {limit}-byte safety limit")
        if process.returncode != 0:
            raise ProviderError(f"provider exited with status {process.returncode}")
        try:
            document = json.loads(stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderError("provider returned invalid JSON") from exc
        if not isinstance(document, dict):
            raise ProviderError("provider response must be a JSON object")
        return document
