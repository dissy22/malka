import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(env_extra: dict, cwd: Path) -> str:
    env = os.environ.copy()
    env.update(env_extra)
    code = "from malka.config import APP_DIR; print(APP_DIR)"
    return subprocess.check_output(
        [sys.executable, "-c", code], env=env, cwd=str(cwd), text=True
    ).strip()


class TestAppImageDataDir(unittest.TestCase):
    def test_appimage_stores_malka_next_to_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "Malka-1.0.0-x86_64.AppImage"
            image.write_text("", encoding="utf-8")
            home = root / "home"
            home.mkdir()
            out = _run(
                {
                    "APPIMAGE": str(image),
                    "HOME": str(home),
                    "XDG_DATA_HOME": str(root / "xdg"),
                },
                root,
            )
            self.assertEqual(Path(out), root / ".malka")
            self.assertTrue((root / ".malka").is_dir())

    def test_readonly_location_falls_back_to_xdg(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "Malka-1.0.0-x86_64.AppImage"
            image.write_text("", encoding="utf-8")
            home = root / "home"
            home.mkdir()
            xdg = root / "xdg"
            xdg.mkdir()

            root.chmod(0o500)
            try:
                out = _run(
                    {
                        "APPIMAGE": str(image),
                        "HOME": str(home),
                        "XDG_DATA_HOME": str(xdg),
                    },
                    Path("/"),
                )
            finally:
                root.chmod(0o700)

            self.assertEqual(Path(out), xdg / "malka")
            self.assertTrue((xdg / "malka").is_dir())

    def test_source_checkout_keeps_local_malka(self):
        out = _run({"APPIMAGE": ""}, ROOT)
        self.assertEqual(Path(out), ROOT / ".malka")


if __name__ == "__main__":
    unittest.main()
