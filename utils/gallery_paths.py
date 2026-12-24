"""Translate desktop paths to the mounted gallery when running in Compose."""

from pathlib import Path, PurePosixPath, PureWindowsPath
import os


class GalleryPaths:
    def __init__(self, host_root: str, mounted_root: str):
        self.host_root = self._host_path(host_root)
        self.mounted_root = Path(mounted_root).resolve()
        if not self.host_root.is_absolute() or not self.mounted_root.is_dir():
            raise ValueError("Configure an absolute host gallery path and an existing mount.")

    @staticmethod
    def _host_path(value: str):
        windows_path = PureWindowsPath(value)
        return windows_path if windows_path.is_absolute() else PurePosixPath(value)

    def to_server(self, value: str) -> Path:
        if '\x00' in value:
            raise ValueError("Invalid gallery path.")
        relative = self._host_path(value).relative_to(self.host_root)
        if '..' in relative.parts:
            raise ValueError("Path is outside the shared gallery directory.")
        mounted = self.mounted_root.joinpath(*relative.parts)
        if not self.contains(mounted):
            raise ValueError("Path is outside the shared gallery directory.")
        return mounted

    def to_host(self, value: str) -> str:
        relative = Path(value).relative_to(self.mounted_root)
        return str(self.host_root.joinpath(*relative.parts))

    def contains(self, path: Path) -> bool:
        return path.resolve().is_relative_to(self.mounted_root)


def configured_gallery():
    mounted_root = os.environ.get('IMAGESEARCH_GALLERY_ROOT')
    if mounted_root:
        return GalleryPaths(os.environ['IMAGESEARCH_HOST_GALLERY'], mounted_root)
    return None


gallery_paths = configured_gallery()
