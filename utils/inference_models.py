"""Lazy, per-process inference model cache for gallery and query images."""

from pathlib import Path
from threading import Lock
from typing import Callable, Generic, TypeVar

import torch

from utils import data_collection, openclip_feature_extraction, vgg16_feature_extraction


T = TypeVar("T")
ModelKey = tuple[Path | None, torch.device]


class _ModelSlot(Generic[T]):
    """Keep only the most recently used weight/device combination for one model."""

    def __init__(self):
        self._entry: tuple[ModelKey, T] | None = None
        self._lock = Lock()

    def get(self, key: ModelKey, load: Callable[[], T]) -> T:
        with self._lock:
            if self._entry is None or self._entry[0] != key:
                self._entry = (key, load())
            return self._entry[1]


_vgg16 = _ModelSlot[torch.nn.Module]()
_openclip = _ModelSlot[tuple[torch.nn.Module, Callable]]()


def get_vgg16_model(config_file):
    extractor = vgg16_feature_extraction.Vgg16FeatureExtractor(config_path=config_file)
    device = extractor.device
    weight = None
    if extractor.weight_path is not None:
        weight = (Path(__file__).resolve().parent.parent / extractor.weight_path).resolve()

    def load():
        vgg16 = extractor.load_vgg16()
        return data_collection.FeatureStripping(base_model=vgg16).to(device).eval()

    return device, _vgg16.get((weight, device), load)


def get_openclip_model(config):
    extractor = openclip_feature_extraction.ClipModel(config=config)
    device = extractor.device

    def load():
        model, preprocess = extractor.load_clip_model()
        return model.to(device).eval(), preprocess

    model, preprocess = _openclip.get((extractor.weight.resolve(), device), load)
    return device, model, preprocess
