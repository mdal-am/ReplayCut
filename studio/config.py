import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = Path(r"E:\POD") if os.name == "nt" and Path("E:/").is_dir() else ROOT / "studio-data"
DATA = Path(os.environ.get("REPLAYCUT_DATA", DEFAULT_DATA)).resolve()
MODELS = Path(os.environ.get("REPLAYCUT_MODELS", DATA / "models")).resolve()
CATEGORIES = ["Reaction", "Humor", "Surprise", "Emotion", "Story", "Debate", "Gameplay"]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: Literal["local", "gemini"] = "local"
    ratio: Literal["9:16", "16:9", "1:1"] = "9:16"
    framing: Literal["track", "fit"] = "fit"
    captions: Literal["studio", "pop", "minimal", "off"] = "studio"
    font: Literal["Arial", "Calibri", "Verdana", "Georgia", "Trebuchet MS"] = "Arial"
    color: str = Field("#ffdb6d", pattern=r"^#[a-fA-F0-9]{6}$")
    quality: Literal["fast", "balanced"] = "balanced"
    approval: Literal["auto", "manual"] = "auto"
    best: bool = False
    minimum: int = Field(15, ge=3, le=120)
    maximum: int = Field(45, ge=5, le=120)
    threshold: int = Field(60, ge=0, le=100)
    limit: int = Field(8, ge=1, le=50)
    before: int = Field(12, ge=0, le=45)
    after: int = Field(6, ge=0, le=30)
    categories: list[Literal["Reaction", "Humor", "Surprise", "Emotion", "Story", "Debate", "Gameplay"]] = (
        Field(default_factory=list)
    )

    @model_validator(mode="after")
    def check_span(self):
        if self.maximum < self.minimum:
            raise ValueError("Maximum length must be at least the minimum length.")
        return self
