"""Build-time only. Pin model revision, variant, byte length and digest."""
import hashlib
from pathlib import Path
import platform
import sys
import time
from urllib.request import urlopen

REPO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
TOKENIZER = ("tokenizer.json", 9081518, "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8")
ARM = ("onnx/model_qint8_arm64.onnx", 118412398, "783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672")
X86 = ("onnx/model_quint8_avx2.onnx", 118453870, "98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f")


def download(destination, source):
    path, size, expected = source
    if destination.exists() and hashlib.file_digest(destination.open("rb"), "sha256").hexdigest() == expected:
        return
    for attempt in range(3):
        part = destination.with_suffix(".partial")
        try:
            digest = hashlib.sha256()
            url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{path}"
            with urlopen(url, timeout=120) as response, part.open("wb") as output:
                while block := response.read(1024 * 1024):
                    if output.tell() + len(block) > size:
                        raise ValueError("Model size mismatch")
                    output.write(block)
                    digest.update(block)
            if part.stat().st_size != size or digest.hexdigest() != expected:
                raise ValueError("Model checksum mismatch")
            part.replace(destination)
            return
        except OSError:
            if attempt == 2:
                raise RuntimeError(f"Failed to download {path}") from None
            time.sleep(2 ** attempt)
        finally:
            part.unlink(missing_ok=True)


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(exist_ok=True, parents=True)
    download(target / "tokenizer.json", TOKENIZER)
    download(target / "model.onnx", ARM if platform.machine() in ("aarch64", "arm64") else X86)
