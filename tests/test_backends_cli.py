"""Backend selection, config, CLI, and nmap target validation tests (no network)."""

from __future__ import annotations

import pytest

from hancock.backends import NvidiaBackend, OllamaBackend, OpenAIBackend, get_backend
from hancock.config import Settings, get_settings
from hancock.tools.nmap_wrapper import run_nmap


@pytest.fixture(autouse=True)
def _clear_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("name", "cls"),
    [("ollama", OllamaBackend), ("nvidia", NvidiaBackend), ("openai", OpenAIBackend)],
)
def test_get_backend_selects_configured_backend(name, cls):
    assert isinstance(get_backend(Settings(_env_file=None, hancock_llm_backend=name)), cls)


def test_settings_read_environment(monkeypatch):
    monkeypatch.setenv("HANCOCK_PORT", "5055")
    monkeypatch.setenv("HANCOCK_LLM_BACKEND", "openai")
    s = Settings(_env_file=None)
    assert s.hancock_port == 5055
    assert s.hancock_llm_backend == "openai"


def test_cli_without_args_prints_help(capsys):
    from hancock.cli import main

    assert main([]) == 0
    assert "usage: hancock" in capsys.readouterr().out


def test_cli_ask_prints_backend_response(monkeypatch, capsys):
    from hancock import cli

    class Stub:
        async def chat(self, messages, **kwargs):
            assert messages[-1]["content"] == "hello"
            return "cli-stub"

    monkeypatch.setattr(cli, "get_backend", lambda *a, **k: Stub())
    assert cli.main(["--ask", "hello", "--mode", "soc"]) == 0
    assert "cli-stub" in capsys.readouterr().out


@pytest.mark.parametrize("target", ["-Pn", "-oN", "-sV", "-"])
def test_nmap_rejects_option_like_targets(target):
    with pytest.raises(ValueError):
        run_nmap(target)
