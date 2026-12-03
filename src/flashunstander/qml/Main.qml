import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Basic as Basic
import QtQuick.Layouts
import QtQuick.Dialogs

ApplicationWindow {
    id: window
    width: 420
    height: 500
    minimumWidth: 320
    minimumHeight: 240
    title: "flashUnstander"
    flags: Qt.Window | Qt.FramelessWindowHint
        | (inspectionPreview ? Qt.WindowDoesNotAcceptFocus : 0)
        | (inspectionPreview && inspectionTopmost ? Qt.WindowStaysOnTopHint : 0)
    property bool lightTheme: false
    property color foreground: lightTheme ? "#182334" : "#edf1f8"
    property color surface: lightTheme ? "#ffffff" : "#171b24"
    property color muted: lightTheme ? "#516078" : "#aebbd0"
    palette.highlight: lightTheme ? "#3c6cac" : "#825720"
    palette.highlightedText: "#ffffff"
    color: lightTheme ? "#e9edf4" : "#0d0f14"
    property string imagePath: ""
    property bool inspectionPreview: false
    property bool inspectionTopmost: false
    property bool deleteConfirmation: false
    property string deleteError: ""
    signal newWindowRequested()
    signal deleteConfirmed()
    onClosing: function(close) {
        close.accepted = false
        deleteConfirmation = false
        window.hide()
    }

    component ChatButton: Basic.Button {
        id: button
        hoverEnabled: true
        leftPadding: 9
        rightPadding: 9
        topPadding: 5
        bottomPadding: 5
        contentItem: Text {
            text: button.text
            font: button.font
            color: button.checked ? (window.lightTheme ? "#153d79" : "#fff0c2")
                                  : (button.enabled ? window.foreground : window.muted)
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: 6
            color: {
                if (button.checked)
                    return window.lightTheme ? (button.down ? "#a9cafb" : "#d5e6ff")
                                             : (button.down ? "#76541f" : "#56401d")
                if (!button.enabled)
                    return window.surface
                if (button.down || button.hovered)
                    return window.lightTheme ? "#d9e5f5" : "#303b4d"
                return window.lightTheme ? "#f7f9fc" : "#222a37"
            }
            border.width: button.visualFocus ? 2 : 1
            border.color: button.checked || button.visualFocus
                ? (window.lightTheme ? "#4979c5" : "#e6b551")
                : (window.lightTheme ? "#b9c7d9" : "#46536a")
        }
    }

    component ChatScrollBar: Basic.ScrollBar {
        id: bar
        policy: ScrollBar.AsNeeded
        visible: size < 0.999
        hoverEnabled: true
        implicitWidth: 12
        padding: 2
        minimumSize: Math.min(1, 26 / Math.max(height - 2 * padding, 1))
        contentItem: Rectangle {
            radius: 4
            color: bar.pressed || bar.hovered
                ? (window.lightTheme ? "#526988" : "#becce0")
                : (window.lightTheme ? "#7589a5" : "#8294af")
        }
        background: Rectangle {
            radius: 6
            color: window.lightTheme ? "#dce4ee" : "#202937"
        }
    }

    ListModel { id: messageModel }

    function syncMessages() {
        const rows = bridge.messages
        const followBottom = answers.contentItem.atYEnd
            || answers.contentItem.contentHeight - answers.contentItem.height - answers.contentItem.contentY <= 24
        answers.followBottomOnChange = followBottom
        if (messageModel.count > rows.length)
            messageModel.remove(rows.length, messageModel.count - rows.length)
        for (let i = 0; i < rows.length; ++i) {
            const row = {
                senderRole: rows[i].role || "",
                body: rows[i].text || "",
                richBody: rows[i].formatted || "",
                trace: rows[i].process || "",
                messageStatus: rows[i].status || ""
            }
            if (i === messageModel.count) {
                messageModel.append(row)
            } else {
                const previous = messageModel.get(i)
                for (const key of Object.keys(row))
                    if (previous[key] !== row[key])
                        messageModel.setProperty(i, key, row[key])
            }
        }
        if (followBottom)
            Qt.callLater(answers.scrollToBottom)
    }

    Component.onCompleted: syncMessages()
    Connections {
        target: bridge
        function onMessagesChanged() { window.syncMessages() }
    }

    function submitPrompt() {
        if (bridge.send(prompt.text, window.imagePath)) {
            prompt.clear()
            window.imagePath = ""
        }
    }

    FileDialog {
        id: imageDialog
        objectName: "chatImageDialog"
        options: FileDialog.DontUseNativeDialog
        title: "选择图片"
        nameFilters: ["图片 (*.png *.jpg *.jpeg *.webp *.gif)"]
        onAccepted: window.imagePath = selectedFile.toString()
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        visible: !window.deleteConfirmation
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: false
            Label {
                text: "flashUnstander"
                color: window.foreground
                font.pixelSize: 16
                font.bold: true
                elide: Text.ElideRight
                Layout.fillWidth: true
                verticalAlignment: Text.AlignVCenter
                MouseArea {
                    objectName: "windowDragRegion"
                    anchors.fill: parent
                    onPressed: window.startSystemMove()
                }
            }
            ChatButton { text: window.lightTheme ? "深色" : "浅色"; onClicked: window.lightTheme = !window.lightTheme }
            ChatButton { text: "─"; Accessible.name: "最小化"; onClicked: window.showMinimized() }
            ChatButton { text: "×"; Accessible.name: "关闭"; onClicked: window.close() }
        }
        Basic.ScrollView {
            id: answers
            objectName: "answerScroll"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            rightPadding: 14
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ScrollBar.vertical: ChatScrollBar { objectName: "answerBar" }
            property bool followBottomOnChange: true

            function scrollToBottom() {
                contentItem.contentY = Math.max(0, contentItem.contentHeight - contentItem.height)
            }

            Column {
                width: answers.availableWidth
                spacing: 7
                onImplicitHeightChanged: {
                    if (answers.followBottomOnChange)
                        Qt.callLater(answers.scrollToBottom)
                }
                Repeater {
                    model: messageModel
                    delegate: Item {
                        id: message
                        required property string senderRole
                        required property string body
                        required property string richBody
                        required property string trace
                        required property string messageStatus
                        property bool expanded: false
                        readonly property bool fromUser: senderRole === "user"
                        width: answers.availableWidth
                        height: bubble.height

                        Rectangle {
                            id: bubble
                            anchors.right: message.fromUser ? parent.right : undefined
                            anchors.left: message.fromUser ? undefined : parent.left
                            width: parent.width * 0.85
                            height: bubbleContent.implicitHeight + 14
                            color: message.fromUser ? (window.lightTheme ? "#dce9ff" : "#333029") : window.surface
                            radius: 8
                            // Keep the entire table document in the text renderer's viewport.
                            // The outer ScrollView still clips the bubble as it moves.
                            clip: !message.fromUser && message.richBody.includes("<table")

                            ColumnLayout {
                                id: bubbleContent
                                x: 8
                                y: 7
                                width: bubble.width - 16
                                spacing: 3
                                Label {
                                    text: message.fromUser ? "你" : "助手"
                                    color: window.muted
                                    font.pixelSize: 11
                                }
                                ChatButton {
                                    visible: !message.fromUser && message.trace !== ""
                                    text: message.expanded ? "▾ 思考和搜索过程" : "▸ 思考和搜索过程"
                                    onClicked: {
                                        answers.followBottomOnChange = false
                                        message.expanded = !message.expanded
                                    }
                                }
                                Basic.TextArea {
                                    objectName: "processDetails"
                                    visible: !message.fromUser && message.expanded && message.trace !== ""
                                    Layout.fillWidth: true
                                    text: message.trace
                                    textFormat: TextEdit.PlainText
                                    readOnly: true
                                    selectByMouse: true
                                    wrapMode: TextEdit.Wrap
                                    color: window.muted
                                    padding: 0
                                    background: null
                                }
                                Basic.TextArea {
                                    visible: text !== ""
                                    Layout.fillWidth: true
                                    text: !message.fromUser && message.richBody ? message.richBody : message.body
                                    textFormat: !message.fromUser && message.richBody ? TextEdit.RichText : TextEdit.PlainText
                                    readOnly: true
                                    selectByMouse: true
                                    wrapMode: TextEdit.Wrap
                                    color: window.foreground
                                    padding: 0
                                    background: null
                                }
                                Label {
                                    visible: text !== ""
                                    text: ({
                                        queued: "排队中",
                                        streaming: "生成中",
                                        truncated: "已达输出上限",
                                        failed: "请求失败",
                                        cancelled: "已停止"
                                    })[message.messageStatus] || ""
                                    color: window.muted
                                    font.pixelSize: 11
                                }
                            }
                        }
                    }
                }
            }
        }
        Label { visible: window.imagePath !== ""; text: "已选择图片"; color: window.muted }
        Basic.ScrollView {
            id: promptScroll
            objectName: "promptScroll"
            Layout.fillWidth: true
            Layout.preferredHeight: 34
            Layout.minimumHeight: 34
            Layout.maximumHeight: 34
            clip: true
            rightPadding: 14
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ScrollBar.vertical: ChatScrollBar { objectName: "promptBar" }
            function showCaret() {
                const view = contentItem
                const caret = prompt.cursorRectangle
                const bottom = caret.y + caret.height + 2
                const target = caret.y < view.contentY ? caret.y
                    : bottom > view.contentY + view.height ? bottom - view.height : view.contentY
                view.contentY = Math.max(0, Math.min(target, view.contentHeight - view.height))
            }
            Basic.TextArea {
                id: prompt
                objectName: "prompt"
                placeholderText: "输入问题…"
                wrapMode: TextEdit.Wrap
                color: window.foreground
                placeholderTextColor: "#8290a5"
                background: Rectangle { color: window.surface; radius: 8 }
                onCursorRectangleChanged: Qt.callLater(promptScroll.showCaret)
                Keys.onReturnPressed: function(event) {
                    if (!event.isAutoRepeat && !prompt.inputMethodComposing && !(event.modifiers & Qt.ShiftModifier) && !bridge.busy && (prompt.text.trim() !== "" || window.imagePath !== "")) {
                        window.submitPrompt()
                        event.accepted = true
                    }
                }
            }
        }
        RowLayout {
            ChatButton {
                text: window.imagePath === "" ? "图片" : "移除图片"
                enabled: !bridge.busy
                onClicked: {
                    if (window.imagePath === "")
                        imageDialog.open()
                    else
                        window.imagePath = ""
                }
            }
            ChatButton {
                objectName: "thinkingOption"
                text: "思考"
                checkable: true
                checked: bridge.thinkingEnabled
                enabled: bridge.thinkingAvailable && !bridge.busy
                onClicked: bridge.setThinking(checked)
            }
            ChatButton {
                objectName: "searchOption"
                text: "搜索"
                checkable: true
                checked: bridge.searchEnabled
                enabled: bridge.searchAvailable && !bridge.busy
                onClicked: bridge.setSearch(checked)
            }
            Item { Layout.fillWidth: true }
            ChatButton { text: "停止"; visible: bridge.busy; onClicked: bridge.stop() }
            ChatButton { text: "发送"; enabled: !bridge.busy && (prompt.text.trim() !== "" || window.imagePath !== ""); onClicked: window.submitPrompt() }
        }
        Label { text: bridge.status + (bridge.metrics ? "  ·  " + bridge.metrics : ""); color: window.muted; Layout.fillWidth: true; elide: Text.ElideRight }
    }

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width - 40, 340)
        spacing: 12
        visible: window.deleteConfirmation
        Label {
            text: "删除会话"
            color: window.foreground
            font.bold: true
            font.pixelSize: 18
        }
        Label {
            Layout.fillWidth: true
            text: "永久删除这颗行星及其聊天记录？"
            wrapMode: Text.Wrap
            color: window.foreground
        }
        Label {
            Layout.fillWidth: true
            visible: text !== ""
            text: window.deleteError || (bridge.busy ? "请等待当前回复结束，或先停止生成。" : "")
            color: window.muted
            wrapMode: Text.Wrap
        }
        RowLayout {
            ChatButton {
                text: "取消"
                onClicked: { window.deleteConfirmation = false; window.deleteError = "" }
            }
            ChatButton {
                text: "确认删除"
                enabled: !bridge.busy
                onClicked: window.deleteConfirmed()
            }
        }
    }

    // Only the inner five pixels handle resizing; the surrounding desktop keeps its clicks.
    Repeater {
        model: [
            [-1, -1, Qt.LeftEdge | Qt.TopEdge, Qt.SizeFDiagCursor],
            [0, -1, Qt.TopEdge, Qt.SizeVerCursor],
            [1, -1, Qt.RightEdge | Qt.TopEdge, Qt.SizeBDiagCursor],
            [-1, 0, Qt.LeftEdge, Qt.SizeHorCursor],
            [1, 0, Qt.RightEdge, Qt.SizeHorCursor],
            [-1, 1, Qt.LeftEdge | Qt.BottomEdge, Qt.SizeBDiagCursor],
            [0, 1, Qt.BottomEdge, Qt.SizeVerCursor],
            [1, 1, Qt.RightEdge | Qt.BottomEdge, Qt.SizeFDiagCursor]
        ]
        MouseArea {
            required property var modelData
            readonly property int rim: 5
            objectName: "windowResizeRegion"
            z: 10
            x: modelData[0] === 1 ? window.width - rim : modelData[0] === 0 ? rim : 0
            y: modelData[1] === 1 ? window.height - rim : modelData[1] === 0 ? rim : 0
            width: modelData[0] === 0 ? window.width - 2 * rim : rim
            height: modelData[1] === 0 ? window.height - 2 * rim : rim
            cursorShape: modelData[3]
            onPressed: window.startSystemResize(modelData[2])
        }
    }
}
