"""Everything about model files on disk: install, import, delete and storage folder."""

import hashlib
import os
import threading
from datetime import UTC, datetime
from pathlib import Path

from ..db.store import InstalledModel, Store
from . import ModelError
from .catalog import Catalog, CatalogFile, CatalogModel, Forecaster
from .downloads import Download, check_disk, part_path
from .gguf import summary


class Library:
    def __init__(self, store: Store, catalog: Catalog, default_folder: Path):
        self.store = store
        self.catalog = catalog
        self.default_folder = default_folder
        self.downloads: dict[str, Download] = {}
        self._lock = threading.RLock()

    @property
    def folder(self) -> Path:
        chosen = self.store.value("models_folder")
        return Path(chosen) if chosen else self.default_folder

    def installed(self, model_id: str) -> InstalledModel | None:
        return next((m for m in self.store.models() if m.id == model_id), None)

    def require(self, model_id: str) -> InstalledModel:
        model = self.installed(model_id)
        if not model:
            raise ModelError("not_installed")
        if not Path(model.path).is_file():
            raise ModelError("file_missing", model.path)
        return model

    def forecaster(self) -> Path | None:
        """The optional model for forecasts, if it is downloaded and still the one in the catalog."""
        known, saved = self.catalog.forecaster, self.store.value("forecaster")
        path = Path(saved) if saved else None
        return path if known and path and path.name == known.filename and path.is_file() else None

    # Downloads

    def partial_bytes(self, model: CatalogFile) -> int:
        try:
            return part_path(self.folder, model).stat().st_size
        except OSError:
            return 0

    def download(self, model_id: str) -> None:
        with self._lock:
            model = self.catalog.file(model_id)
            if not model:
                raise ModelError("unknown_model")
            running = self.downloads.get(model_id)
            if running and running.state in ("downloading", "verifying"):
                return
            installed = self.installed(model_id)
            if installed and Path(installed.path).is_file():
                return
            if model == self.catalog.forecaster and self.forecaster():
                return
            folder = self._ready_folder()
            # Running downloads have reserved their space too.
            waiting = sum(
                max(0, d.model.size - d.done)
                for d in self.downloads.values()
                if d.state == "downloading"
            )
            if not (folder / model.filename).exists():
                check_disk(folder, model.size - self.partial_bytes(model) + waiting)
            download = Download(model, folder, self._register)
            self.downloads[model_id] = download
            download.start()

    def pause(self, model_id: str) -> None:
        if download := self.downloads.get(model_id):
            download.stop()

    def cancel(self, model_id: str) -> None:
        """Stops the download and removes what was downloaded so far."""
        with self._lock:
            model = self.catalog.file(model_id)
            download = self.downloads.get(model_id)
            if not model or (download and not download.stop()):
                return
            self.downloads.pop(model_id, None)
            part_path(self.folder, model).unlink(missing_ok=True)

    def stop_all(self) -> None:
        for download in list(self.downloads.values()):
            download._stop.set()
        for download in list(self.downloads.values()):
            download.stop(timeout=3)

    def _register(self, model: CatalogModel | Forecaster, path: Path) -> None:
        if isinstance(model, Forecaster):
            self.store.set_value("forecaster", str(path))
            return
        about = summary(path)
        self.store.add_model(
            InstalledModel(
                id=model.id,
                source="catalog",
                name=model.name,
                path=str(path),
                size=model.size,
                layers=about["layers"],
                context_limit=model.context_limit,
                added_at=datetime.now(UTC),
            )
        )

    # Imports and deletion

    def import_file(self, path: Path) -> InstalledModel:
        """Adds a file the user already has. It stays where it is and is never copied."""
        if not path.is_absolute() or not path.is_file():
            raise ModelError("file_missing", str(path))
        path = path.resolve()
        if known := next((m for m in self.store.models() if m.path == str(path)), None):
            return known
        about = summary(path)
        model = InstalledModel(
            id="import-" + hashlib.sha256(str(path).encode()).hexdigest()[:16],
            source="import",
            name=about["name"],
            path=str(path),
            size=path.stat().st_size,
            layers=about["layers"],
            context_limit=about["context_limit"],
            added_at=datetime.now(UTC),
        )
        self.store.add_model(model)
        return model

    def delete(self, model_id: str) -> None:
        """Deletes a downloaded file. An imported file is only taken off the list."""
        with self._lock:
            if self.catalog.forecaster and model_id == self.catalog.forecaster.id:
                if path := self.forecaster():
                    path.unlink(missing_ok=True)
                self.store.set_value("forecaster", None)
                self.downloads.pop(model_id, None)
                return
            model = self.installed(model_id)
            if not model:
                raise ModelError("not_installed")
            if model.source == "catalog":
                Path(model.path).unlink(missing_ok=True)
            self.store.remove_model(model_id)
            self.downloads.pop(model_id, None)

    # Storage folder

    def set_folder(self, folder: str | None) -> None:
        with self._lock:
            unfinished = any(
                self.partial_bytes(m)
                for m in (*self.catalog.models, self.catalog.forecaster)
                if m is not None
            )
            if unfinished or any(
                d.state in ("downloading", "verifying") for d in self.downloads.values()
            ):
                raise ModelError("unfinished_downloads")
            if folder is not None:
                path = Path(folder)
                if not path.is_absolute() or not path.is_dir() or not os.access(path, os.W_OK):
                    raise ModelError("folder_unusable", folder)
            self.store.set_value("models_folder", folder)

    def _ready_folder(self) -> Path:
        folder = self.folder
        try:
            if folder == self.default_folder:
                folder.mkdir(parents=True, exist_ok=True)
            if not folder.is_dir() or not os.access(folder, os.W_OK):
                raise ModelError("folder_unusable", str(folder))
        except OSError as error:
            raise ModelError("folder_unusable", str(error)) from error
        return folder
