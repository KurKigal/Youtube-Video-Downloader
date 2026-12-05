import os

import pytest

from youtube_downloader.ui import main_window


def test_deno_node_shim_policy_is_set_before_the_desktop_starts(monkeypatch):
    class StartupObserved(Exception):
        pass

    class Application:
        @staticmethod
        def instance():
            expected = "1" if os.name == "nt" else "0"
            assert os.environ["DENO_DISABLE_NODE_SHIM"] == expected
            raise StartupObserved

    monkeypatch.setenv("DENO_DISABLE_NODE_SHIM", "0")
    monkeypatch.setattr(main_window, "QApplication", Application)
    with pytest.raises(StartupObserved):
        main_window.run_app()
