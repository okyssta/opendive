"""Configuration for OpenDive.

Resolution order (later wins):
  1. built-in defaults
  2. config file  (OPENDIVE_CONFIG env var, else ./opendive.toml, else
     ~/.config/opendive/config.toml)
  3. environment variables (OPENDIVE_*)
  4. explicit CLI / API arguments

Secrets are never read from the config file — only from environment
variables (OPENAI_API_KEY, ANTHROPIC_API_KEY, OPENDIVE_API_KEY, ...).
"""
from __future__ import annotations

import os
try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # Python 3.10: declared in pyproject
    import tomli as tomllib  # type: ignore[no-redef]
from dataclasses import dataclass, field
from pathlib import Path


def _default_config_path() -> Path:
    env = os.environ.get("OPENDIVE_CONFIG")
    if env:
        return Path(env).expanduser()
    local = Path.cwd() / "opendive.toml"
    if local.exists():
        return local
    return Path.home() / ".config" / "opendive" / "config.toml"


@dataclass
class Config:
    provider: str = "demo"
    model: str = ""
    desktop: str = "fake"
    fps: float = 4.0
    max_steps: int = 60
    max_seconds: float = 600.0
    mouse_speed: float = 1.0  # multiplier on action pacing (1.0 = normal)
    require_confirm_always: bool = False
    # provider-specific endpoint overrides
    base_url: str = ""
    # frame preparation for provider calls (speed lever for small local VLMs)
    frame_max_side: int = 1280   # downscale frames to at most this many px
    frame_format: str = "JPEG"   # JPEG (fast) | PNG (lossless)
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None = None, **overrides) -> "Config":
        cfg = cls()
        p = Path(path) if path else _default_config_path()
        if p.exists():
            try:
                with open(p, "rb") as fh:
                    data = tomllib.load(fh)
            except Exception:
                data = {}
            for key in cls.__dataclass_fields__:
                if key in data and data[key] is not None:
                    if key == "extra" and isinstance(data[key], dict):
                        cfg.extra.update(data[key])
                    else:
                        setattr(cfg, key, data[key])
        # environment overrides
        env_map = {
            "OPENDIVE_PROVIDER": "provider",
            "OPENDIVE_MODEL": "model",
            "OPENDIVE_DESKTOP": "desktop",
            "OPENDIVE_BASE_URL": "base_url",
        }
        for env_key, attr in env_map.items():
            if os.environ.get(env_key):
                setattr(cfg, attr, os.environ[env_key])
        if os.environ.get("OPENDIVE_MAX_STEPS"):
            try:
                cfg.max_steps = int(os.environ["OPENDIVE_MAX_STEPS"])
            except ValueError:
                pass
        if os.environ.get("OPENDIVE_FRAME_MAX_SIDE"):
            try:
                cfg.frame_max_side = int(os.environ["OPENDIVE_FRAME_MAX_SIDE"])
            except ValueError:
                pass
        if os.environ.get("OPENDIVE_FRAME_FORMAT"):
            cfg.frame_format = os.environ["OPENDIVE_FRAME_FORMAT"]
        if os.environ.get("OPENDIVE_VOICE_ENGINE"):
            cfg.extra["voice_engine"] = os.environ["OPENDIVE_VOICE_ENGINE"]
        if os.environ.get("OPENDIVE_VOICE_MODEL"):
            cfg.extra["voice_model"] = os.environ["OPENDIVE_VOICE_MODEL"]
        for key, value in overrides.items():
            if value is None:
                continue
            # Empty strings mean "not specified" for the CLI's string flags
            # (e.g. --desktop "" default). Never let "" clobber a default:
            # model/base_url legitimately allow "", provider/desktop don't.
            if value == "" and key in ("provider", "desktop"):
                continue
            setattr(cfg, key, value)
        if not cfg.provider:
            cfg.provider = "demo"
        if not cfg.desktop:
            cfg.desktop = "fake"
        return cfg
