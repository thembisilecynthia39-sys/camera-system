"""Service address changes reach disk, the transfer page, and the next job."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QLabel, QPushButton

from camera_system_app.application.controller import ApplicationController
from camera_system_app.application.reconstruction_service import ReconstructionWorkflow
from camera_system_app.config.settings import SettingsManager
from camera_system_app.infrastructure.logging import LogService
from camera_system_app.infrastructure.paths import AppPaths
from camera_system_app.infrastructure.reconstruction_repository import (
    ReconstructionJobRepository,
)
from camera_system_app.ui.bindings import ApplicationBindings
from camera_system_app.ui.main_window import MainWindow
from camera_system_app.ui.reconstruction_bindings import ReconstructionBindings


OLD_URL = "http://192.168.31.50:8000"
NEW_URL = "http://10.150.14.62:8000"


@pytest.fixture
def workstation(tmp_path, qapp):
    paths = AppPaths.discover(
        project_root=str(Path(__file__).resolve().parents[2]),
        config_file=str(tmp_path / "settings.json"),
        environment={
            "XDG_DATA_HOME": str(tmp_path / "data"),
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
        },
    )
    manager = SettingsManager(paths)
    settings = manager.save({**manager.defaults().as_dict(), "wsl_service_url": OLD_URL})
    controller = ApplicationController(paths, manager, settings, LogService(paths.log_file))
    window = MainWindow(paths, settings)
    bindings = ApplicationBindings(window, controller, window)
    workflow = ReconstructionWorkflow(
        paths.project_root, settings, ReconstructionJobRepository(tmp_path / "tasks")
    )
    reconstruction_bindings = ReconstructionBindings(window, workflow, manager, window)
    yield SimpleNamespace(
        window=window,
        manager=manager,
        workflow=workflow,
        bindings=bindings,
        reconstruction_bindings=reconstruction_bindings,
    )
    window.close()
    window.deleteLater()
    qapp.processEvents()


def _click_settings_button(workstation, text):
    matches = [
        button for button in workstation.window.settings_page.findChildren(QPushButton)
        if button.text() == text
    ]
    assert matches, "Missing settings action: " + text
    matches[0].click()


def _transfer_address_texts(workstation):
    return [
        label.text()
        for label in workstation.window.transfer_page.findChildren(QLabel)
        if label.text().startswith("服务地址：")
    ]


@pytest.mark.parametrize("button", ["更新传输与重建地址", "保存设置"])
def test_address_change_is_saved_and_applied_without_restarting(workstation, button):
    page = workstation.window.settings_page
    page._service_url.setText("  " + NEW_URL + "  ")

    _click_settings_button(workstation, button)

    assert workstation.manager.load().wsl_service_url == NEW_URL
    assert workstation.workflow.settings.wsl_service_url == NEW_URL
    assert _transfer_address_texts(workstation) == ["服务地址：" + NEW_URL]
    assert page._status.property("status") == "success"


def test_update_address_preserves_other_unsaved_settings(workstation, tmp_path):
    page = workstation.window.settings_page
    saved_capture_root = workstation.manager.load().capture_root
    unsaved_capture_root = str(tmp_path / "unsaved-captures")
    page._capture_root.setText(unsaved_capture_root)
    page._service_url.setText(NEW_URL)

    _click_settings_button(workstation, "更新传输与重建地址")

    saved = workstation.manager.load()
    assert saved.wsl_service_url == NEW_URL
    assert saved.capture_root == saved_capture_root
    assert page._capture_root.text() == unsaved_capture_root


def test_failed_address_save_keeps_the_active_address(workstation, monkeypatch):
    page = workstation.window.settings_page
    page._service_url.setText(NEW_URL)

    def unavailable(_values):
        raise PermissionError("settings cannot be written")

    monkeypatch.setattr(workstation.manager, "save", unavailable)

    _click_settings_button(workstation, "更新传输与重建地址")

    assert workstation.manager.load().wsl_service_url == OLD_URL
    assert workstation.workflow.settings.wsl_service_url == OLD_URL
    assert _transfer_address_texts(workstation) == ["服务地址：" + OLD_URL]
    assert page._status.property("status") == "danger"
