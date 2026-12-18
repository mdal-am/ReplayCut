"""Local dialogue classification and audio event recognition."""

import hashlib
import os
import shutil
import threading
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from .config import MODELS

MODEL_FILES = {
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "onnx/model_quantized.onnx": "1dc36bc1f41b1d1da9e8f28f69f8dc6fa316410b2cde057756ddfb7083a48021",
}
HYPOTHESES = {
    "Emotion": "Someone expresses strong feelings about something personally important.",
    "Humor": "Someone tells a joke or describes a funny situation.",
    "Surprise": "Something happens that the speaker did not expect.",
    "Debate": "The speaker disagrees with someone else's opinion.",
    "Story": "The speaker tells a story about something that happened to them.",
    "Gameplay": "A player wins or loses a difficult game.",
    "Reaction": "Someone reacts excitedly to something that just happened.",
}
_lock = threading.Lock()
_loaded = None
_audio = None
_expression = None
_vision_lock = threading.Lock()


def model_file(repo, remote, digest, folder=None):
    if folder is None:
        folder = Path(os.getenv("REPLAYCUT_CONTEXT_MODEL", MODELS / "context"))
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / Path(remote).name
    if not target.exists():
        partial = target.with_suffix(".partial")
        url = (
            f"{repo}/{remote}"
            if repo.startswith("https://")
            else f"https://huggingface.co/{repo}/resolve/main/{remote}"
        )
        with urllib.request.urlopen(url, timeout=90) as src, partial.open("wb") as out:
            shutil.copyfileobj(src, out)
        with partial.open("rb") as downloaded:
            checksum = hashlib.file_digest(downloaded, "sha256").hexdigest()
        if checksum != digest:
            raise RuntimeError(f"Downloaded model checksum mismatch for {remote}.")
        os.replace(partial, target)
    return target


def speech_model(quality):
    override = os.getenv("REPLAYCUT_MODEL")
    if override:
        return override
    size = "tiny" if quality == "fast" else "base"
    folder = MODELS / size
    files = {
        "model.bin": "dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1"
        if size == "tiny"
        else "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9",
        "config.json": "a73a28cdfe1c43ccc7202fa333d1f89c202477271407ae9a7f19afa52039cac8"
        if size == "tiny"
        else "56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a",
        "tokenizer.json": "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
        "vocabulary.txt": "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    }
    for name, sha in files.items():
        model_file(f"Systran/faster-whisper-{size}", name, sha, folder)
    return str(folder)


def inference_session(path):
    settings = ort.SessionOptions()
    settings.intra_op_num_threads = 2
    settings.log_severity_level = 3
    return ort.InferenceSession(str(path), settings, providers=["CPUExecutionProvider"])


ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"
LANDMARKS = np.float32(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]]
)
EXPRESSIONS = ("angry", "disgusted", "fearful", "happy", "neutral", "sad", "surprised")


def face_detector():
    with _vision_lock:
        path = model_file(
            ZOO + "/face_detection_yunet",
            "face_detection_yunet_2023mar.onnx",
            "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
        )
    return cv2.FaceDetectorYN.create(str(path), "", (320, 180), 0.82, 0.3, 500)


def visible_expression(frame, detector):
    global _expression
    detector.setInputSize((frame.shape[1], frame.shape[0]))
    _, faces = detector.detect(frame)
    if faces is None:
        return None
    face = max(faces, key=lambda f: f[2] * f[3])
    if face[2] < 24:
        return None
    transform, _ = cv2.estimateAffinePartial2D(face[4:14].reshape(5, 2), LANDMARKS, method=cv2.LMEDS)
    if transform is None:
        return None
    with _vision_lock:
        if _expression is None:
            path = model_file(
                ZOO + "/facial_expression_recognition",
                "facial_expression_recognition_mobilefacenet_2022july.onnx",
                "4f61307602fc089ce20488a31d4e4614e3c9753a7d6c41578c854858b183e1a9",
            )
            _expression = inference_session(path)
    crop = cv2.warpAffine(frame, transform, (112, 112))
    blob = cv2.dnn.blobFromImage(crop, 1 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
    logits = _expression.run(None, {_expression.get_inputs()[0].name: blob})[0].ravel()
    probs = np.exp(logits - logits.max())
    return EXPRESSIONS[int(np.argmax(probs))] if probs.max() / probs.sum() > 0.60 else None


# AudioSet indices in the YAMNet class map distributed with the model.
AUDIO_CLASSES = [
    ([6, 7, 8, 9, 10, 11], "Reaction", "shouting or screaming"),
    ([13, 14, 15, 16, 17, 18], "Humor", "laughter"),
    ([19, 20, 21, 22], "Emotion", "crying or sobbing"),
    ([39], "Surprise", "a gasp"),
    ([58, 61, 62], "Reaction", "cheering or applause"),
    ([498], "Reaction", "a sound effect"),
]


def sound_events(wave, check):
    global _audio
    if len(wave) < 8000:
        return {}
    with _lock:
        if _audio is None:
            path = model_file(
                "audiomagic/yamnet-onnx",
                "yamnet.onnx",
                "d3835ffbbd4a1bb3e777f0ca217b5007907f5171dd5d17c4236b95b2af8f908e",
            )
            _audio = inference_session(path)
    events = {}
    music = None
    for left in range(0, len(wave), 16000 * 12):
        check()
        scores = _audio.run(["output_0"], {"waveform": wave[left : left + 16000 * 12]})[0]
        for i, frame in enumerate(scores):
            second = int(left / 16000 + (i + 1) * 0.48)
            if music is not None and abs(frame[132] - music) > 0.60:
                events.setdefault(second, ("Reaction", "a change in the music"))
            music = float(frame[132])
            for indices, category, label in AUDIO_CLASSES:
                if max(frame[indices]) >= 0.28:
                    events[second] = (category, label)
                    break
    return events


def load():
    global _loaded
    with _lock:
        if _loaded is not None:
            return _loaded
        files = {
            remote: model_file("Xenova/mobilebert-uncased-mnli", remote, digest)
            for remote, digest in MODEL_FILES.items()
        }
        tokenizer = Tokenizer.from_file(str(files["tokenizer.json"]))
        tokenizer.enable_truncation(max_length=220)
        tokenizer.enable_padding()
        session = inference_session(files["onnx/model_quantized.onnx"])
        _loaded = tokenizer, session
        return _loaded


def classify(text):
    tokenizer, session = load()
    batch = tokenizer.encode_batch([(text, h) for h in HYPOTHESES.values()])
    return_fields = {"input_ids": "ids", "attention_mask": "attention_mask", "token_type_ids": "type_ids"}
    inputs = {
        i.name: np.array([getattr(r, return_fields[i.name]) for r in batch], dtype=np.int64)
        for i in session.get_inputs()
    }
    logits = session.run(None, inputs)[0]
    probs = np.exp(logits - logits.max(1, keepdims=True))
    entailment = probs[:, 0] / probs.sum(1)
    best = int(np.argmax(entailment))
    return list(HYPOTHESES)[best], float(entailment[best])
