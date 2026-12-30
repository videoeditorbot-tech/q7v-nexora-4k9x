"""Offline test setup: fake secrets, fake Gemini and Telegram, nothing is ever published."""
import array
import glob
import importlib
import math
import os
import sys
import types
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
os.environ.update(TG_BOT_TOKEN="test", GEMINI_API_KEY="test", TG_STATE_CHAT_ID="1", TG_ASSETS_CHAT_ID="2",
                  TG_BACKUP_CHAT_ID="3", MIN_MINUTES="0.3")


def _fake(name, **attrs):
    """Stand in for a library only when it isn't installed."""
    try:
        importlib.import_module(name)
    except ImportError:
        module = sys.modules[name] = types.ModuleType(name)
        module.__dict__.update(attrs)
        parent, _, child = name.rpartition(".")
        if parent:
            setattr(sys.modules[parent], child, module)


class _Error(Exception):
    pass


_fake("google")
_fake("google.genai", Client=object)
_fake("google.auth")
_fake("google.auth.exceptions", RefreshError=type("RefreshError", (_Error,), {}))
_fake("google.oauth2")
_fake("google.oauth2.credentials", Credentials=object)
_fake("googleapiclient")
_fake("googleapiclient.discovery", build=None)
_fake("googleapiclient.errors", HttpError=type("HttpError", (_Error,), {}))
_fake("googleapiclient.http", MediaFileUpload=lambda *a, **k: a)
_fake("tenacity", retry=lambda **k: (lambda f: f), stop_after_attempt=lambda *a: None,
      wait_exponential=lambda **k: None)

# the workflows install Noto Arabic; elsewhere borrow another font that has Arabic letters
_glob = glob.glob
if not _glob("/usr/share/fonts/**/Noto*Arabic*Bold*.ttf", recursive=True):
    glob.glob = lambda p, **k: (_glob("/usr/share/fonts/**/DejaVuSans-Bold.ttf", recursive=True)
                                if "Arabic" in p else _glob(p, **k))


def tone(path: str, seconds: float) -> None:
    rate = 24000
    pcm = array.array("h", (int(9000 * math.sin(i / 9) * (0.3 + 0.7 * ((i // 4000) % 2))) for i in
                            range(int(rate * seconds))))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


class FakeTelegram:
    """Keeps files and pinned memory in a dictionary."""

    def __init__(self):
        self.files, self.pinned, self.messages, self.videos = {}, {}, [], []

    def send_document(self, chat, name, content, caption="", pin=False):
        key = f"file{len(self.files)}"
        self.files[key] = content
        if pin:
            self.pinned[name] = content
        return key

    def download_file_by_id(self, key, dest):
        with open(dest, "wb") as f:
            f.write(self.files[key])
