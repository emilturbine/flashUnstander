"""Application settings shown from the central launcher."""
import json
import re

from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
)

DEFAULT_CONTEXT_TOKENS = 100_000
DEFAULT_CONTEXT_TURNS = 20
MAX_CONTEXT_IMAGE_TURNS = 5
DEFAULT_OUTPUT_TOKENS = 16_384
BUILTINS = {"deepseek": "DeepSeek", "openai": "OpenAI"}


def api_base_url(address):
    value = address.strip().rstrip("/")
    url = QUrl(value, QUrl.ParsingMode.StrictMode)
    if (not url.isValid() or url.scheme() not in ("http", "https") or not url.host()
            or url.userInfo() or url.hasQuery() or url.hasFragment()):
        raise ValueError("请填写完整的 HTTP 或 HTTPS API 基础地址")
    return url.toString(QUrl.ComponentFormattingOption.FullyEncoded)


class ProviderDialog(QDialog):
    def __init__(self, parent, reserved):
        super().__init__(parent)
        self.reserved = reserved
        self.setWindowTitle("添加自定义模型 API")
        self.setMinimumWidth(420)
        form = QFormLayout(self)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.identifier = QLineEdit(placeholderText="acme-gateway")
        self.name = QLineEdit(placeholderText="显示在服务商列表中的名称")
        self.address = QLineEdit(placeholderText="https://gateway.example.com/v1")
        self.protocol = QComboBox()
        self.protocol.addItem("OpenAI Chat Completions", "chat")
        self.protocol.addItem("OpenAI Responses", "responses")
        self.key = QLineEdit(placeholderText="本地服务无需密钥时可留空")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        for label, field in (("Provider ID", self.identifier), ("显示名称", self.name),
                             ("API 基础地址", self.address), ("API 协议", self.protocol),
                             ("API 密钥", self.key)):
            form.addRow(label, field)
        self.models = QPlainTextEdit(placeholderText="每行一个模型 ID，也可以稍后在设置中直接输入")
        self.models.setMaximumHeight(92)
        self.fetch = QPushButton("获取可用模型")
        self.fetch.clicked.connect(self._fetch)
        form.addRow("模型目录", self.fetch)
        form.addRow(self.models)
        self.status = QLabel()
        self.status.setWordWrap(True)
        form.addRow(self.status)
        self.network = QNetworkAccessManager(self)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("添加供应商", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def model_ids(self):
        return list(dict.fromkeys(line.strip() for line in self.models.toPlainText().splitlines() if line.strip()))

    def _fetch(self):
        try:
            url = api_base_url(self.address.text())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        request = QNetworkRequest(QUrl(url + "/models"))
        request.setTransferTimeout(15000)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy)
        if key := self.key.text().strip():
            request.setRawHeader(b"Authorization", ("Bearer " + key).encode())
        self.fetch.setEnabled(False)
        self.status.setText("正在获取模型…")
        reply = self.network.get(request)
        reply.finished.connect(lambda: self._received(reply, url))

    def _received(self, reply, url):
        self.fetch.setEnabled(True)
        reply.deleteLater()
        try:
            current_url = api_base_url(self.address.text())
        except ValueError:
            current_url = None
        if current_url != url:
            self.status.clear()
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self.status.setText("获取失败，可手动填写模型 ID。" + reply.errorString())
            return
        try:
            rows = json.loads(bytes(reply.readAll()))["data"]
            if not isinstance(rows, list):
                raise ValueError("invalid model list")
            ids = [row["id"].strip() for row in rows
                   if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"].strip()]
        except (ValueError, KeyError, TypeError):
            self.status.setText("接口未返回有效模型目录，可手动填写模型 ID。")
            return
        self.models.setPlainText("\n".join(dict.fromkeys(self.model_ids() + ids)))
        self.status.setText(f"获取到 {len(ids)} 个模型")

    def _validate(self):
        identifier = self.identifier.text().strip()
        try:
            if not re.fullmatch(r"[a-z][a-z0-9_-]*", identifier):
                raise ValueError("Provider ID 须以小写字母开头，只能包含小写字母、数字、短横线或下划线")
            if identifier in self.reserved:
                raise ValueError("该 Provider ID 已被使用")
            if not self.name.text().strip():
                raise ValueError("请填写显示名称")
            self.profile = dict(name=self.name.text().strip(), base_url=api_base_url(self.address.text()),
                                protocol=self.protocol.currentData(), models=self.model_ids())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.accept()


class SettingsDialog(QDialog):
    def __init__(self, runtime):
        super().__init__()
        self.runtime = runtime
        config = runtime.config
        self.profiles = dict(config.get("custom_providers", {}))
        self.keys = {}
        self.selected_models = {config["provider"]: config["model"]}
        self.active = None
        self.setWindowTitle("flashUnstander 设置")
        form = QFormLayout(self)
        row = QHBoxLayout()
        self.provider = QComboBox()
        for identifier, name in BUILTINS.items():
            self.provider.addItem(name, identifier)
        for identifier, profile in self.profiles.items():
            self.provider.addItem(profile["name"], identifier)
        self.provider.setCurrentIndex(max(0, self.provider.findData(config["provider"])))
        add = QPushButton("＋ 自定义模型 API")
        add.clicked.connect(self._add)
        row.addWidget(self.provider, 1)
        row.addWidget(add)
        form.addRow("服务商", row)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("留空保留该服务商已保存的密钥")
        self.provider.currentIndexChanged.connect(self._select)
        self._select()
        form.addRow("模型", self.model)
        form.addRow("API Key", self.key)
        self.context = self._spin(form, "上下文输入 token", 1_000, 100_000, config["context_tokens"], 1_000)
        self.turns = self._spin(form, "历史问答轮数", 0, 200, config["context_turns"], 1)
        self.image_turns = self._spin(form, "保留原图的历史轮数", 0, MAX_CONTEXT_IMAGE_TURNS,
                                      config["context_image_turns"], 1)
        self.image_turns.setSpecialValueText("0（仅发本轮图片）")
        self.image_turns.setToolTip("从最近的完整问答往回数。更早的问答只发送正文。")
        self.output = self._spin(form, "单次回答 max tokens", 256, 32_768, config["max_output_tokens"], 1_024)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _select(self):
        if self.active is not None:
            self.keys[self.active] = self.key.text()
            self.selected_models[self.active] = self.model.currentText()
        self.active = self.provider.currentData()
        models = self.profiles.get(self.active, {}).get("models", [])
        self.model.clear()
        self.model.addItems(models)
        default = models[0] if models else {"deepseek": "deepseek-flash"}.get(self.active, "")
        self.model.setEditText(self.selected_models.get(self.active, default))
        self.key.setText(self.keys.get(self.active, ""))

    def _add(self):
        dialog = ProviderDialog(self, BUILTINS.keys() | self.profiles.keys())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            identifier = dialog.identifier.text().strip()
            self.profiles[identifier] = dialog.profile
            self.keys[identifier] = dialog.key.text()
            self.provider.addItem(dialog.profile["name"], identifier)
            self.provider.setCurrentIndex(self.provider.count() - 1)

    @staticmethod
    def _spin(form, label, minimum, maximum, value, step):
        field = QSpinBox()
        field.setRange(minimum, maximum)
        field.setSingleStep(step)
        field.setValue(value)
        form.addRow(label, field)
        return field

    def _save(self):
        try:
            self.runtime.save_settings(
                self.active, self.model.currentText(), self.key.text(),
                self.context.value(), self.turns.value(), self.output.value(),
                image_turns=self.image_turns.value(), profiles=self.profiles, keys=self.keys,
            )
        except Exception as exc:
            QMessageBox.warning(self, "设置未保存", str(exc))
            return
        self.accept()
