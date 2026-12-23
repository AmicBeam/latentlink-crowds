"""Exercise only SDK initialization against a clean local Codex App Server."""
from pathlib import Path
import os
import shutil
import tempfile


def main() -> None:
    binary = shutil.which("codex")
    if binary is None:
        raise RuntimeError("Missing local Codex CLI")
    with tempfile.TemporaryDirectory() as d:
        home = Path(d) / "codex-home"
        home.mkdir()
        # The SDK normally copies the caller's full environment into the child.
        os.environ.clear()
        os.environ.update(HOME=d, CODEX_HOME=str(home), PATH="/usr/bin:/bin")
        from openai_codex import Codex, CodexConfig

        with Codex(CodexConfig(codex_bin=binary, cwd=d)) as client:
            if not client.metadata:
                raise RuntimeError("No server metadata")
            print("OK: SDK initialized local App Server, no thread or model turn started")


if __name__ == "__main__":
    main()
