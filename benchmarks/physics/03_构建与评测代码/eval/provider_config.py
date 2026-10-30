"""Load local YAML/legacy JSON configuration without leaking source on errors."""
from __future__ import annotations

import json
from pathlib import Path


def default_providers_path(directory=None):
    directory = Path(directory) if directory is not None else Path(__file__).parent
    for name in ("providers.yaml", "providers.yml", "providers.json"):
        path = directory / name
        if path.is_file():
            return path
    return directory / "providers.yaml"


def _json_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate mapping key")
        result[key] = value
    return result


def _yaml_unique(node, yaml, active=None):
    if node is None:
        return
    active = set() if active is None else active
    if id(node) in active:
        raise ValueError("recursive YAML aliases are unsupported")
    active.add(id(node))
    try:
        if isinstance(node, yaml.MappingNode):
            seen = set()
            for key, value in node.value:
                if not isinstance(key, yaml.ScalarNode) or key.tag != "tag:yaml.org,2002:str":
                    raise ValueError("mapping keys must be strings; YAML merge keys are unsupported")
                if key.value in seen:
                    raise ValueError("duplicate mapping key")
                seen.add(key.value)
                _yaml_unique(value, yaml, active)
        elif isinstance(node, yaml.SequenceNode):
            for value in node.value:
                _yaml_unique(value, yaml, active)
    finally:
        active.remove(id(node))


def load_provider_config(path):
    """Use safe_load only; parse errors never include input lines or secret values."""
    path = Path(path)
    try:
        source = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise ValueError("Cannot read provider configuration as UTF-8") from None
    try:
        if path.suffix.lower() == ".json":
            config = json.loads(source, object_pairs_hook=_json_pairs)
        elif path.suffix.lower() in (".yaml", ".yml"):
            try:
                import yaml
            except ImportError:
                raise ValueError("YAML support requires PyYAML; install eval/requirements.txt") from None
            _yaml_unique(yaml.compose(source, Loader=yaml.SafeLoader), yaml)
            config = yaml.safe_load(source)
        else:
            raise ValueError("unsupported extension")
    except ImportError:
        raise ValueError("YAML support requires PyYAML") from None
    except Exception:
        # Parser exception messages may contain a complete API key source line.
        raise ValueError("Invalid provider configuration: use valid JSON/YAML, unique string keys, and no unsafe tags or recursive aliases") from None
    if not isinstance(config, dict) or not isinstance(config.get("defaults"), dict):
        raise ValueError("Provider configuration requires defaults and providers mappings")
    providers = config.get("providers")
    if not isinstance(providers, dict) or not providers:
        raise ValueError("Provider configuration requires a nonempty providers mapping")
    for name, provider in providers.items():
        if not isinstance(name, str) or not isinstance(provider, dict):
            raise ValueError("Invalid provider entry")
        if not isinstance(provider.get("base_url"), str):
            raise ValueError("Provider base_url must be a string")
        for field in ("api_key", "api_key_env"):
            if field in provider and not isinstance(provider[field], str):
                raise ValueError("Provider credentials must be strings (quote YAML values)")
        models = provider.get("models")
        if not isinstance(models, list) or not models:
            raise ValueError("Provider models must be a nonempty list")
        if any(not isinstance(m, dict) or not isinstance(m.get("name"), str) or
               not m["name"].strip() or type(m.get("vision")) is not bool for m in models):
            raise ValueError("Each model requires a name string and explicit vision boolean")
    return config
