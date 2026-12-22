"""Configuration loading.

Settings live in an INI file (``config.ini`` in the working directory, or the path in
``AUTOMATION_CONFIG``).  Any option can be overridden from the environment with
``AUTOMATION__<SECTION>__<OPTION>`` (case-insensitive), which is how secrets such as the
Wild Apricot key, the SMTP password and the database password are supplied in the
container (``EnvironmentFile=/etc/makeict/automation-scripts.env``) without being written
to a file.
"""

import configparser
import os

ENV_PREFIX = "AUTOMATION__"
DEFAULT_PATH = "config.ini"


def apply_env_overrides(config, environ):
    """Copy ``AUTOMATION__SECTION__OPTION`` variables into ``config``; return the count applied."""
    applied = 0
    sections = {name.lower(): name for name in config.sections()}
    for key, value in environ.items():
        if not key.upper().startswith(ENV_PREFIX):
            continue
        parts = key[len(ENV_PREFIX) :].split("__", 1)
        if len(parts) != 2 or not parts[0] or not parts[1]:
            continue
        section = sections.get(parts[0].lower())
        if section is None:
            section = parts[0].lower()
            config.add_section(section)
            sections[section] = section
        config.set(section, parts[1].lower(), value)
        applied += 1
    return applied


def load_config(path=None, environ=None):
    """Read the INI file (if present) and apply environment overrides."""
    environ = os.environ if environ is None else environ
    config = configparser.ConfigParser(interpolation=configparser.BasicInterpolation())
    config.read(path or environ.get("AUTOMATION_CONFIG", DEFAULT_PATH))
    apply_env_overrides(config, environ)
    return config


def enter_install_directory(config):
    """Change to ``[files] installDirectory`` when configured (relative template paths use it)."""
    directory = config.get("files", "installDirectory", fallback=None)
    if directory:
        os.chdir(directory)


def state_path(config, filename):
    """Where scripts keep their small state files (``[files] stateDirectory``, default cwd)."""
    directory = config.get("files", "stateDirectory", fallback=".")
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, filename)
