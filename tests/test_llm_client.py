"""The request that figgen.llm sends to Claude, checked with a fake SDK.

Nothing is sent and neither the ``anthropic`` package nor a key is needed.
"""

from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

import pytest

from figgen.agents import planner
from figgen.agents.base import Verdict
from figgen.llm import vision_review


class FakeMessages:
    """Accepts only the arguments the current SDK and models take."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.reply = ""
        self.stop_reason = "end_turn"

    def create(self, *, model, max_tokens, system, messages):
        self.sent.append({"model": model, "max_tokens": max_tokens,
                          "system": system, "messages": messages})
        # Current models think first, so the text is not the first block.
        content = [SimpleNamespace(type="thinking", thinking="")]
        if self.reply:
            content.append(SimpleNamespace(type="text", text=self.reply))
        return SimpleNamespace(content=content, stop_reason=self.stop_reason)


@pytest.fixture
def claude(monkeypatch) -> FakeMessages:
    messages = FakeMessages()
    sdk = ModuleType("anthropic")
    sdk.Anthropic = lambda **_: SimpleNamespace(messages=messages)
    monkeypatch.setitem(sys.modules, "anthropic", sdk)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    return messages


def test_vision_review_sends_image_and_prompt(claude, tmp_path):
    png = tmp_path / "figure.png"
    png.write_bytes(b"not a real image")
    claude.reply = "looks fine"

    assert vision_review(png, "Check the axes.") == "looks fine"
    image, prompt = claude.sent[0]["messages"][0]["content"]
    assert image["source"]["media_type"] == "image/png"
    assert prompt == {"type": "text", "text": "Check the axes."}


def test_an_answer_without_text_is_an_error(claude, tmp_path):
    """Thinking counts toward max_tokens: a short limit can end before any text."""
    png = tmp_path / "figure.png"
    png.write_bytes(b"not a real image")
    claude.stop_reason = "max_tokens"

    with pytest.raises(RuntimeError, match="no text .*max_tokens"):
        vision_review(png, "Check the axes.")


def test_planner_uses_the_answer_of_the_model(claude, monkeypatch, tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "config.yaml").write_text("figure_id: demo\njournal: thesis\n", encoding="utf-8")
    monkeypatch.setattr(planner, "FIGURES_DIR", tmp_path)
    claude.reply = "purpose: from the model"

    result = planner.PlannerAgent(use_llm=True).run("demo", user_ask="Plot scour depth")
    assert result.verdict == Verdict.APPROVED
    assert result.message.startswith("Wrote spec"), result.message
    assert result.payload["spec"].purpose == "from the model"
