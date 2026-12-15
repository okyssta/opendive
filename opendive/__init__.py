"""OpenDive — open-source, provider-agnostic computer-use agent.

A Skydive-style system: the model sees a continuous stream of screen
frames instead of the slow screenshot -> act -> screenshot loop, acts in
batches, can be interrupted by the user at any moment, and every
destructive action passes a real-time safety gate first.

Works with any provider: OpenAI-compatible APIs, Anthropic, Ollama and
other local runtimes, Hugging Face vision models, or the built-in
deterministic demo brain.
"""

__version__ = "0.4.0"
__all__ = ["__version__"]
