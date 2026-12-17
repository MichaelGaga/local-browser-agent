"""Turns a key you press in the browser pane into what Chrome expects."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent

# Qt key -> (key name, code, Windows key number, text it types)
SPECIAL = {
    Qt.Key_Return: ("Enter", "Enter", 13, "\r"), Qt.Key_Enter: ("Enter", "NumpadEnter", 13, "\r"),
    Qt.Key_Backspace: ("Backspace", "Backspace", 8, ""), Qt.Key_Tab: ("Tab", "Tab", 9, ""),
    Qt.Key_Backtab: ("Tab", "Tab", 9, ""),
    Qt.Key_Escape: ("Escape", "Escape", 27, ""), Qt.Key_Delete: ("Delete", "Delete", 46, ""),
    Qt.Key_Left: ("ArrowLeft", "ArrowLeft", 37, ""), Qt.Key_Up: ("ArrowUp", "ArrowUp", 38, ""),
    Qt.Key_Right: ("ArrowRight", "ArrowRight", 39, ""), Qt.Key_Down: ("ArrowDown", "ArrowDown", 40, ""),
    Qt.Key_Home: ("Home", "Home", 36, ""), Qt.Key_End: ("End", "End", 35, ""),
    Qt.Key_PageUp: ("PageUp", "PageUp", 33, ""), Qt.Key_PageDown: ("PageDown", "PageDown", 34, ""),
    Qt.Key_Space: (" ", "Space", 32, " "),
}
# Ctrl + letter that Chrome should treat as an editing command.
COMMANDS = {Qt.Key_A: "selectAll", Qt.Key_C: "copy", Qt.Key_X: "cut", Qt.Key_Z: "undo", Qt.Key_Y: "redo"}
MODIFIER_KEYS = {Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_AltGr, Qt.Key_CapsLock}


def modifiers(mods) -> int:
    m = 0
    if mods & Qt.AltModifier:
        m |= 1
    if mods & Qt.ControlModifier:
        m |= 2
    if mods & Qt.MetaModifier:
        m |= 4
    if mods & Qt.ShiftModifier:
        m |= 8
    return m


def translate(e: QKeyEvent):
    """Returns ("keys", [events]), ("text", str) for a paste, or None to ignore."""
    k, mods = e.key(), modifiers(e.modifiers())
    if k in MODIFIER_KEYS:
        return None
    ctrl = bool(mods & 2)
    if ctrl and k == Qt.Key_V:
        return "text", QGuiApplication.clipboard().text()
    if k in SPECIAL:
        key, code, vk, text = SPECIAL[k]
        if k == Qt.Key_Backtab:
            mods |= 8
        down = {"type": "keyDown" if text else "rawKeyDown", "key": key, "code": code,
                "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk, "modifiers": mods}
        if text and not ctrl:
            down.update(text=text, unmodifiedText=text)
        up = {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": vk,
              "nativeVirtualKeyCode": vk, "modifiers": mods}
        return "keys", [down, up]
    if Qt.Key_A <= k <= Qt.Key_Z:
        letter = chr(k)
        vk, code = ord(letter), "Key" + letter
    elif Qt.Key_0 <= k <= Qt.Key_9:
        vk, code = k, "Digit" + chr(k)
    else:
        vk, code = 0, ""
    text = e.text()
    down = {"type": "keyDown", "key": text or (chr(k).lower() if vk else ""), "code": code,
            "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk, "modifiers": mods}
    if ctrl or (mods & 1 and not text):
        down["type"] = "rawKeyDown"
        if ctrl and k in COMMANDS:
            down["commands"] = [COMMANDS[k]]
    elif text and text.isprintable():
        down.update(text=text, unmodifiedText=text)
    else:
        return None
    up = {"type": "keyUp", "key": down["key"], "code": code, "windowsVirtualKeyCode": vk,
          "nativeVirtualKeyCode": vk, "modifiers": mods}
    return "keys", [down, up]
