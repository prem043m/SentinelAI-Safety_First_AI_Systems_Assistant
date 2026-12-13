"""BaseViewModel and managed QThread worker utilities."""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal

from app.gui.adapters.ports import SubscriptionHandle, UIErrorDTO

logger = logging.getLogger("SentinelAI.ViewModel")

# Keeps Python references alive for workers that outlive dispose()'s wait timeout
# until their Qt `finished` signal fires, preventing premature QThread destruction.
_LINGERING_WORKERS: list["AdapterWorker"] = []


class AdapterWorker(QThread):
    """Managed QThread worker for non-blocking adapter I/O off the GUI thread."""

    succeeded = Signal(object)
    failed = Signal(object)  # UIErrorDTO

    def __init__(
        self,
        fn: Callable[[], Any],
        error_code: str = "ADAPTER_ERROR",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._fn = fn
        self._error_code = error_code

    def run(self) -> None:
        try:
            result = self._fn()
            if not self.isInterruptionRequested():
                self.succeeded.emit(result)
        except Exception as exc:  # pragma: no cover - defensive worker guard
            if not self.isInterruptionRequested():
                self.failed.emit(
                    UIErrorDTO(
                        code=self._error_code,
                        title="Operation failed",
                        message=str(exc),
                        recoverable=True,
                    )
                )


class BaseViewModel(QObject):
    """Base class for all SentinelAI screen ViewModels."""

    loading_changed = Signal(bool)
    error_occurred = Signal(object)  # UIErrorDTO
    demo_mode_changed = Signal(bool)

    def __init__(
        self,
        *,
        is_demo_mode: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._is_loading = False
        self._is_demo_mode = is_demo_mode
        self._last_error: UIErrorDTO | None = None
        self._subscriptions: list[SubscriptionHandle] = []
        self._workers: list[AdapterWorker] = []
        self._disposed = False

    @property
    def is_loading(self) -> bool:
        return self._is_loading

    @property
    def is_demo_mode(self) -> bool:
        return self._is_demo_mode

    @property
    def last_error(self) -> UIErrorDTO | None:
        return self._last_error

    def _set_loading(self, loading: bool) -> None:
        if self._is_loading != loading:
            self._is_loading = loading
            self.loading_changed.emit(loading)

    def _set_error(self, error: UIErrorDTO | None) -> None:
        self._last_error = error
        if error is not None:
            self.error_occurred.emit(error)

    def track_subscription(self, handle: SubscriptionHandle) -> SubscriptionHandle:
        """Track a SubscriptionHandle for automatic cleanup on dispose()."""
        self._subscriptions.append(handle)
        return handle

    def _run_worker(
        self,
        fn: Callable[[], Any],
        on_success: Callable[[Any], None],
        on_error: Callable[[UIErrorDTO], None] | None = None,
        error_code: str = "ADAPTER_ERROR",
    ) -> AdapterWorker:
        """Execute *fn* on a managed AdapterWorker and deliver results via Qt signals."""
        worker = AdapterWorker(fn, error_code=error_code, parent=None)
        self._workers.append(worker)
        self._set_loading(True)

        def _handle_ok(res: Any) -> None:
            if not self._disposed:
                self._set_loading(False)
                on_success(res)

        def _handle_err(err: UIErrorDTO) -> None:
            if not self._disposed:
                self._set_loading(False)
                self._set_error(err)
                if on_error is not None:
                    on_error(err)

        def _cleanup() -> None:
            if worker in self._workers:
                self._workers.remove(worker)
            worker.deleteLater()

        worker.succeeded.connect(_handle_ok)
        worker.failed.connect(_handle_err)
        worker.finished.connect(_cleanup)
        worker.start()
        return worker

    def dispose(self) -> None:
        """Unsubscribe all event handles and stop any active workers."""
        if self._disposed:
            return
        self._disposed = True

        for handle in list(self._subscriptions):
            try:
                handle.unsubscribe()
            except Exception as exc:
                logger.debug("Subscription cleanup warning: %s", exc)
        self._subscriptions.clear()

        for worker in list(self._workers):
            try:
                worker.requestInterruption()
                if not worker.wait(2000):
                    # Worker is still running beyond 2s: disconnect callbacks to the
                    # disposed ViewModel and keep the QThread alive until `finished`.
                    try:
                        worker.succeeded.disconnect()
                        worker.failed.disconnect()
                    except (RuntimeError, TypeError):
                        pass
                    _LINGERING_WORKERS.append(worker)

                    def _release_lingering(w: AdapterWorker = worker) -> None:
                        if w in _LINGERING_WORKERS:
                            _LINGERING_WORKERS.remove(w)

                    worker.finished.connect(_release_lingering)
            except RuntimeError:
                pass
        self._workers.clear()
