"""Native macOS menu bar for the bundled HWddns panel."""

import fcntl
import queue
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from pathlib import Path

import AppKit
from Foundation import NSDate, NSObject, NSRunLoop, NSTimer
from ServiceManagement import (
    SMAppService,
    SMAppServiceStatusEnabled,
    SMAppServiceStatusRequiresApproval,
)

from desktop_runtime import configure, verify_panel

BUNDLE_ID = "io.github.hainiu6.hwddns"


def config_path():
    return Path.home() / "Library" / "Application Support" / "HWddns" / "config.env"


def alert(title, detail):
    dialog = AppKit.NSAlert.alloc().init()
    dialog.setMessageText_(title)
    dialog.setInformativeText_(detail)
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    dialog.runModal()


def remove_login_item(service):
    if service.status() in (SMAppServiceStatusEnabled, SMAppServiceStatusRequiresApproval):
        success, error = service.unregisterAndReturnError_(None)
        if not success:
            raise RuntimeError(error.localizedDescription() if error else "无法移除登录启动项")


def stop_installed_app():
    bundle = Path(sys.executable).resolve().parents[2]
    running = AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE_ID)
    for process in running:
        location = process.bundleURL()
        if location is None or Path(location.path()).resolve() != bundle or process.isTerminated():
            continue
        if not process.terminate():
            if process.isTerminated():
                continue
            raise RuntimeError("无法退出 HWddns，请从菜单栏退出后重试。")
        deadline = time.monotonic() + 8
        while not process.isTerminated() and time.monotonic() < deadline:
            NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.1))
        if not process.isTerminated():
            raise RuntimeError("HWddns 尚未退出，请从菜单栏退出后重试。")


class MenuController(NSObject):
    def installMenu(self):
        self.status_item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(
            AppKit.NSVariableStatusItemLength)
        button = self.status_item.button()
        image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(
            "arrow.up.right.square", "HWddns")
        if image is not None:
            image.setTemplate_(True)
            button.setImage_(image)
        else:
            button.setTitle_("HWddns")
        button.setToolTip_("HWddns")

        menu = AppKit.NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        menu.setDelegate_(self)
        self.status = self.add_item(menu, "正在启动…")
        self.open_item = self.add_item(menu, "打开管理面板", "openPanel:")
        self.open_item.setEnabled_(False)
        self.login_item = self.add_item(menu, "登录时启动", "toggleLogin:")
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self.add_item(menu, "退出 HWddns", "quitApp:")
        self.status_item.setMenu_(menu)

    def add_item(self, menu, title, action=None):
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
        item.setTarget_(self)
        item.setEnabled_(action is not None)
        menu.addItem_(item)
        return item

    def menuWillOpen_(self, menu):
        login_status = self.service.status()
        self.login_item.setState_(AppKit.NSControlStateValueOn if
                                  login_status == SMAppServiceStatusEnabled else AppKit.NSControlStateValueOff)
        self.login_item.setTitle_("登录时启动（待系统批准）" if
                                  login_status == SMAppServiceStatusRequiresApproval else "登录时启动")

    def openPanel_(self, sender):
        if self.open_item.isEnabled():
            webbrowser.open(f"http://127.0.0.1:{self.port}")

    def toggleLogin_(self, sender):
        status = self.service.status()
        try:
            if status == SMAppServiceStatusRequiresApproval:
                SMAppService.openSystemSettingsLoginItems()
            elif status == SMAppServiceStatusEnabled:
                remove_login_item(self.service)
            else:
                success, error = self.service.registerAndReturnError_(None)
                if self.service.status() == SMAppServiceStatusRequiresApproval:
                    SMAppService.openSystemSettingsLoginItems()
                elif not success:
                    raise RuntimeError(error.localizedDescription() if error else "无法添加登录启动项")
        except RuntimeError as exc:
            alert("登录启动设置失败", str(exc))

    def quitApp_(self, sender):
        AppKit.NSApplication.sharedApplication().terminate_(None)

    def refreshStatus_(self, timer):
        try:
            error = self.errors.get_nowait()
        except queue.Empty:
            if self.ready.is_set():
                self.status.setTitle_(f"运行中 · 端口 {self.port}")
                self.open_item.setEnabled_(True)
            elif time.monotonic() >= self.deadline:
                timer.invalidate()
                self.status.setTitle_("启动超时")
                alert("HWddns 启动超时", f"请检查端口 {self.port} 和配置文件。")
        else:
            timer.invalidate()
            self.status.setTitle_("启动失败")
            self.open_item.setEnabled_(False)
            alert("HWddns 启动失败", error)


def run_panel(controller, path, host, port):
    try:
        import app
        from waitress import create_server

        # Bind and confirm this app owns its socket before running scheduled tasks.
        server = create_server(app.app, host=host, port=port, threads=8)
        threading.Thread(target=app.scheduler_loop, daemon=True).start()
        controller.ready.set()
        server.run()
    except Exception as exc:
        log = path.parent / "startup-error.log"
        try:
            log.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            controller.errors.put(str(exc))
        else:
            controller.errors.put(f"{exc}\n详细信息：{log}")


def run_menu():
    application = AppKit.NSApplication.sharedApplication()
    application.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    path = config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with (path.parent / "instance.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            _, port, host = configure(path)
            controller = MenuController.alloc().init()
            controller.service = SMAppService.mainAppService()
            controller.errors = queue.Queue()
            controller.ready = threading.Event()
            controller.deadline = time.monotonic() + 15
            controller.port = port
            controller.installMenu()
            threading.Thread(target=run_panel, args=(controller, path, host, port), daemon=True).start()
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                0.25, controller, "refreshStatus:", None, True)
            application.run()
    except Exception as exc:
        alert("HWddns 启动失败", str(exc))


def self_test():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.env"
        _, port, host = configure(path)
        assert port == 6006 and host == "0.0.0.0"
        verify_panel("127.0.0.1")
        application = AppKit.NSApplication.sharedApplication()
        application.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
        controller = MenuController.alloc().init()
        controller.service = SMAppService.mainAppService()
        controller.installMenu()
        controller.menuWillOpen_(controller.status_item.menu())
        assert controller.status_item.menu().numberOfItems() == 5
        assert not controller.open_item.isEnabled()
        AppKit.NSStatusBar.systemStatusBar().removeStatusItem_(controller.status_item)
    print("HWddns macOS self-test passed")


def main():
    if "--self-test" in sys.argv:
        self_test()
    elif "--stop" in sys.argv or "--remove" in sys.argv:
        stop_installed_app()
        if "--remove" in sys.argv:
            remove_login_item(SMAppService.mainAppService())
    else:
        run_menu()


if __name__ == "__main__":
    main()
