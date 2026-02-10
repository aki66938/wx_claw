"""虚拟桌面隔离 — 将微信操作隔离到独立虚拟桌面

解决 pyautogui/pywinauto 抢占用户焦点的问题。
微信窗口被移到第二个虚拟桌面，每次 GUI 操作前切过去，操作完切回来。

依赖: pyvda (已在 pyproject.toml 中声明)
"""

import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

try:
    import pyvda
    _PYVDA_AVAILABLE = True
except ImportError:
    _PYVDA_AVAILABLE = False
    logger.warning("pyvda 未安装，虚拟桌面隔离不可用")


class DesktopIsolator:
    """管理微信窗口的虚拟桌面隔离。

    用法::

        isolator = DesktopIsolator()
        isolator.setup()  # 创建第二桌面，移动微信窗口

        with isolator.isolated():
            # 在微信桌面执行操作
            controller.send_message(...)
        # 自动切回用户桌面
    """

    def __init__(self, switch_delay: float = 0.2) -> None:
        self._switch_delay = switch_delay
        self._wechat_desktop = None
        self._user_desktop = None
        self._enabled = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    def setup(self, wechat_hwnd: Optional[int] = None) -> bool:
        """初始化虚拟桌面隔离。

        Args:
            wechat_hwnd: 微信主窗口句柄。如果为 None，尝试自动查找。

        Returns:
            True 表示隔离设置成功。
        """
        if not _PYVDA_AVAILABLE:
            logger.warning("pyvda 不可用，跳过虚拟桌面隔离")
            return False

        try:
            desktops = pyvda.get_virtual_desktops()
            if len(desktops) < 2:
                pyvda.create_virtual_desktop()
                desktops = pyvda.get_virtual_desktops()
                logger.info("已创建第二个虚拟桌面")

            self._user_desktop = desktops[0]
            self._wechat_desktop = desktops[1]

            # 移动微信窗口到第二桌面
            if wechat_hwnd is None:
                wechat_hwnd = self._find_wechat_hwnd()

            # 移动微信窗口到第二桌面（失败不阻塞启动）
            if wechat_hwnd:
                try:
                    app_view = pyvda.AppView(wechat_hwnd)
                    app_view.move(self._wechat_desktop)
                    logger.info("微信窗口已移动到第二虚拟桌面 (hwnd=%d)", wechat_hwnd)
                except Exception as e:
                    logger.warning("移动微信窗口失败 (hwnd=%d): %s — 桌面切换仍可用", wechat_hwnd, e)
            else:
                logger.warning("未找到微信窗口句柄，跳过窗口移动")

            self._enabled = True
            logger.info("虚拟桌面隔离已启用")
            return True

        except Exception as e:
            logger.error("虚拟桌面隔离设置失败: %s", e, exc_info=True)
            self._enabled = False
            return False

    def teardown(self) -> None:
        """清理：将微信移回主桌面，删除多余桌面（可选）"""
        if not self._enabled:
            return
        try:
            # 切回主桌面
            if self._user_desktop is not None:
                self._user_desktop.go()
            self._enabled = False
            logger.info("虚拟桌面隔离已禁用")
        except Exception as e:
            logger.warning("虚拟桌面隔离清理失败: %s", e)

    def switch_to_wechat(self) -> None:
        """切换到微信所在的虚拟桌面"""
        if not self._enabled or self._wechat_desktop is None:
            return
        try:
            self._wechat_desktop.go()
            time.sleep(self._switch_delay)
        except Exception as e:
            logger.warning("切换到微信桌面失败: %s", e)

    def switch_to_user(self) -> None:
        """切回用户的主桌面"""
        if not self._enabled or self._user_desktop is None:
            return
        try:
            self._user_desktop.go()
        except Exception as e:
            logger.warning("切回用户桌面失败: %s", e)

    def isolated(self) -> "_IsolatedContext":
        """返回上下文管理器，自动切换桌面。

        用法::

            with isolator.isolated():
                # 在微信桌面执行操作
                ...
            # 自动切回
        """
        return _IsolatedContext(self)

    @staticmethod
    def _find_wechat_hwnd() -> Optional[int]:
        """查找微信主窗口句柄（可见的主窗口，非托盘）"""
        try:
            import win32gui
            import win32con

            candidates: list[int] = []

            def _enum_callback(hwnd: int, _: None) -> bool:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                title = win32gui.GetWindowText(hwnd)
                if title in ("微信", "WeChat"):
                    # 只要可见且有尺寸的窗口
                    rect = win32gui.GetWindowRect(hwnd)
                    w, h = rect[2] - rect[0], rect[3] - rect[1]
                    if w > 100 and h > 100:
                        candidates.append(hwnd)
                return True

            win32gui.EnumWindows(_enum_callback, None)

            if candidates:
                hwnd = candidates[0]
                logger.debug("找到微信窗口: hwnd=%d (共 %d 个候选)", hwnd, len(candidates))
                return hwnd

            # 回退：用 FindWindow
            for title in ("微信", "WeChat"):
                hwnd = win32gui.FindWindow(None, title)
                if hwnd:
                    return hwnd
            return None
        except ImportError:
            logger.warning("win32gui 不可用，无法自动查找微信窗口")
            return None


class _IsolatedContext:
    """虚拟桌面隔离上下文管理器"""

    def __init__(self, isolator: DesktopIsolator) -> None:
        self._isolator = isolator

    def __enter__(self) -> "DesktopIsolator":
        self._isolator.switch_to_wechat()
        return self._isolator

    def __exit__(self, *args) -> None:
        self._isolator.switch_to_user()
