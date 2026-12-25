"""Process entry points for the Phase 4 cross-process tests.

Kept out of the test module so ``multiprocessing`` (spawn) children import only
this file and the code under test, not pytest. Not collected by pytest (no
``test_`` prefix). Nothing here touches the network, a browser or HMLR.
"""
from __future__ import annotations

import logging


def lr_bg_store_results(results_dir: str, lock_dir: str, message_id: str, tag: str,
                        count: int, start_event, done_queue) -> None:
    """Write ``count`` results for one message id through the real
    ``_store_result``, under the shared per-path lock in ``lock_dir``."""
    logging.disable(logging.CRITICAL)
    from unittest import mock
    from scrapers.landregistry_bg import service
    with mock.patch.object(service, "RESULTS_DIR", results_dir), \
            mock.patch.object(service, "_lock_dir", return_value=lock_dir):
        start_event.wait(30)
        for i in range(count):
            service._store_result(message_id, {"code": "ok", "writer": tag, "i": i,
                                               "pad": "x" * 2000})
    done_queue.put(tag)


def lr_bg_poll_same_epd(results_dir: str, lock_dir: str, base: str, tag: str,
                        start_event, done_queue) -> None:
    """Poll ``<base>-EPD`` once through the real ``poll()``, with a fake HMLR
    poll that takes 0.5 s and reports whether it ran (an "order")."""
    logging.disable(logging.CRITICAL)
    import time
    from unittest import mock
    from scrapers.landregistry_bg import service
    ran = []

    def fake_poll(service_name, message_id, customer_reference, *a, **kw):
        ran.append(tag)
        time.sleep(0.5)
        return {**service._empty_result(customer_reference), "code": "ok",
                "stage": "oc1", "writer": tag}

    with mock.patch.object(service, "RESULTS_DIR", results_dir), \
            mock.patch.object(service, "_lock_dir", return_value=lock_dir), \
            mock.patch.object(service, "_poll", fake_poll):
        start_event.wait(30)
        out = service.poll("epd", f"{base}-EPD", "REF")
    done_queue.put((tag, len(ran), out.get("code")))
