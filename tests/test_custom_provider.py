import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from flashunstander.app import Runtime
from flashunstander.settings_dialog import ProviderDialog, SettingsDialog


def test_custom_provider_fetch_save_and_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    requests = []

    class Models(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data":[{"id":"local-chat"}]}')

    with HTTPServer(("127.0.0.1", 0), Models) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        runtime = Runtime(tmp_path)
        try:
            settings = SettingsDialog(runtime)

            def fill(dialog):
                dialog.identifier.setText("lab")
                dialog.name.setText("Local gateway")
                dialog.address.setText(f"http://127.0.0.1:{server.server_port}/v1")
                dialog.key.setText("test-secret")
                loop = QEventLoop()
                dialog.network.finished.connect(loop.quit)
                QTimer.singleShot(5000, loop.quit)
                dialog._fetch()
                loop.exec()
                app.processEvents()
                dialog._validate()
                return dialog.result()

            with patch.object(ProviderDialog, "exec", fill):
                settings._add()
            assert requests == [("/v1/models", "Bearer test-secret")]
            assert settings.model.currentText() == "local-chat"
            settings.provider.setCurrentIndex(0)
            assert settings.key.text() == ""
            settings.provider.setCurrentIndex(settings.provider.findData("lab"))
            settings.model.setEditText("unlisted-model")
            with patch("flashunstander.app.keyring.set_password") as save_key:
                settings._save()
                save_key.assert_called_once_with("flashUnstander", "lab", "test-secret")
            assert "test-secret" not in runtime.config_path.read_text(encoding="utf-8")
        finally:
            runtime.shutdown()
            server.shutdown()

    runtime = Runtime(tmp_path)
    try:
        restored = SettingsDialog(runtime)
        assert restored.provider.currentText() == "Local gateway"
        assert restored.model.currentText() == "unlisted-model"
        assert restored.model.itemText(0) == "local-chat"
    finally:
        runtime.shutdown()
